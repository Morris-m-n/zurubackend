import copy
import difflib
import hashlib
import logging
import math
import operator
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import reduce
from typing import Dict, List, Optional, Tuple

import redis
import requests
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db.models import Case, IntegerField, Q, Value, When
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from services.models import (
    GoService,
    RideService,
    RideCategory,
    ServiceMedia,
    ServiceStatus,
    StayService,
)
from .serializers import UnifiedServiceSearchResultSerializer

logger = logging.getLogger(__name__)

# Flow prints. Set SEARCH_DEBUG = False in settings (or here) to silence them.
SEARCH_DEBUG = getattr(settings, "SEARCH_DEBUG", True)


def dbg(tag: str, *parts) -> None:
    if SEARCH_DEBUG:
        print(f"[SEARCH:{tag}]", *parts, flush=True)

# Short timeouts: a slow Redis must never stall a search request.
REDIS_URL = getattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0")
r = redis.from_url(
    REDIS_URL,
    protocol=2,
    decode_responses=True,
    socket_timeout=0.5,
    socket_connect_timeout=0.5,
)
DRIVERS_GEO_KEY = "drivers_locations"

# ==========================================
# CONFIG
# ==========================================
DEFAULT_RADIUS_KM = 60.0
MIN_RADIUS_KM = 1.0
MAX_RADIUS_KM = 500.0
MAX_QUERY_LENGTH = 100
MAX_CANDIDATES = 400            # DB rows pulled per pillar before Python scoring
PRIMARY_LIMIT = 25              # text search results
BROWSE_LIMIT = 60               # map browse (lat/lng only) results
CROSS_SELL_LIMIT = 5
DEFAULT_CENTER = (-1.286389, 36.817223)  # Nairobi CBD (map fallback only, never used to pull results for a text search)

# When a text search finds nothing but the words geocode to a real place (e.g. "Kikuyu"),
# show services within this tight radius of THAT place. Set to 0 to disable.
AREA_FALLBACK_RADIUS_KM = 10.0

# Nearby endpoint
NEARBY_DEFAULT_RADIUS_KM = {"STAY": 25.0, "GO": 25.0, "RIDE": 10.0}
NEARBY_DEFAULT_LIMIT = 15
NEARBY_MAX_LIMIT = 30
NEARBY_CACHE_TTL = 60

# ---- Ride categories ---------------------------------------------------------
# Car hire + safari vehicles sit at a fixed location, so they are the only rides pinned on the map.
RIDE_MAP_CATEGORIES = frozenset({RideCategory.SELF_DRIVE.value, RideCategory.SAFARI_HIRE.value})
# Chauffeured drives + transfers have no fixed location: they exist where their driver is right
# now (Redis GEO) and are only offered while that driver is online.
RIDE_LIVE_CATEGORIES = frozenset({RideCategory.CHAUFFEUR.value, RideCategory.AIRPORT_TRANSFER.value})
# Everything with a fixed location (used by the nearby bottom sheet, which also lists boats).
RIDE_STATIC_CATEGORIES = RIDE_MAP_CATEGORIES | {RideCategory.BOAT_CHARTER.value}

# Chauffeur/transfer drivers within this distance of the USER's own location (lat/lng sent by the app)
# are returned as live car markers on every search, whatever the search itself matched.
USER_DRIVER_RADIUS_KM = 10.0

# A geocoded place name is only trusted as the map centre when at least one result sits within
# this distance of it; otherwise the words probably aren't a place and the results decide.
GEOCODE_TRUST_RADIUS_KM = 100.0

# A ride is "about the vehicle" (not just the place) only when the query hit one of these fields.
# Chauffeur/transfer cars matching a PLACE query by city/description alone are not listed:
# they are mobile, so they appear as live cars near the user instead.
RIDE_NON_LOCATION_FIELDS = frozenset({"title", "category", "vehicle_make", "vehicle_model"})

# Redis GEO stores positions only, not bearing. Wire real headings in here if the driver app sends them.
DEFAULT_DRIVER_HEADING = 0.0

VOCAB_CACHE_KEY = "search_vocabulary:v1"
VOCAB_CACHE_TTL = 600
GEOCODE_TTL = 60 * 60 * 24 * 30
GEOCODE_NEGATIVE_TTL = 60 * 60

# (pillar, model, response key, select_related)
PILLAR_CONFIG = [
    ("STAY", StayService, "stays", ("organization",)),
    ("GO", GoService, "go", ("organization", "assigned_guide")),
    ("RIDE", RideService, "rides", ("organization", "assigned_driver")),
]
PILLAR_BY_NAME = {p: (model, key, select) for p, model, key, select in PILLAR_CONFIG}
PILLAR_ALIASES = {
    "stay": "STAY", "stays": "STAY",
    "go": "GO", "gos": "GO",
    "ride": "RIDE", "rides": "RIDE",
}

# Searchable fields and how much a hit in each one is worth (0-1).
FIELD_WEIGHTS = {
    "title": 1.0,
    "vehicle_model": 0.7,
    "city_county": 0.6,
    "category": 0.5,
    "vehicle_make": 0.5,
    "tagline": 0.4,
    "physical_address": 0.4,
    "description": 0.2,
}

SYNONYMS = {
    "mt": ["mount", "mountain"],
    "mount": ["mt", "mountain"],
    "mountain": ["mt", "mount"],
    "nbi": ["nairobi"],
    "st": ["saint"],
}

PILLAR_KEYWORDS = {
    "STAY": [
        "stay", "stays", "sleep", "lodge", "lodging", "hotel", "hotels", "bnb", "bnbs",
        "villa", "villas", "apartment", "apartments", "resort", "resorts", "campsite",
        "camp", "glamping", "tent", "room", "rooms", "house", "cottage", "cabin",
        "airbnb", "air bnb", "banda", "bandas", "hostel", "getaway", "accommodation",
    ],
    "GO": [
        "go", "gos", "things to do", "hike", "hiking", "trek", "trekking",
        "tour", "tours", "activity", "activities", "adventure", "adventures",
        "excursion", "walk", "safari", "game drive", "boating", "boat ride",
        "water sports", "zip line", "zipline", "rafting", "museum", "park",
        "entry", "ticket", "experience", "nightlife", "food", "tasting",
        "sightseeing", "nature", "crater", "waterfall", "monument", "culture",
    ],
    "RIDE": [
        "ride", "rides", "car", "cars", "drive", "taxi", "cab", "chauffeur",
        "transfer", "airport transfer", "rental", "hire", "car hire", "car rental",
        "self drive", "self-drive", "4x4", "landcruiser", "prado", "van", "tour van",
        "coaster", "bus", "bike", "scooter", "motorbike", "boat charter", "yacht",
        "boat",
    ],
}

GENERIC_INTENT_WORDS = {
    "stay", "stays", "sleep", "lodging", "hotel", "hotels", "bnb", "bnbs", "airbnb",
    "accommodation", "accommodations", "ride", "rides", "taxi", "cab", "rental",
    "rentals", "hire", "activity", "activities", "go", "gos", "car", "cars",
    "transfer", "transfers",
}
GENERIC_PHRASES = {
    "things to do", "car hire", "car rental", "self drive", "air bnb", "airport transfer",
}
STOPWORDS = {
    "in", "near", "nearby", "at", "the", "a", "an", "of", "for", "to", "do", "best",
    "cheap", "cheapest", "affordable", "around", "me", "my", "and", "with", "kenya",
    "place", "places", "find", "show", "some", "good", "top", "is", "on", "from",
}


# ==========================================
# SHARED HELPERS
# ==========================================
def normalize_text(value) -> str:
    """Lowercase, strip accents/punctuation/apostrophes, collapse whitespace."""
    if not value:
        return ""
    value = unicodedata.normalize("NFKD", str(value))
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = value.lower().replace("&", " and ")
    value = re.sub(r"['’`]", "", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return value.strip()


def _build_keyword_indexes():
    single, phrases = defaultdict(set), defaultdict(set)
    for pillar, keywords in PILLAR_KEYWORDS.items():
        for kw in keywords:
            norm = normalize_text(kw)
            (phrases if " " in norm else single)[norm].add(pillar)
    return dict(single), dict(phrases)


SINGLE_KEYWORD_INDEX, PHRASE_KEYWORD_INDEX = _build_keyword_indexes()
SINGLE_KEYWORDS = list(SINGLE_KEYWORD_INDEX.keys())
GENERIC_WORD_LIST = sorted(GENERIC_INTENT_WORDS)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two GPS points in kilometers."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_phi = p2 - p1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lambda / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(a)))


def bounding_box(lat: float, lng: float, radius_km: float):
    """Cheap lat/lng rectangle the DB can filter on before any Python distance maths."""
    lat_delta = radius_km / 111.0
    lng_delta = radius_km / (111.0 * max(math.cos(math.radians(lat)), 0.01))
    return lat - lat_delta, lat + lat_delta, lng - lng_delta, lng + lng_delta


def parse_radius(value, default: float = DEFAULT_RADIUS_KM) -> float:
    try:
        radius = float(value)
        if math.isnan(radius) or math.isinf(radius) or radius <= 0:
            return default
        return min(max(radius, MIN_RADIUS_KM), MAX_RADIUS_KM)
    except (TypeError, ValueError):
        return default


def parse_coordinates(lat, lng) -> Optional[Tuple[float, float]]:
    if lat in (None, "") or lng in (None, ""):
        return None
    try:
        lat_f, lng_f = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat_f <= 90 and -180 <= lng_f <= 180):
        return None
    return lat_f, lng_f


def debug_redis_snapshot() -> None:
    """What is actually in the drivers GEO set (key name, size, a few member ids)."""
    if not SEARCH_DEBUG:
        return
    try:
        total = r.zcard(DRIVERS_GEO_KEY)
        sample = r.zrange(DRIVERS_GEO_KEY, 0, 4)
        dbg("REDIS", f"key={DRIVERS_GEO_KEY!r} total_members={total} sample_members={sample}")
    except Exception as exc:
        dbg("REDIS", f"snapshot FAILED (is Redis reachable at {REDIS_URL}?): {exc!r}")


def get_live_drivers(center_lat: float, center_lng: float, radius_km: float) -> Dict[str, dict]:
    """
    Active drivers within radius_km of a point (Redis GEO).
    Returns { provider_id: {"latitude", "longitude", "distance_km"} }.
    """
    dbg("LIVE", f"GEORADIUS key={DRIVERS_GEO_KEY!r} center=({center_lat}, {center_lng}) radius={radius_km}km")
    try:
        raw = r.georadius(
            name=DRIVERS_GEO_KEY,
            longitude=float(center_lng),
            latitude=float(center_lat),
            radius=float(radius_km),
            unit="km",
            withcoord=True,
            withdist=True,
        )
        drivers = {
            str(item[0]): {
                "latitude": float(item[2][1]),
                "longitude": float(item[2][0]),
                "distance_km": round(float(item[1]), 2),
            }
            for item in raw
        }
        dbg("LIVE", f"redis returned {len(drivers)} driver(s) in range: {list(drivers.items())[:5]}")
        if not drivers:
            debug_redis_snapshot()
        return drivers
    except Exception as exc:
        logger.error("[search] Redis GEORADIUS failed: %s", exc)
        dbg("LIVE", f"GEORADIUS FAILED: {exc!r}")
        return {}


def get_driver_positions(provider_ids: List[str]) -> Dict[str, Tuple[float, float]]:
    """Live (lat, lng) for specific drivers (Redis GEOPOS). Offline drivers are omitted."""
    if not provider_ids:
        return {}
    try:
        positions = r.geopos(DRIVERS_GEO_KEY, *provider_ids)
        found = {
            pid: (float(pos[1]), float(pos[0]))
            for pid, pos in zip(provider_ids, positions)
            if pos
        }
        dbg("GEOPOS", f"asked for {len(provider_ids)} driver(s), {len(found)} online: {found}")
        return found
    except Exception as exc:
        logger.error("[search] Redis GEOPOS failed: %s", exc)
        dbg("GEOPOS", f"FAILED: {exc!r}")
        return {}


def geocode(text: str) -> Optional[Tuple[float, float]]:
    text = text.strip()
    if not text:
        return None

    cache_key = "geocode:v2:" + hashlib.md5(text.lower().encode("utf-8")).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return tuple(cached) if cached else None

    api_key = getattr(settings, "GOOGLE_MAPS_API_KEY", None)
    if not api_key:
        return None

    try:
        response = requests.get(
            "https://maps.googleapis.com/maps/api/geocode/json",
            params={"address": text, "components": "country:KE", "region": "ke", "key": api_key},
            timeout=3,
        )
        data = response.json()
        if data.get("status") == "OK" and data.get("results"):
            loc = data["results"][0]["geometry"]["location"]
            coords = (float(loc["lat"]), float(loc["lng"]))
            cache.set(cache_key, list(coords), GEOCODE_TTL)
            return coords
        if data.get("status") == "ZERO_RESULTS":
            cache.set(cache_key, [], GEOCODE_NEGATIVE_TTL)
    except (requests.RequestException, ValueError, KeyError) as exc:
        logger.warning("Geocoding failed for %r: %s", text, exc)
    return None


def prepare_item(item, pillar: str, text_matched=False, text_score=0.0, title_strong=False):
    item.pillar_type = pillar
    item.text_matched = text_matched
    item.text_score = text_score
    item.title_strong = title_strong
    item.calculated_distance_km = None
    item.is_live = False
    return item


def fetch_static_services(
    pillar: str,
    center: Optional[Tuple[float, float]],
    radius_km: float,
    limit: int = MAX_CANDIDATES,
    ride_categories=None,
) -> list:
    """
    Approved services that sit at a fixed, stored location, inside a radius
    (bounding-box filtered in the DB). center=None means no geo filter (featured/latest).
    - STAY / GO: every service.
    - RIDE: only the given ride_categories (car hire, safari, ...). Chauffeured drives and
      transfers have no fixed location; use fetch_live_rides() for those.
    """
    model_cls, _key, select = PILLAR_BY_NAME[pillar]
    qs = model_cls.objects.filter(status=ServiceStatus.APPROVED)

    if pillar == "RIDE" and ride_categories is not None:
        qs = qs.filter(category__in=list(ride_categories))

    if center:
        min_lat, max_lat, min_lng, max_lng = bounding_box(center[0], center[1], radius_km)
        qs = qs.filter(
            latitude__isnull=False,
            longitude__isnull=False,
            latitude__gte=min_lat,
            latitude__lte=max_lat,
            longitude__gte=min_lng,
            longitude__lte=max_lng,
        )

    qs = qs.select_related(*select).order_by("-is_featured", "-updated_at")[:limit]
    return [prepare_item(item, pillar) for item in qs]


def effective_driver_id(item) -> Optional[str]:
    """
    The person who actually operates this service: its assigned driver, or, when none is
    assigned, the service owner (organization). This is the id that must match Redis.
    """
    pid = getattr(item, "assigned_driver_id", None) or getattr(item, "organization_id", None)
    return str(pid) if pid else None


def fetch_live_rides(live_drivers: Dict[str, dict], limit: int = MAX_CANDIDATES) -> list:
    """
    Chauffeured drives and transfers whose operator is online right now, placed at the
    operator's LIVE position. Offline operators are never returned (they can't take a job).

    A live Redis id matches a service when it is
      - the service's assigned driver, or
      - the service owner, for services with NO assigned driver.
    """
    if not live_drivers:
        dbg("LIVE_RIDES", "no live drivers in range -> nothing to look up")
        return []

    model_cls, _key, select = PILLAR_BY_NAME["RIDE"]
    ids = list(live_drivers.keys())
    tied_to_driver = Q(assigned_driver_id__in=ids) | Q(assigned_driver__isnull=True, organization_id__in=ids)

    qs = (
        model_cls.objects.filter(
            tied_to_driver,
            status=ServiceStatus.APPROVED,
            category__in=list(RIDE_LIVE_CATEGORIES),
        )
        .select_related(*select)
        .order_by("-is_featured", "-updated_at")[:limit]
    )
    rows = list(qs)
    dbg(
        "LIVE_RIDES",
        f"{len(ids)} live id(s) {ids[:5]} -> {len(rows)} approved chauffeur/transfer service(s) "
        f"(matched as assigned driver or as owner of an unassigned service)",
    )

    if not rows and SEARCH_DEBUG:
        # Why nothing matched? Show everything tied to those ids, whatever its category/status.
        as_driver = Counter(
            model_cls.objects.filter(assigned_driver_id__in=ids).values_list("category", "status")
        )
        as_owner = Counter(
            model_cls.objects.filter(organization_id__in=ids).values_list(
                "category", "status", "assigned_driver_id"
            )
        )
        provider_model = model_cls._meta.get_field("organization").related_model
        known = list(provider_model.objects.filter(pk__in=ids).values_list("pk", flat=True))
        dbg("LIVE_RIDES", "NO MATCH.")
        dbg("LIVE_RIDES", f"  ids that exist as provider profiles: {[str(k) for k in known]}")
        dbg("LIVE_RIDES", f"  services where they are the assigned driver (category, status): {dict(as_driver)}")
        dbg("LIVE_RIDES", f"  services they own (category, status, assigned_driver_id): {dict(as_owner)}")

    items = []
    for item in rows:
        info = live_drivers.get(effective_driver_id(item))
        if not info:
            continue
        prepare_item(item, "RIDE")
        item.latitude = info["latitude"]
        item.longitude = info["longitude"]
        item.calculated_distance_km = info["distance_km"]
        item.is_live = True
        items.append(item)
    return items


def live_driver_markers(live_rides: list) -> List[dict]:
    """
    Moving-car markers for the map: one per DRIVER (a driver with several approved
    services must not produce duplicate keys on the client), nearest first.
    """
    markers, seen = [], set()
    for item in sorted(live_rides, key=lambda i: i.calculated_distance_km or 0.0):
        provider_id = effective_driver_id(item)
        if provider_id in seen:
            continue
        seen.add(provider_id)
        markers.append(
            {
                "provider_id": provider_id,
                "service_id": str(item.id),
                "title": item.title,
                "category": item.category,
                "latitude": float(item.latitude),
                "longitude": float(item.longitude),
                "heading": DEFAULT_DRIVER_HEADING,
                "distance_km": round(item.calculated_distance_km, 2)
                if item.calculated_distance_km is not None else None,
            }
        )
    dbg(
        "MARKERS",
        f"{len(live_rides)} live ride(s) -> {len(markers)} unique driver marker(s)",
        markers[:3],
    )
    return markers


def attach_cover_images(items, request) -> None:
    """One media query per model type (not per item)."""
    if not items:
        return

    by_model = defaultdict(list)
    for item in items:
        item.cover_image_url = None
        by_model[type(item)].append(item)

    for model_cls, group in by_model.items():
        try:
            content_type = ContentType.objects.get_for_model(model_cls)
            media_qs = (
                ServiceMedia.objects.filter(
                    content_type=content_type, object_id__in={item.id for item in group}
                )
                .order_by("-is_cover", "display_order", "-created_at")
            )
            first_media = {}
            for media in media_qs:
                key = str(media.object_id)
                if key not in first_media and media.file:
                    first_media[key] = media

            for item in group:
                media = first_media.get(str(item.id))
                if media:
                    url = media.file.url
                    item.cover_image_url = request.build_absolute_uri(url) if request else url
        except Exception:
            logger.exception("Failed to attach cover images for %s", model_cls.__name__)


def format_item(item, detail_serializer) -> dict:
    distance = getattr(item, "calculated_distance_km", None)
    cover_url = getattr(item, "cover_image_url", None)
    pillar = getattr(item, "pillar_type", "STAY")
    category = getattr(item, "category", "")

    pillar_details = dict(detail_serializer.get_pillar_details(item) or {})
    pillar_details["image_url"] = cover_url

    return {
        "id": str(item.id),
        "pillar": pillar,
        "title": item.title,
        "tagline": item.tagline,
        "city_county": item.city_county,
        "latitude": float(item.latitude) if item.latitude is not None else None,
        "longitude": float(item.longitude) if item.longitude is not None else None,
        "base_price": item.base_price,
        "currency": item.currency,
        "rate_unit": item.rate_unit,
        "is_featured": item.is_featured,
        "category": category,
        "is_live": getattr(item, "is_live", False),
        # The client pins only these on the map; the rest are list/search results.
        "show_on_map": pillar != "RIDE" or category in RIDE_MAP_CATEGORIES,
        "distance_km": round(distance, 2) if distance is not None else None,
        "score": getattr(item, "score", 0.0),
        "cover_image_url": cover_url,
        "pillar_details": pillar_details,
    }


@dataclass
class ParsedQuery:
    raw: str
    normalized: str
    pillar: str = "ALL"
    terms: List[str] = field(default_factory=list)


# ==========================================
# GLOBAL SEARCH
# ==========================================
class GlobalSearchView(APIView):
    """
    Three modes, decided by the request (never by "where the nearest services are"):

    text    q contains place/service words -> results that MATCH those words, anywhere.
            The map centres on the match, not on the user or on Nairobi.
            lat/lng (if sent) only nudges ranking; it never filters or pulls results in.
    area    text found nothing, but the words geocode to a place (e.g. "Kikuyu") ->
            services within AREA_FALLBACK_RADIUS_KM of that place.
    browse  no usable words (only lat/lng, or only "hotels") -> services inside the radius of
            lat/lng (map camera). With no lat/lng: featured/latest of the detected pillar.

    Live cars (every mode): chauffeur/transfer drivers online within USER_DRIVER_RADIUS_KM of the
    app's lat/lng, plus those around the searched/browsed area. They are drawn as `nearby_drivers`
    (searches about places or rides) and offered as ride options in cross_sell.rides for any search
    that isn't itself about rides ("need a ride to the destination?").

    Rides on the map (area / browse):
      - car hire + safari -> normal pins at their stored location (primary_results)
      - chauffeur + transfer -> NOT pins; returned as `nearby_drivers` (live positions from
        Redis, online drivers only, one entry per driver)
    In text mode every ride category can appear as a result, but chauffeur/transfer ones
    only when their driver is online, at the live position. `show_on_map` tells the client
    which results to pin.
    """

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        raw_query = (request.query_params.get("q") or "").strip()[:MAX_QUERY_LENGTH]
        explicit_center = parse_coordinates(
            request.query_params.get("lat"), request.query_params.get("lng")
        )
        radius_km = parse_radius(request.query_params.get("radius"))

        dbg("REQUEST", f"q={raw_query!r} lat/lng={explicit_center} radius={radius_km}km params={dict(request.query_params)}")
        debug_redis_snapshot()

        if not raw_query and not explicit_center:
            return Response(
                {"error": "Provide a text search ('q') or latitude/longitude coordinates."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        parsed = self._parse_intent(raw_query)
        terms = parsed.terms
        area_live: Dict[str, dict] = {}   # drivers online around the searched/browsed area
        dbg("PARSED", f"pillar={parsed.pillar} terms={terms} normalized={parsed.normalized!r}")

        if terms:
            mode = "text"
            ride_intent = parsed.pillar == "RIDE"
            matches = self._fetch_text_matches(terms, parsed.normalized, ride_intent)
            if not any(matches.values()):
                corrected = self._correct_terms(terms)
                if corrected != terms:
                    logger.info("Search typo correction: %s -> %s", terms, corrected)
                    terms = corrected
                    matches = self._fetch_text_matches(terms, parsed.normalized, ride_intent)

            center, center_source = self._resolve_center(terms, matches)
            dbg("CENTER", f"{center} via {center_source}; text matches per pillar: "
                          f"{ {p: len(v) for p, v in matches.items()} }")

            if (
                not any(matches.values())
                and center_source == "geocode"
                and AREA_FALLBACK_RADIUS_KM > 0
            ):
                mode = "area"
                matches, area_live = self._fetch_area_matches(
                    center, AREA_FALLBACK_RADIUS_KM, parsed.pillar
                )

            # Rank around WHAT WAS SEARCHED, not around where the user happens to stand.
            rank_center = center
            rank_radius = AREA_FALLBACK_RADIUS_KM if mode == "area" else radius_km
        else:
            mode = "browse"
            center = explicit_center or DEFAULT_CENTER
            center_source = "param" if explicit_center else "default"
            matches, area_live = self._fetch_area_matches(explicit_center, radius_km, parsed.pillar)
            rank_center, rank_radius = center, radius_km

        # Live cars: the drivers around the USER (any mode, even a text search that matched
        # something) plus the ones around the searched/browsed area. Distance from the user wins.
        live_drivers = dict(area_live)
        if explicit_center:
            user_live = get_live_drivers(explicit_center[0], explicit_center[1], USER_DRIVER_RADIUS_KM)
            dbg("LIVE", f"around the USER {explicit_center}: {len(user_live)} driver(s); "
                        f"around the searched area: {len(area_live)}")
            live_drivers.update(user_live)
        elif not explicit_center:
            dbg("LIVE", "no lat/lng from the app -> no drivers around the user")
        live_rides = fetch_live_rides(live_drivers)

        # "taxi" / "airport transfer" style searches (area / browse): list the live services too,
        # not only draw them as cars. Copies, so their distance is recomputed from the rank centre.
        if parsed.pillar == "RIDE" and mode != "text":
            listed = []
            for live in live_rides:
                clone = copy.copy(live)
                clone.calculated_distance_km = None
                listed.append(clone)
            matches["RIDE"] = matches["RIDE"] + listed

        dbg("MODE", f"mode={mode} center={center}({center_source}) live_rides={len(live_rides)}")
        ranked = {
            pillar: self._rank(
                matches.get(pillar, []), rank_center, rank_radius, mode,
                use_distance=(mode != "text") or center_source != "default",
            )
            for pillar, *_ in PILLAR_CONFIG
        }

        primary, cross_sell = self._partition(
            parsed.pillar, ranked, limit=BROWSE_LIMIT if mode == "browse" else PRIMARY_LIMIT
        )

        # "Need a ride there?" Whatever the search was about, the user may need a lift to the
        # destination: offer the online chauffeur/transfer services (nearest pick-up first) in the
        # rides cross-sell, next to any car hire / safari matched by the destination. When the search
        # itself is about rides they are already in the results.
        if parsed.pillar != "RIDE" and live_rides:
            already = {i.id for i in cross_sell["rides"]}
            pickups = [
                i for i in sorted(live_rides, key=lambda i: i.calculated_distance_km or 0.0)
                if i.id not in already
            ]
            cross_sell["rides"] = (pickups + cross_sell["rides"])[:CROSS_SELL_LIMIT]
            dbg("XSELL", f"rides offered with the results: {len(cross_sell['rides'])} "
                         f"({len(pickups)} live, rest static)")

        final_items = list(primary)
        for group in cross_sell.values():
            final_items += group
        attach_cover_images(final_items, request)

        logger.info(
            "GlobalSearch q=%r mode=%s pillar=%s terms=%s center=%s(%s) primary=%d",
            raw_query, mode, parsed.pillar, terms, center, center_source, len(primary),
        )

        detail_serializer = UnifiedServiceSearchResultSerializer(context={"request": request})
        fmt = lambda items: [format_item(i, detail_serializer) for i in items]

        car_markers = live_driver_markers(live_rides) if parsed.pillar in ("ALL", "RIDE") else []

        dbg(
            "RESULT",
            f"primary={len(primary)} "
            f"(by pillar: {dict(Counter(i.pillar_type for i in primary))}) "
            f"cross_sell={ {k: len(v) for k, v in cross_sell.items()} } "
            f"nearby_drivers={len(car_markers)}",
        )

        return Response(
            {
                "query": raw_query,
                "location_searched": " ".join(terms) or raw_query,
                "detected_pillar": parsed.pillar,
                "search_mode": mode,
                "center_source": center_source,
                "map_center": {"lat": center[0], "lng": center[1]},
                "primary_results": fmt(primary),
                "nearby_drivers": car_markers,
                "cross_sell": {k: fmt(v) for k, v in cross_sell.items()},
            },
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------------------
    # Intent parsing
    # ------------------------------------------------------------------
    def _parse_intent(self, query_str: str) -> ParsedQuery:
        normalized = normalize_text(query_str)
        if not normalized:
            return ParsedQuery(raw=query_str, normalized="")

        padded = f" {normalized} "
        vote_text = padded
        search_text = padded
        votes: Counter = Counter()

        for phrase, pillars in PHRASE_KEYWORD_INDEX.items():
            token = f" {phrase} "
            if token in padded:
                votes.update(pillars)
                vote_text = vote_text.replace(token, " ")
                if phrase in GENERIC_PHRASES:
                    search_text = search_text.replace(token, " ")

        for tok in vote_text.split():
            pillars = SINGLE_KEYWORD_INDEX.get(tok)
            if not pillars and len(tok) >= 5:
                close = difflib.get_close_matches(tok, SINGLE_KEYWORDS, n=1, cutoff=0.86)
                if close:
                    pillars = SINGLE_KEYWORD_INDEX[close[0]]
            if pillars:
                votes.update(pillars)

        pillar = "ALL"
        if votes:
            ranked_votes = votes.most_common()
            if len(ranked_votes) == 1 or ranked_votes[0][1] > ranked_votes[1][1]:
                pillar = ranked_votes[0][0]

        tokens = [t for t in search_text.split() if t not in STOPWORDS and len(t) >= 2]
        meaningful = [t for t in tokens if not self._is_generic_word(t)]
        terms = list(dict.fromkeys(meaningful))

        return ParsedQuery(raw=query_str, normalized=normalized, pillar=pillar, terms=terms)

    @staticmethod
    def _is_generic_word(token: str) -> bool:
        if token in GENERIC_INTENT_WORDS:
            return True
        if len(token) >= 5:
            return bool(difflib.get_close_matches(token, GENERIC_WORD_LIST, n=1, cutoff=0.8))
        return False

    # ------------------------------------------------------------------
    # Text matching (filtering + relevance cut-off happen in the DB)
    # ------------------------------------------------------------------
    @staticmethod
    def _model_fields(model_cls) -> Dict[str, float]:
        names = {f.name for f in model_cls._meta.get_fields()}
        return {name: w for name, w in FIELD_WEIGHTS.items() if name in names}

    @staticmethod
    def _variants(term: str) -> List[str]:
        return [term] + SYNONYMS.get(term, [])

    def _term_q(self, fields: Dict[str, float], term: str) -> Q:
        q = Q()
        for variant in self._variants(term):
            for name in fields:
                if name == "description" and len(variant) < 3:
                    continue
                q |= Q(**{f"{name}__icontains": variant})
        return q

    def _fetch_text_matches(
        self, terms: List[str], normalized_raw: str, ride_intent: bool = False
    ) -> Dict[str, list]:
        phrases = [p for p in {" ".join(terms), normalized_raw} if p]
        required = max(1, math.ceil(0.6 * len(terms)))
        results: Dict[str, list] = {}

        for pillar, model_cls, _key, select in PILLAR_CONFIG:
            fields = self._model_fields(model_cls)

            # How many search terms each row matches, computed in SQL, so rows that
            # don't clear the threshold never leave the database.
            term_hits = reduce(
                operator.add,
                [
                    Case(
                        When(self._term_q(fields, t), then=Value(1)),
                        default=Value(0),
                        output_field=IntegerField(),
                    )
                    for t in terms
                ],
            )

            qs = (
                model_cls.objects.filter(status=ServiceStatus.APPROVED)
                .annotate(term_hits=term_hits)
                .filter(term_hits__gte=required)
                .select_related(*select)
                .order_by("-term_hits", "-is_featured", "-updated_at")[:MAX_CANDIDATES]
            )

            scored = []
            for item in qs:
                matched, text_score, title_strong, about_item = self._score_text(
                    item, fields, terms, phrases
                )
                if matched < required:
                    continue
                prepare_item(item, pillar, True, text_score, title_strong)
                item.about_item = about_item
                scored.append(item)
            results[pillar] = scored
            dbg("TEXT", f"{pillar}: {len(scored)} match(es) (needed >= {required} of {len(terms)} term(s))")

        # Chauffeur/transfer cars are mobile. For a PLACE search ("Nairobi") they must not be listed
        # just because their registered city matches; they show up as live cars near the user instead.
        # They are listed only when the query is about rides, or hit the vehicle itself (title/make/model).
        rides = results.get("RIDE", [])
        before = len(rides)
        if not ride_intent:
            rides = [
                i for i in rides
                if i.category not in RIDE_LIVE_CATEGORIES or getattr(i, "about_item", False)
            ]
        dbg("TEXT", f"RIDE: {before} text match(es), {len(rides)} kept "
                    f"(ride_intent={ride_intent}; chauffeur/transfer matched by place only are dropped)")
        # Whatever chauffeur/transfer remains is only real if its driver is online (live position).
        results["RIDE"] = self._apply_live_ride_positions(rides)
        dbg("TEXT", f"RIDE after live filter: {len(rides)} -> {len(results['RIDE'])}")
        return results

    def _score_text(self, item, fields: Dict[str, float], terms: List[str], phrases: List[str]):
        texts = {name: normalize_text(getattr(item, name, "")) for name in fields}
        title = texts.get("title", "")

        weight_sum, matched, in_title = 0.0, 0, 0
        about_item = False
        for term in terms:
            variants = self._variants(term)
            best = 0.0
            for name, weight in fields.items():
                if name == "description" and len(term) < 3:
                    continue
                if any(v in texts[name] for v in variants):
                    best = max(best, weight)
                    if name in RIDE_NON_LOCATION_FIELDS:
                        about_item = True
            if best > 0:
                matched += 1
                weight_sum += best
            if any(v in title for v in variants):
                in_title += 1

        score = 40.0 * weight_sum / len(terms)

        phrase_in_title = any(p in title for p in phrases)
        all_in_title = in_title == len(terms)
        if phrase_in_title:
            score += 15.0
        elif all_in_title:
            score += 10.0
        if any(title.startswith(p) for p in phrases):
            score += 5.0

        return matched, min(score, 60.0), (phrase_in_title or all_in_title), about_item

    @staticmethod
    def _apply_live_ride_positions(rides: list) -> list:
        """
        Text-matched rides:
          - car hire / safari / boat keep their stored location;
          - chauffeur / transfer move to their driver's live position, and are dropped
            when that driver is offline.
        """
        live_items = [i for i in rides if i.category in RIDE_LIVE_CATEGORIES]
        ids = list({effective_driver_id(i) for i in live_items if effective_driver_id(i)})
        positions = get_driver_positions(ids)

        kept = []
        for item in rides:
            if item.category not in RIDE_LIVE_CATEGORIES:
                kept.append(item)
                continue
            driver_id = effective_driver_id(item)
            pos = positions.get(driver_id) if driver_id else None
            if not pos:
                continue
            item.latitude, item.longitude = pos
            item.is_live = True
            item.calculated_distance_km = None  # recomputed from the live position
            kept.append(item)
        dbg("LIVE_FILTER", f"{len(live_items)} chauffeur/transfer ride(s) matched text, "
                           f"{len([k for k in kept if k.is_live])} have an online driver")
        return kept

    # ------------------------------------------------------------------
    # Area / browse fetch
    # ------------------------------------------------------------------
    def _fetch_area_matches(self, center, radius_km: float, pillar: str):
        """
        Returns (matches, live_drivers).
        matches      -> map pins: Stay, Go, and ONLY car-hire/safari rides (RIDE_MAP_CATEGORIES).
        live_drivers -> {provider_id: position} of drivers online within the radius of this centre.
                        get() merges these with the drivers around the user, then resolves services.
        """
        pillars = [pillar] if pillar in PILLAR_BY_NAME else [p for p, *_ in PILLAR_CONFIG]
        dbg("AREA", f"center={center} radius={radius_km}km detected_pillar={pillar} -> fetching {pillars}")
        results = {p: [] for p, *_ in PILLAR_CONFIG}
        live_drivers: Dict[str, dict] = {}

        for p in pillars:
            if p == "RIDE":
                results[p] = fetch_static_services(
                    p, center, radius_km, ride_categories=RIDE_MAP_CATEGORIES
                )
                if center:
                    live_drivers = get_live_drivers(center[0], center[1], radius_km)
                else:
                    dbg("AREA", "RIDE requested but there is NO centre (client sent no lat/lng) "
                                "-> live drivers skipped")
            else:
                results[p] = fetch_static_services(p, center, radius_km)
        dbg("AREA", f"static results per pillar: { {p: len(v) for p, v in results.items()} }, "
                    f"live drivers in range: {len(live_drivers)}")
        return results, live_drivers

    # ------------------------------------------------------------------
    # Typo tolerance
    # ------------------------------------------------------------------
    def _get_vocabulary(self) -> List[str]:
        vocab = cache.get(VOCAB_CACHE_KEY)
        if vocab is None:
            words = set()
            for _p, model_cls, _k, _s in PILLAR_CONFIG:
                available = {f.name for f in model_cls._meta.get_fields()}
                cols = [c for c in ("title", "city_county", "vehicle_make", "vehicle_model") if c in available]
                rows = model_cls.objects.filter(status=ServiceStatus.APPROVED).values_list(*cols)
                for row in rows:
                    for value in row:
                        words.update(w for w in normalize_text(value).split() if len(w) >= 3)
            vocab = sorted(words)
            cache.set(VOCAB_CACHE_KEY, vocab, VOCAB_CACHE_TTL)
        return vocab

    def _correct_terms(self, terms: List[str]) -> List[str]:
        vocab = self._get_vocabulary()
        known = set(vocab)
        corrected = []
        for term in terms:
            if len(term) < 4 or term in known:
                corrected.append(term)
                continue
            close = difflib.get_close_matches(term, vocab, n=1, cutoff=0.78)
            corrected.append(close[0] if close else term)
        return corrected

    # ------------------------------------------------------------------
    # Map centre for a text search
    # ------------------------------------------------------------------
    def _resolve_center(self, terms, matches):
        """
        Where the map should look. Order:
          1. ONE clearly named result for a multi-word query ("Lakeview Villa") -> that result
          2. the geocoded place ("Nairobi", "Kikuyu"), if any result is plausibly near it
          3. a single clearly named result for a one-word query, when the geocoder knows nothing
          4. the middle of the best-scoring static matches
          5. Nairobi (map fallback only)
        Live driver positions are never used: a car is not a place.
        """
        with_coords = [
            i for items in matches.values() for i in items
            if not i.is_live and i.latitude is not None and i.longitude is not None
        ]

        strong = [i for i in with_coords if i.title_strong]
        best_strong = (
            max(strong, key=lambda i: (i.text_score, i.is_featured)) if len(strong) == 1 else None
        )
        if best_strong and len(terms) >= 2:
            return (float(best_strong.latitude), float(best_strong.longitude)), "title_match"

        coords = geocode(" ".join(terms))
        if coords:
            if not with_coords:
                return coords, "geocode"
            nearest = min(
                haversine_km(coords[0], coords[1], float(i.latitude), float(i.longitude))
                for i in with_coords
            )
            if nearest <= GEOCODE_TRUST_RADIUS_KM:
                return coords, "geocode"
            dbg("CENTER", f"geocode {coords} ignored: nearest result is {nearest:.0f}km away "
                          f"(> {GEOCODE_TRUST_RADIUS_KM:.0f}km), the words are probably not a place")

        if best_strong:
            return (float(best_strong.latitude), float(best_strong.longitude)), "title_match"

        if with_coords:
            top = sorted(with_coords, key=lambda i: (-i.text_score, not i.is_featured))[:5]
            return (
                statistics.median(float(i.latitude) for i in top),
                statistics.median(float(i.longitude) for i in top),
            ), "match"

        return DEFAULT_CENTER, "default"

    # ------------------------------------------------------------------
    # Ranking
    # ------------------------------------------------------------------
    def _rank(self, items, center, radius_km, mode, use_distance: bool):
        """
        text   -> relevance first; distance to the searched place is a small tie-breaker.
                  Nothing is ever dropped for being far away.
        area / browse -> must be inside the radius; distance carries most of the score.
        """
        distance_weight = {"text": 10.0, "area": 40.0, "browse": 60.0}[mode]
        ranked = []

        for item in items:
            dist = getattr(item, "calculated_distance_km", None)
            if dist is None and item.latitude is not None and item.longitude is not None:
                dist = haversine_km(center[0], center[1], float(item.latitude), float(item.longitude))
                item.calculated_distance_km = dist

            in_radius = dist is not None and dist <= radius_km
            if mode != "text" and not in_radius:
                continue

            distance_score = 0.0
            if use_distance and in_radius:
                distance_score = distance_weight * max(0.0, 1.0 - dist / radius_km)

            featured_score = 10.0 if item.is_featured else 0.0
            item.score = round(min(item.text_score + distance_score + featured_score, 100.0), 2)
            ranked.append(item)

        ranked.sort(key=lambda i: (-i.score, i.title.lower()))
        return ranked

    # ------------------------------------------------------------------
    # Result partitioning
    # ------------------------------------------------------------------
    def _partition(self, pillar: str, ranked: Dict[str, list], limit: int):
        keys = {p: key for p, _m, key, _s in PILLAR_CONFIG}
        cross_sell = {key: [] for key in keys.values()}

        if pillar in keys:
            candidates = list(ranked[pillar])
            for other, items in ranked.items():
                if other != pillar:
                    candidates += [i for i in items if i.title_strong]
        else:
            candidates = [i for items in ranked.values() for i in items]

        candidates.sort(key=lambda i: (-i.score, i.title.lower()))
        primary = candidates[:limit]
        used = {(i.pillar_type, i.id) for i in primary}

        for p, items in ranked.items():
            if p == pillar:
                continue
            cross_sell[keys[p]] = [i for i in items if (p, i.id) not in used][:CROSS_SELL_LIMIT]

        return primary, cross_sell


# ==========================================
# NEARBY SERVICES (separate, on-demand)
# ==========================================
class NearbyServicesView(APIView):
    """
    GET /api/services/nearby/?pillar=go|stay|ride&lat=..&lng=..[&radius=km][&limit=15][&offset=0]
                           [&ride_type=all|hire|live]   (ride only)

    The endpoint only knows "services of this pillar around this point". The CLIENT decides the point:
      pillar=go    lat/lng = the trip DESTINATION
      pillar=stay  lat/lng = the trip DESTINATION
      pillar=ride  lat/lng = the user's CURRENT location
        ride_type=hire  car hire / safari / boat charters near that point (stored location)
        ride_type=live  chauffeured drives + transfers whose driver is online near that point
        ride_type=all   both, merged and sorted by distance (default). `is_live` marks live ones.

    Call it when the "add service" bottom sheet opens. Results are sorted nearest-first and
    paginated with limit/offset (`has_more` tells you whether to ask for the next page).
    """

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        pillar = PILLAR_ALIASES.get((request.query_params.get("pillar") or "").strip().lower())
        if not pillar:
            return Response(
                {"error": "'pillar' must be one of: stay, go, ride."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        center = parse_coordinates(request.query_params.get("lat"), request.query_params.get("lng"))
        if not center:
            return Response(
                {"error": "Valid 'lat' and 'lng' are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        radius_km = parse_radius(request.query_params.get("radius"), NEARBY_DEFAULT_RADIUS_KM[pillar])
        limit = self._parse_int(request.query_params.get("limit"), NEARBY_DEFAULT_LIMIT, 1, NEARBY_MAX_LIMIT)
        offset = self._parse_int(request.query_params.get("offset"), 0, 0, 10_000)
        dbg("NEARBY", f"pillar={pillar} center={center} radius={radius_km}km limit={limit} offset={offset} "
                      f"ride_type={request.query_params.get('ride_type')!r}")

        # Stay/Go inventory changes slowly, so cache briefly. Rides depend on live drivers: never cached.
        cache_key = None
        if pillar != "RIDE":
            cache_key = (
                f"nearby:v1:{pillar}:{center[0]:.3f}:{center[1]:.3f}:{radius_km:g}:{limit}:{offset}"
            )
            cached = cache.get(cache_key)
            if cached is not None:
                return Response(cached, status=status.HTTP_200_OK)

        if pillar == "RIDE":
            ride_type = (request.query_params.get("ride_type") or "all").strip().lower()
            items = []
            if ride_type in ("all", "hire"):
                items += fetch_static_services(
                    pillar, center, radius_km, ride_categories=RIDE_STATIC_CATEGORIES
                )
            if ride_type in ("all", "live"):
                items += fetch_live_rides(get_live_drivers(center[0], center[1], radius_km))
        else:
            items = fetch_static_services(pillar, center, radius_km)

        for item in items:
            if item.calculated_distance_km is None and item.latitude is not None and item.longitude is not None:
                item.calculated_distance_km = haversine_km(
                    center[0], center[1], float(item.latitude), float(item.longitude)
                )
        items = [
            i for i in items
            if i.calculated_distance_km is not None and i.calculated_distance_km <= radius_km
        ]
        items.sort(key=lambda i: (i.calculated_distance_km, not i.is_featured))
        dbg("NEARBY", f"{len(items)} item(s) inside {radius_km}km; live={sum(1 for i in items if i.is_live)}")

        window = items[offset: offset + limit + 1]
        has_more = len(window) > limit
        page = window[:limit]

        attach_cover_images(page, request)
        detail_serializer = UnifiedServiceSearchResultSerializer(context={"request": request})

        payload = {
            "pillar": pillar,
            "center": {"lat": center[0], "lng": center[1]},
            "radius_km": radius_km,
            "count": len(page),
            "offset": offset,
            "has_more": has_more,
            "results": [format_item(i, detail_serializer) for i in page],
        }

        if cache_key:
            cache.set(cache_key, payload, NEARBY_CACHE_TTL)
        return Response(payload, status=status.HTTP_200_OK)

    @staticmethod
    def _parse_int(value, default: int, minimum: int, maximum: int) -> int:
        try:
            return min(max(int(value), minimum), maximum)
        except (TypeError, ValueError):
            return default
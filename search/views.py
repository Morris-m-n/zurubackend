import difflib
import hashlib
import logging
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import requests
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db.models import Q

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from services.models import (
    GoService,
    RideService,
    ServiceMedia,
    ServiceStatus,
    StayService,
)
from .serializers import (
    GlobalSearchResponseSerializer,
    UnifiedServiceSearchResultSerializer,
)

logger = logging.getLogger(__name__)


# ==========================================
# CONFIG
# ==========================================
DEFAULT_RADIUS_KM = 60.0
MIN_RADIUS_KM = 1.0
MAX_RADIUS_KM = 500.0
MAX_QUERY_LENGTH = 100
MAX_CANDIDATES = 400          # DB rows pulled per pillar before Python scoring
PRIMARY_LIMIT = 25
NEARBY_LIMIT = 15
CROSS_SELL_LIMIT = 5
NEARBY_FILL_LIMIT = 10        # top up text matches with nearby items when fewer than this
DEFAULT_CENTER = (-1.286389, 36.817223)  # Nairobi CBD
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

# Searchable fields and how much a hit in each one is worth (0-1).
# Only fields that exist on the model are used.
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

# Small alias table so "mt kenya" finds "Mount Kenya", etc.
SYNONYMS = {
    "mt": ["mount", "mountain"],
    "mount": ["mt", "mountain"],
    "mountain": ["mt", "mount"],
    "nbi": ["nairobi"],
    "st": ["saint"],
}

# ==========================================
# PILLAR KEYWORDS & SLANG
# These are SOFT signals: they vote for a pillar but are NOT removed from the
# search text unless they are also in GENERIC_* below.
# ==========================================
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

# Words that only express intent ("hotels in X"). They are dropped from the text
# search, but ONLY when other meaningful words remain in the query.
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
    """Great-circle distance. Computed in Python so float rounding can never
    push acos() out of range (which crashes Postgres)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_phi = p2 - p1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lambda / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(a)))


@dataclass
class ParsedQuery:
    raw: str
    normalized: str
    pillar: str = "ALL"
    terms: List[str] = field(default_factory=list)  # words used for text matching


class GlobalSearchView(APIView):
    permission_classes = [AllowAny]  # Public access for search on home page

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    def get(self, request, *args, **kwargs):
        raw_query = (request.query_params.get("q") or "").strip()[:MAX_QUERY_LENGTH]
        explicit_center = self._parse_coordinates(
            request.query_params.get("lat"), request.query_params.get("lng")
        )
        radius_km = self._parse_radius(request.query_params.get("radius"))

        if not raw_query and not explicit_center:
            return Response(
                {"error": "Provide a text search ('q') or latitude/longitude coordinates."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 1. Intent + search terms (intent words never eat real title/location words)
        parsed = self._parse_intent(raw_query)
        terms = parsed.terms

        # 2. Text matching (title, tagline, city, address, description, make/model...)
        matches: Dict[str, list] = {p: [] for p, *_ in PILLAR_CONFIG}
        if terms:
            matches = self._fetch_text_matches(terms, parsed.normalized)
            if not any(matches.values()):
                corrected = self._correct_terms(terms)  # typo tolerance fallback
                if corrected != terms:
                    logger.info("Search typo correction: %s -> %s", terms, corrected)
                    terms = corrected
                    matches = self._fetch_text_matches(terms, parsed.normalized)

        # 3. Decide the map/ranking center
        center, center_source = self._resolve_center(explicit_center, terms, matches)

        # 4. Rank every pillar (adds nearby items when it makes sense)
        include_nearby = (not terms) or center_source == "geocode"
        ranked: Dict[str, list] = {}
        for pillar, model_cls, _key, select in PILLAR_CONFIG:
            items = matches.get(pillar, [])
            if include_nearby and len(items) < NEARBY_FILL_LIMIT:
                items = items + self._fetch_nearby(
                    model_cls, pillar, select, center, radius_km, {i.id for i in items}
                )
            ranked[pillar] = self._rank(items, center, radius_km, has_terms=bool(terms))

        # 5. Partition into primary / nearby / cross-sell
        primary, cross_sell = self._partition(parsed.pillar, ranked)
        nearby = {
            key: sorted(
                (i for i in ranked[pillar]
                 if i.calculated_distance_km is not None and i.calculated_distance_km <= radius_km),
                key=lambda i: i.calculated_distance_km,
            )[:NEARBY_LIMIT]
            for pillar, _m, key, _s in PILLAR_CONFIG
        }

        # 5b. Attach cover images to every item that will be returned
        #     (one query per pillar instead of one per item)
        final_items = list(primary)
        for group in nearby.values():
            final_items += group
        for group in cross_sell.values():
            final_items += group
        self._attach_cover_images(final_items, request)

        logger.info(
            "GlobalSearch q=%r pillar=%s terms=%s center=%s(%s) primary=%d",
            raw_query, parsed.pillar, terms, center, center_source, len(primary),
        )
        if logger.isEnabledFor(logging.DEBUG):
            for idx, item in enumerate(primary, 1):
                logger.debug(
                    "  [#%d] %s '%s' pillar=%s dist=%s score=%s",
                    idx, item.id, item.title, item.pillar_type,
                    item.calculated_distance_km, item.score,
                )

        # 6. Build response
        detail_serializer = UnifiedServiceSearchResultSerializer(context={"request": request})
        fmt = lambda items: [self._format_item(i, detail_serializer) for i in items]  # noqa: E731

        response_data = {
            "query": raw_query,
            "location_searched": " ".join(terms) or raw_query,
            "detected_pillar": parsed.pillar,
            "map_center": {"lat": center[0], "lng": center[1]},
            "primary_results": fmt(primary),
            "nearby_services": {k: fmt(v) for k, v in nearby.items()},
            "cross_sell": {k: fmt(v) for k, v in cross_sell.items()},
        }

        # --- DEBUG: what we are about to hand to the serializer ---
        if response_data["primary_results"]:
            first = response_data["primary_results"][0]
            print("[IMG-DEBUG] BEFORE serializer, first primary result:", flush=True)
            print(f"[IMG-DEBUG]   keys={list(first.keys())}", flush=True)
            print(f"[IMG-DEBUG]   cover_image_url={first.get('cover_image_url')}", flush=True)
            print(f"[IMG-DEBUG]   pillar_details.image_url={first['pillar_details'].get('image_url')}", flush=True)
        else:
            print("[IMG-DEBUG] BEFORE serializer: primary_results is EMPTY", flush=True)

        serializer = GlobalSearchResponseSerializer(data=response_data)
        serializer.is_valid(raise_exception=True)

        # --- DEBUG: what survives the serializer ---
        out = serializer.data
        if out.get("primary_results"):
            first_out = out["primary_results"][0]
            print("[IMG-DEBUG] AFTER serializer, first primary result:", flush=True)
            print(f"[IMG-DEBUG]   keys={list(first_out.keys())}", flush=True)
            print(f"[IMG-DEBUG]   cover_image_url={first_out.get('cover_image_url', '<<MISSING>>')}", flush=True)
            pd = first_out.get("pillar_details") or {}
            print(f"[IMG-DEBUG]   pillar_details.image_url={pd.get('image_url', '<<MISSING>>')}", flush=True)

        return Response(
            GlobalSearchResponseSerializer(response_data).data,
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------------------
    # Parameter parsing
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_radius(value) -> float:
        try:
            radius = float(value)
            if math.isnan(radius) or math.isinf(radius) or radius <= 0:
                return DEFAULT_RADIUS_KM
            return min(max(radius, MIN_RADIUS_KM), MAX_RADIUS_KM)
        except (TypeError, ValueError):
            return DEFAULT_RADIUS_KM

    @staticmethod
    def _parse_coordinates(lat, lng) -> Optional[Tuple[float, float]]:
        if lat in (None, "") or lng in (None, ""):
            return None
        try:
            lat_f, lng_f = float(lat), float(lng)
        except (TypeError, ValueError):
            return None
        if not (-90 <= lat_f <= 90 and -180 <= lng_f <= 180):
            return None
        return lat_f, lng_f

    # ------------------------------------------------------------------
    # Intent parsing
    # ------------------------------------------------------------------
    def _parse_intent(self, query_str: str) -> ParsedQuery:
        """
        Detects the pillar (STAY / GO / RIDE / ALL) and the words to search for.

        - Pillar keywords VOTE for a pillar; the pillar with a unique top vote wins,
          ties fall back to ALL.
        - Only *generic* intent words ("hotel", "taxi", "things to do"...) are removed
          from the text search, and only if other words remain. Descriptive words such
          as "park", "safari", "villa" stay searchable so titles like "Uhuru Park Tour"
          or "Lakeview Villa" are still found.
        - Fuzzy matching only applies to words of 5+ letters to avoid false positives.
        """
        normalized = normalize_text(query_str)
        if not normalized:
            return ParsedQuery(raw=query_str, normalized="")

        padded = f" {normalized} "
        vote_text = padded
        search_text = padded
        votes: Counter = Counter()

        # Multi-word phrases first
        for phrase, pillars in PHRASE_KEYWORD_INDEX.items():
            token = f" {phrase} "
            if token in padded:
                votes.update(pillars)
                vote_text = vote_text.replace(token, " ")  # don't double-vote on its words
                if phrase in GENERIC_PHRASES:
                    search_text = search_text.replace(token, " ")

        # Single-word votes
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

        # Search terms
        tokens = [t for t in search_text.split() if t not in STOPWORDS and (len(t) >= 2)]
        meaningful = [t for t in tokens if not self._is_generic_word(t)]
        terms = list(dict.fromkeys(meaningful))  # dedupe, keep order

        return ParsedQuery(raw=query_str, normalized=normalized, pillar=pillar, terms=terms)

    @staticmethod
    def _is_generic_word(token: str) -> bool:
        if token in GENERIC_INTENT_WORDS:
            return True
        if len(token) >= 5:
            return bool(difflib.get_close_matches(token, GENERIC_WORD_LIST, n=1, cutoff=0.8))
        return False

    # ------------------------------------------------------------------
    # Text matching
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

    def _fetch_text_matches(self, terms: List[str], normalized_raw: str) -> Dict[str, list]:
        """Pull candidates matching ANY term from the DB, then score/filter in Python
        so we can require sensible coverage and rank by where the words matched."""
        phrases = [p for p in {" ".join(terms), normalized_raw} if p]
        required = max(1, math.ceil(0.6 * len(terms)))
        results: Dict[str, list] = {}

        for pillar, model_cls, _key, select in PILLAR_CONFIG:
            fields = self._model_fields(model_cls)
            q = Q()
            for term in terms:
                q |= self._term_q(fields, term)

            qs = (
                model_cls.objects.filter(status=ServiceStatus.APPROVED)
                .filter(q)
                .select_related(*select)
                .order_by("-is_featured", "-updated_at")[:MAX_CANDIDATES]
            )

            scored = []
            for item in qs:
                matched, text_score, title_strong = self._score_text(item, fields, terms, phrases)
                if matched < required:
                    continue
                item.pillar_type = pillar
                item.text_matched = True
                item.text_score = text_score
                item.title_strong = title_strong
                scored.append(item)
            results[pillar] = scored
        return results

    def _score_text(self, item, fields: Dict[str, float], terms: List[str], phrases: List[str]):
        texts = {name: normalize_text(getattr(item, name, "")) for name in fields}
        title = texts.get("title", "")

        weight_sum, matched, in_title = 0.0, 0, 0
        for term in terms:
            variants = self._variants(term)
            best = 0.0
            for name, weight in fields.items():
                if name == "description" and len(term) < 3:
                    continue
                if any(v in texts[name] for v in variants):
                    best = max(best, weight)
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

        return matched, min(score, 60.0), (phrase_in_title or all_in_title)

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
        """Replace unknown words with the closest title/city/make/model word."""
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
    # Center resolution & geocoding
    # ------------------------------------------------------------------
    def _resolve_center(self, explicit_center, terms, matches):
        if explicit_center:
            return explicit_center, "param"

        if not terms:
            return DEFAULT_CENTER, "default"

        all_matches = [i for items in matches.values() for i in items]
        with_coords = [i for i in all_matches if i.latitude is not None and i.longitude is not None]

        # A strong title hit means the user searched for a service, not a place:
        # don't let Google geocode "Lakeview Villa" to somewhere random.
        strong = [i for i in with_coords if i.title_strong]
        if strong:
            best = max(strong, key=lambda i: (i.text_score, i.is_featured))
            return (float(best.latitude), float(best.longitude)), "title_match"

        coords = self._geocode(" ".join(terms))
        if coords:
            return coords, "geocode"

        if with_coords:
            best = max(with_coords, key=lambda i: (i.text_score, i.is_featured))
            return (float(best.latitude), float(best.longitude)), "match"

        return DEFAULT_CENTER, "default"

    def _geocode(self, text: str) -> Optional[Tuple[float, float]]:
        text = text.strip()
        if not text:
            return None

        cache_key = "geocode:v2:" + hashlib.md5(text.lower().encode("utf-8")).hexdigest()
        cached = cache.get(cache_key)
        if cached is not None:
            return tuple(cached) if cached else None  # [] = cached miss

        api_key = getattr(settings, "GOOGLE_MAPS_API_KEY", None)
        if not api_key:
            return None

        try:
            response = requests.get(
                "https://maps.googleapis.com/maps/api/geocode/json",
                params={
                    "address": text,
                    "components": "country:KE",
                    "region": "ke",
                    "key": api_key,
                },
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

    # ------------------------------------------------------------------
    # Nearby fetch + ranking
    # ------------------------------------------------------------------
    def _fetch_nearby(self, model_cls, pillar, select, center, radius_km, exclude_ids):
        """Cheap bounding-box prefilter in SQL; exact distance is checked in _rank."""
        lat, lng = center
        lat_delta = radius_km / 111.0
        lng_delta = radius_km / (111.0 * max(math.cos(math.radians(lat)), 0.01))

        qs = (
            model_cls.objects.filter(
                status=ServiceStatus.APPROVED,
                latitude__isnull=False,
                longitude__isnull=False,
                latitude__gte=lat - lat_delta,
                latitude__lte=lat + lat_delta,
                longitude__gte=lng - lng_delta,
                longitude__lte=lng + lng_delta,
            )
            .exclude(id__in=exclude_ids)
            .select_related(*select)
            .order_by("-is_featured", "-updated_at")[:MAX_CANDIDATES]
        )

        items = list(qs)
        for item in items:
            item.pillar_type = pillar
            item.text_matched = False
            item.text_score = 0.0
            item.title_strong = False
        return items

    def _rank(self, items, center, radius_km, has_terms: bool):
        """
        Score (max ~100):
          text relevance  0-60  (title hits count most, phrase-in-title bonus)
          proximity       0-35  (0-60 when there is no text query)
          featured        10
        Text matches are never dropped for being far away; purely-nearby items
        must be inside the radius.
        """
        distance_weight = 35.0 if has_terms else 60.0
        ranked = []

        for item in items:
            if item.latitude is not None and item.longitude is not None:
                item.calculated_distance_km = haversine_km(
                    center[0], center[1], float(item.latitude), float(item.longitude)
                )
            else:
                item.calculated_distance_km = None

            dist = item.calculated_distance_km
            in_radius = dist is not None and dist <= radius_km
            if not item.text_matched and not in_radius:
                continue

            distance_score = distance_weight * max(0.0, 1.0 - dist / radius_km) if in_radius else 0.0
            featured_score = 10.0 if item.is_featured else 0.0
            item.score = round(min(item.text_score + distance_score + featured_score, 100.0), 2)
            ranked.append(item)

        ranked.sort(key=lambda i: (-i.score, i.title.lower()))
        return ranked

    # ------------------------------------------------------------------
    # Result partitioning
    # ------------------------------------------------------------------
    def _partition(self, pillar: str, ranked: Dict[str, list]):
        keys = {p: key for p, _m, key, _s in PILLAR_CONFIG}
        cross_sell = {key: [] for key in keys.values()}

        if pillar in keys:
            # Own pillar + strong title matches from other pillars (so a search for an
            # exact service name is never hidden just because of a keyword like "park").
            candidates = list(ranked[pillar])
            for other, items in ranked.items():
                if other != pillar:
                    candidates += [i for i in items if i.title_strong]
        else:
            candidates = [i for items in ranked.values() for i in items]

        candidates.sort(key=lambda i: (-i.score, i.title.lower()))
        primary = candidates[:PRIMARY_LIMIT]
        used = {(i.pillar_type, i.id) for i in primary}

        for p, items in ranked.items():
            if p == pillar:
                continue
            cross_sell[keys[p]] = [i for i in items if (p, i.id) not in used][:CROSS_SELL_LIMIT]

        return primary, cross_sell

    # ------------------------------------------------------------------
    # Cover images (batched)
    # ------------------------------------------------------------------
    @staticmethod
    def _attach_cover_images(items, request) -> None:
        print(f"[IMG-DEBUG] _attach_cover_images called with {len(items)} items", flush=True)
        if not items:
            return

        by_model = defaultdict(list)
        for item in items:
            item.cover_image_url = None  # safe default
            by_model[type(item)].append(item)

        for model_cls, group in by_model.items():
            try:
                content_type = ContentType.objects.get_for_model(model_cls)
                ids = {item.id for item in group}
                print(
                    f"[IMG-DEBUG] {model_cls.__name__}: content_type={content_type} "
                    f"(id={content_type.id}), {len(ids)} ids, sample id types="
                    f"{[type(i).__name__ for i in list(ids)[:2]]}",
                    flush=True,
                )

                media_qs = (
                    ServiceMedia.objects.filter(content_type=content_type, object_id__in=ids)
                    .order_by("-is_cover", "display_order", "-created_at")
                )
                media_rows = list(media_qs)
                print(f"[IMG-DEBUG] {model_cls.__name__}: {len(media_rows)} ServiceMedia rows found", flush=True)

                # Also check what exists for this content type at all
                total_for_ct = ServiceMedia.objects.filter(content_type=content_type).count()
                sample = ServiceMedia.objects.filter(content_type=content_type).values_list("object_id", flat=True)[:3]
                print(
                    f"[IMG-DEBUG] {model_cls.__name__}: {total_for_ct} total media rows for this content type, "
                    f"sample object_ids={list(sample)}",
                    flush=True,
                )

                first_media = {}
                for media in media_rows:
                    key = str(media.object_id)
                    print(
                        f"[IMG-DEBUG]   media id={media.id} object_id={key} "
                        f"is_cover={getattr(media, 'is_cover', None)} "
                        f"file={'<empty>' if not media.file else media.file.name}",
                        flush=True,
                    )
                    if key not in first_media and media.file:
                        first_media[key] = media

                for item in group:
                    media = first_media.get(str(item.id))
                    if media:
                        url = media.file.url
                        item.cover_image_url = request.build_absolute_uri(url) if request else url
                    print(
                        f"[IMG-DEBUG] {model_cls.__name__} {item.id} '{item.title}' -> "
                        f"{item.cover_image_url}",
                        flush=True,
                    )
            except Exception:
                import traceback
                print(f"[IMG-DEBUG] EXCEPTION for {model_cls.__name__}:\n{traceback.format_exc()}", flush=True)
                logger.exception("Failed to attach cover images for %s", model_cls.__name__)

    # ------------------------------------------------------------------
    # Formatting
    # ------------------------------------------------------------------
    @staticmethod
    def _format_item(item, detail_serializer):
        distance = getattr(item, "calculated_distance_km", None)
        cover_url = getattr(item, "cover_image_url", None)

        pillar_details = dict(detail_serializer.get_pillar_details(item) or {})
        pillar_details["image_url"] = cover_url

        return {
            "id": str(item.id),
            "pillar": getattr(item, "pillar_type", "STAY"),
            "title": item.title,
            "tagline": item.tagline,
            "city_county": item.city_county,
            "latitude": float(item.latitude) if item.latitude is not None else None,
            "longitude": float(item.longitude) if item.longitude is not None else None,
            "base_price": item.base_price,
            "currency": item.currency,
            "rate_unit": item.rate_unit,
            "is_featured": item.is_featured,
            "category": getattr(item, "category", ""),
            "distance_km": round(distance, 2) if distance is not None else None,
            "score": getattr(item, "score", 0.0),
            "cover_image_url": cover_url,
            "pillar_details": pillar_details,
        }
#ADD CACHING TO REDUCE GOOGLE GEOCODING COST
import math
import difflib
import requests
from decimal import Decimal

from django.conf import settings
from django.db.models import Q, F, FloatField, ExpressionWrapper, Value
from django.db.models.functions import ACos, Cos, Radians, Sin

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework import status

from services.models import (
    StayService, RideService, GoService,
    ServiceStatus
)
from .serializers import GlobalSearchResponseSerializer, UnifiedServiceSearchResultSerializer

# ==========================================
# EXPANDED PILLAR KEYWORDS & SLANG
# ==========================================
PILLAR_KEYWORDS = {
    "STAY": [
        "stay", "stays", "sleep", "lodge", "lodging", "hotel", "hotels", "bnb", "bnbs", 
        "villa", "villas", "apartment", "apartments", "resort", "resorts", "campsite", 
        "camp", "glamping", "tent", "room", "rooms", "house", "cottage", "cabin",
        "airbnb", "air bnb", "banda", "bandas", "hostel", "getaway"
    ],
    "GO": [
        "go", "gos", "do", "things to do", "hike", "hiking", "trek", "trekking", 
        "tour", "tours", "activity", "activities", "adventure", "adventures", 
        "excursion", "walk", "safari", "game drive", "boating", "boat ride", 
        "water sports", "zip line", "zipline", "rafting", "museum", "park", 
        "entry", "ticket", "experience", "nightlife", "food", "tasting",
        "sightseeing", "nature", "crater", "waterfall", "monument", "culture"
    ],
    "RIDE": [
        "ride", "rides", "car", "cars", "drive", "taxi", "cab", "chauffeur", 
        "transfer", "airport transfer", "rental", "hire", "car hire", "car rental", 
        "self drive", "self-drive", "4x4", "landcruiser", "prado", "van", "tour van", 
        "coaster", "bus", "bike", "scooter", "motorbike", "boat charter", "yacht"
    ]
}


class GlobalSearchView(APIView):
    permission_classes = [AllowAny]  # Public access for search on home page

    def get(self, request, *args, **kwargs):
        raw_query = request.query_params.get("q", "").strip()
        lat_param = request.query_params.get("lat")
        lng_param = request.query_params.get("lng")
        radius_km = float(request.query_params.get("radius", 35.0))

        if not raw_query and not (lat_param and lng_param):
            return Response(
                {"error": "Provide a location text search ('q') or latitude/longitude coordinates."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # 1. Intent & Location Parsing
        detected_pillar, cleaned_location_query = self._parse_intent(raw_query)

        # 2. Dynamic Geocoding via Google Maps API
        center_lat, center_lng = self._resolve_coordinates(cleaned_location_query, lat_param, lng_param)

        # 3. Query & Rank Services
        stays_qs = self._query_pillar(StayService, "STAY", cleaned_location_query, center_lat, center_lng, radius_km)
        go_qs = self._query_pillar(GoService, "GO", cleaned_location_query, center_lat, center_lng, radius_km)
        rides_qs = self._query_pillar(RideService, "RIDE", cleaned_location_query, center_lat, center_lng, radius_km)

        # 4. Partition Primary Results vs Cross-Sell
        primary_results = []
        cross_sell = {"stays": [], "go": [], "rides": []}

        if detected_pillar == "STAY":
            primary_results = stays_qs[:20]
            cross_sell["go"] = go_qs[:5]
            cross_sell["rides"] = rides_qs[:5]
        elif detected_pillar == "GO":
            primary_results = go_qs[:20]
            cross_sell["stays"] = stays_qs[:5]
            cross_sell["rides"] = rides_qs[:5]
        elif detected_pillar == "RIDE":
            primary_results = rides_qs[:20]
            cross_sell["stays"] = stays_qs[:5]
            cross_sell["go"] = go_qs[:5]
        else:  # ALL
            combined = sorted(stays_qs + go_qs, key=lambda x: x.score, reverse=True)
            primary_results = combined[:20]
            cross_sell["rides"] = rides_qs[:5]

        # 5. Build Response
        response_data = {
            "query": raw_query,
            "location_searched": cleaned_location_query or "Coordinate Search",
            "detected_pillar": detected_pillar,
            "map_center": {"lat": center_lat, "lng": center_lng},
            "primary_results": [self._format_item(item) for item in primary_results],
            "cross_sell": {
                "stays": [self._format_item(item) for item in cross_sell["stays"]],
                "go": [self._format_item(item) for item in cross_sell["go"]],
                "rides": [self._format_item(item) for item in cross_sell["rides"]],
            }
        }

        serializer = GlobalSearchResponseSerializer(data=response_data)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def _parse_intent(self, query_str: str):
        """
        Splits user input into intent (STAY, GO, RIDE, ALL) and clean location query.
        Uses fuzzy matching (difflib) to tolerate minor spelling mistakes.
        """
        if not query_str:
            return "ALL", ""

        words = query_str.lower().split()
        detected_pillar = "ALL"
        location_words = []

        for word in words:
            found_pillar = None
            for pillar, keywords in PILLAR_KEYWORDS.items():
                # Direct check OR fuzzy match with 80% similarity threshold
                matches = difflib.get_close_matches(word, keywords, n=1, cutoff=0.80)
                if word in keywords or matches:
                    found_pillar = pillar
                    break

            if found_pillar and detected_pillar == "ALL":
                detected_pillar = found_pillar
            else:
                location_words.append(word)

        cleaned_location = " ".join(location_words).strip()
        return detected_pillar, cleaned_location

    def _resolve_coordinates(self, location_text: str, lat_param, lng_param):
        """
        Resolves lat/lng using explicit client parameters or Google Maps Geocoding API.
        Enables searching any place, landmark, town, or street globally.
        """
        # 1. Direct Lat/Lng Parameters from Map Viewport or Device GPS
        if lat_param and lng_param:
            try:
                return float(lat_param), float(lng_param)
            except ValueError:
                pass

        # 2. Dynamic Geocoding via Google Maps API
        if location_text:
            google_api_key = getattr(settings, "GOOGLE_MAPS_API_KEY", None)
            if google_api_key:
                try:
                    url = "https://maps.googleapis.com/maps/api/geocode/json"
                    params = {
                        "address": f"{location_text}, Kenya",  # Default bias to Kenya
                        "key": google_api_key
                    }
                    response = requests.get(url, params=params, timeout=3)
                    data = response.json()
                    
                    if data.get("status") == "OK" and data.get("results"):
                        location = data["results"][0]["geometry"]["location"]
                        return location["lat"], location["lng"]
                except Exception as e:
                    # Log error in production and proceed to fallback
                    pass

        # 3. Default Fallback: Nairobi City Center
        return -1.286389, 36.817223

    def _query_pillar(self, model_cls, pillar_type: str, location_query: str, center_lat: float, center_lng: float, radius_km: float):
        """Executes text filtering, distance annotation, and scoring algorithm."""
        qs = model_cls.objects.filter(status=ServiceStatus.APPROVED)

        # 1. Text & Location Filters
        if location_query:
            qs = qs.filter(
                Q(city_county__icontains=location_query) |
                Q(physical_address__icontains=location_query) |
                Q(title__icontains=location_query) |
                Q(description__icontains=location_query)
            )

        # 2. Haversine Distance Formula in ORM
        rad_lat = math.radians(center_lat)
        rad_lng = math.radians(center_lng)

        distance_expr = ExpressionWrapper(
            6371 * ACos(
                Cos(Value(rad_lat)) * Cos(Radians(F('latitude'))) *
                Cos(Radians(F('longitude')) - Value(rad_lng)) +
                Sin(Value(rad_lat)) * Sin(Radians(F('latitude')))
            ),
            output_field=FloatField()
        )

        qs = qs.filter(latitude__isnull=False, longitude__isnull=False)
        qs = qs.annotate(calculated_distance_km=distance_expr).filter(calculated_distance_km__lte=radius_km)

        results = list(qs)

        # 3. Dynamic Priority Ranking Calculation
        for item in results:
            item.pillar_type = pillar_type
            
            # Featured Weight (40%)
            featured_score = 40.0 if item.is_featured else 0.0
            
            # Proximity Score (40%)
            distance_ratio = max(0.0, 1.0 - (item.calculated_distance_km / radius_km))
            distance_score = distance_ratio * 40.0

            # Title Matching Bonus (20%)
            title_score = 0.0
            if location_query and location_query.lower() in item.title.lower():
                title_score = 20.0

            item.score = round(featured_score + distance_score + title_score, 2)

        # Sort descending by calculated score
        results.sort(key=lambda x: x.score, reverse=True)
        return results

    def _format_item(self, item):
        """Prepares dictionary representation for list formatting."""
        return {
            "id": str(item.id),
            "pillar": getattr(item, "pillar_type", "STAY"),
            "title": item.title,
            "tagline": item.tagline,
            "city_county": item.city_county,
            "latitude": float(item.latitude) if item.latitude else None,
            "longitude": float(item.longitude) if item.longitude else None,
            "base_price": item.base_price,
            "currency": item.currency,
            "rate_unit": item.rate_unit,
            "is_featured": item.is_featured,
            "category": getattr(item, "category", ""),
            "distance_km": round(getattr(item, "calculated_distance_km", 0.0), 2),
            "score": getattr(item, "score", 0.0),
            "pillar_details": UnifiedServiceSearchResultSerializer().get_pillar_details(item)
        }
from django.shortcuts import render

# Create your views here.
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from .models import StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer
from rest_framework import serializers

import logging
from rest_framework import viewsets, permissions, serializers
from .models import StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer

logger = logging.getLogger(__name__)


import logging
from rest_framework import viewsets, permissions, serializers
from .models import StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer

logger = logging.getLogger(__name__)

import logging
import json
from rest_framework import viewsets, permissions, serializers
from .models import StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer

logger = logging.getLogger(__name__)


import json
import logging
from rest_framework import viewsets, permissions, serializers
from services.models import StayService, RideService, GoService, ServiceStatus
from services.serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer

logger = logging.getLogger(__name__)


import json
import logging
from rest_framework import viewsets, permissions, serializers
from django.db import connection
from .models import StayService, RideService, GoService, ServiceStatus
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer

logger = logging.getLogger(__name__)


class BaseServiceViewSet(viewsets.ModelViewSet):
    """Base ViewSet enforcing provider ownership upon creation with detailed debug printing."""
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_profile(self, user):
        """Direct traversal: User -> profile (UserProfile) -> provider_profile (ProviderProfile)"""
        if user and user.is_authenticated and hasattr(user, "profile"):
            if hasattr(user.profile, "provider_profile"):
                return user.profile.provider_profile
        return None

    def get_serializer_context(self):
        """Ensure request context is explicitly logged & passed to serializers."""
        context = super().get_serializer_context()
        print(f"🔍 [SERIALIZER CONTEXT] Action: {self.action} | Has Request: {'request' in context}")
        return context

    def get_queryset(self):
        user = self.request.user
        provider_profile = self._get_provider_profile(user)

        print(f"\n--- [GET_QUERYSET] Action: '{self.action}' | Model: {self.model.__name__} ---")
        print(f"👤 User: {user} (ID: {user.id})")

        if provider_profile:
            effective_org = provider_profile.organization or provider_profile
            is_member = provider_profile.organization is not None

            print(f"🏢 Provider: {provider_profile.business_name} (ID: {provider_profile.id})")
            print(f"🔗 Is Org Member: {is_member} | Effective Org: {effective_org.business_name} (ID: {effective_org.id})")

            # For RideService, if the user is a fleet driver, include assigned rides
            if is_member and self.model == RideService:
                from django.db.models import Q
                qs = self.model.objects.filter(
                    Q(organization=provider_profile) | Q(assigned_driver=provider_profile)
                )
            else:
                qs = self.model.objects.filter(organization=effective_org)

            print(f"📊 Queryset Count: {qs.count()}")
            return qs

        print("⚠️ [GET_QUERYSET] No ProviderProfile found - returning empty queryset.")
        return self.model.objects.none()

    def list(self, request, *args, **kwargs):
        print(f"\n================ [LIST {self.model.__name__.upper()} REQUEST] ================")
        response = super().list(request, *args, **kwargs)
        print(f"✅ List returned {len(response.data)} items | Total SQL Queries: {len(connection.queries)}")
        print("==================================================================\n")
        return response

    def retrieve(self, request, *args, **kwargs):
        lookup_id = kwargs.get(self.lookup_field or 'pk')
        print(f"\n================ [RETRIEVE {self.model.__name__.upper()} DETAILS] ================")
        print(f"🔍 Fetching ID: {lookup_id} for User: {request.user.email}")
        
        response = super().retrieve(request, *args, **kwargs)
        
        print("📄 Serialized Output Payload:")
        print(json.dumps(response.data, indent=2, default=str))
        print("==================================================================\n")
        return response

    def create(self, request, *args, **kwargs):
        print(f"\n================ [CREATE {self.model.__name__.upper()} REQUEST] ================")
        print(f"User: {request.user} (ID: {request.user.id})")
        print(f"Headers Content-Type: {request.content_type}")
        print("Data Payload:")
        print(json.dumps(request.data, indent=2, default=str))

        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            print("\n❌ [CREATE SERIALIZER VALIDATION FAILED]")
            print(json.dumps(serializer.errors, indent=2, default=str))
            print("==================================================================\n")
            return super().create(request, *args, **kwargs)

        print("✅ [CREATE SERIALIZER VALIDATION PASSED]")
        response = super().create(request, *args, **kwargs)
        print("==================================================================\n")
        return response

    def perform_create(self, serializer):
        user = self.request.user
        provider_profile = self._get_provider_profile(user)

        if not provider_profile:
            logger.warning(f"[REJECTED] User {user.id} ({user.email}) lacks an active ProviderProfile.")
            raise serializers.ValidationError({
                "detail": "User is not registered as a service provider."
            })

        effective_org = provider_profile.organization or provider_profile
        print(f"✅ [APPROVED] Registering for Org: {effective_org.business_name} ({effective_org.id})")
        
        serializer.save(
            organization=effective_org,
            status=ServiceStatus.PENDING_APPROVAL
        )

    def update(self, request, *args, **kwargs):
        lookup_id = kwargs.get(self.lookup_field or 'pk')
        print(f"\n================ [UPDATE {self.model.__name__.upper()} REQUEST] ================")
        print(f"Target ID: {lookup_id} | Partial Update: {kwargs.get('partial', False)}")
        print("Incoming Update Data:")
        print(json.dumps(request.data, indent=2, default=str))

        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)

        if not serializer.is_valid():
            print("\n❌ [UPDATE SERIALIZER VALIDATION FAILED]")
            print(json.dumps(serializer.errors, indent=2, default=str))
            print("==================================================================\n")
            return Response(serializer.errors, status=400)

        print("✅ [UPDATE SERIALIZER VALIDATION PASSED]")
        response = super().update(request, *args, **kwargs)

        print("📄 Updated Object Result:")
        print(json.dumps(response.data, indent=2, default=str))
        print("==================================================================\n")
        return response

    def perform_update(self, serializer):
        user = self.request.user
        provider_profile = self._get_provider_profile(user)

        if not provider_profile:
            print("❌ [PERFORM_UPDATE FAILED] User lacks ProviderProfile permission.")
            raise serializers.ValidationError({"detail": "Permission denied."})

        print(f"🔄 [PERFORM_UPDATE] Updating Service ID: {serializer.instance.id} | Status reset to PENDING_APPROVAL")
        serializer.save(status=ServiceStatus.PENDING_APPROVAL)

    def destroy(self, request, *args, **kwargs):
        lookup_id = kwargs.get(self.lookup_field or 'pk')
        print(f"\n================ [DELETE {self.model.__name__.upper()} REQUEST] ================")
        print(f"🗑️ Deleting Service ID: {lookup_id} | Requested By: {request.user.email}")
        response = super().destroy(request, *args, **kwargs)
        print("✅ [DELETED SUCCESSFULLY]")
        print("==================================================================\n")
        return response


class StayServiceViewSet(BaseServiceViewSet):
    model = StayService
    queryset = StayService.objects.all()
    serializer_class = StayServiceSerializer


class RideServiceViewSet(BaseServiceViewSet):
    model = RideService
    queryset = RideService.objects.all()
    serializer_class = RideServiceSerializer


class GoServiceViewSet(BaseServiceViewSet):
    model = GoService
    queryset = GoService.objects.all()
    serializer_class = GoServiceSerializer
    
import json
import logging
import os
from rest_framework import viewsets, permissions, status, serializers
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser, FormParser

from .models import ServiceMedia
from .serializers import ServiceMediaSerializer
from .utils import compress_and_optimize_video  # Import the utility function

logger = logging.getLogger(__name__)


class ServiceMediaViewSet(viewsets.ModelViewSet):
    """ViewSet dedicated to uploading, viewing, and managing media files for services."""
    queryset = ServiceMedia.objects.all()
    serializer_class = ServiceMediaSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def _get_provider_profile(self, user):
        """Direct traversal: User -> profile (UserProfile) -> provider_profile (ProviderProfile)"""
        if user and user.is_authenticated and hasattr(user, "profile"):
            if hasattr(user.profile, "provider_profile"):
                return user.profile.provider_profile
        return None

    def create(self, request, *args, **kwargs):
        print("\n======== [ServiceMedia Upload Request] ========")
        print("User:", request.user)
        print("RAW DATA:", request.data)
        print("FILES:", request.FILES)
        
        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            print("❌ SERIALIZER ERRORS:", serializer.errors)
            print("===============================================\n")
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        print("✅ SUCCESSFULLY CREATED MEDIA ID:", serializer.data.get("id"))
        print("===============================================\n")
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def get_queryset(self):
        """Filter media by service_id if provided, and restrict to services owned by effective org."""
        queryset = super().get_queryset()
        user = self.request.user
        provider_profile = self._get_provider_profile(user)

        if not provider_profile:
            return ServiceMedia.objects.none()

        effective_org = provider_profile.organization or provider_profile
        
        service_id = self.request.query_params.get("service_id")
        if service_id:
            queryset = queryset.filter(object_id=service_id)

        return queryset

    def perform_create(self, serializer):
        user = self.request.user
        provider_profile = self._get_provider_profile(user)

        if not provider_profile:
            logger.warning(f"[REJECTED MEDIA UPLOAD] User {user.id} ({user.email}) lacks an active ProviderProfile.")
            raise PermissionDenied("You must be registered as a service provider to upload media.")

        effective_org = provider_profile.organization or provider_profile

        service_obj = serializer.validated_data["service_obj"]
        service_org = getattr(service_obj, "organization", None)
        assigned_provider = getattr(service_obj, "assigned_provider", None) or getattr(service_obj, "provider", None)

        is_authorized = (
            (service_org and service_org == effective_org) or 
            (assigned_provider and (assigned_provider == provider_profile or assigned_provider == effective_org))
        )

        if not is_authorized:
            logger.warning(
                f"[PERMIT DENIED] Provider {provider_profile.id} (Org: {effective_org.id}) "
                f"attempted to upload media for Service {service_obj.id} owned by Org: {service_org}"
            )
            raise PermissionDenied("You do not have permission to add media to this service.")

        # 1. Save instance to disk
        media_instance = serializer.save()

        # 2. Check if media is a VIDEO and compress/optimize it
        media_type = getattr(media_instance, "media_type", "") or ""
        if media_type.upper() == "VIDEO" or (media_instance.file and media_instance.file.name.endswith(('.mp4', '.mov', '.m4v'))):
            file_path = media_instance.file.path
            if os.path.exists(file_path):
                logger.info(f"Compressing video file: {file_path}")
                compress_and_optimize_video(file_path)





import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.db.models import Q
from django.db import connection
from .models import StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer

logger = logging.getLogger(__name__)


class ProviderServicesSummaryView(APIView):
    """
    Fetches services for the authenticated provider based on organizational membership:
    - Primary Organizations: Fetch all services owned by the organization.
    - Member Providers: Fetch only services directly owned by them OR assigned to them as driver/guide.
    """
    permission_classes = [IsAuthenticated]

    def _get_provider_profile(self, user):
        """Direct attribute traversal via user.profile.provider_profile."""
        if user and user.is_authenticated and hasattr(user, "profile"):
            if hasattr(user.profile, "provider_profile"):
                return user.profile.provider_profile
        return None

    def get(self, request):
        provider_profile = self._get_provider_profile(request.user)
        if not provider_profile:
            print("❌ [DEBUG] Request rejected: User is not a registered provider.")
            return Response(
                {"detail": "User is not a registered service provider."},
                status=status.HTTP_403_FORBIDDEN
            )

        # Determine effective parent organization vs member status
        effective_org = provider_profile.organization or provider_profile
        is_member = provider_profile.organization is not None

        print("\n==================== [PROVIDER SUMMARY DEBUG] ====================")
        print(f"👤 User: {request.user.email} (ID: {request.user.id})")
        print(f"🏢 Provider Profile ID: {provider_profile.id} [{provider_profile.business_name}]")
        print(f"🔗 Is Member: {is_member} | Effective Org ID: {effective_org.id}")

        if is_member:
            # Member account (e.g. John Tours): restrict to owned OR assigned listings
            stays = StayService.objects.filter(organization=provider_profile)

            rides = RideService.objects.filter(
                Q(organization=provider_profile) | Q(assigned_driver=provider_profile)
            )

            gos = GoService.objects.filter(
                Q(organization=provider_profile) | Q(assigned_guide=provider_profile)
            )
        else:
            # Primary Organization (e.g. ABC Tours): fetch all organization listings
            stays = StayService.objects.filter(organization=effective_org)
            rides = RideService.objects.filter(organization=effective_org)
            gos = GoService.objects.filter(organization=effective_org)

        # Optimize queries with select_related for organization
        stays = stays.select_related("organization")
        rides = rides.select_related("organization", "assigned_driver")
        gos = gos.select_related("organization", "assigned_guide")

        # Serializing responses with request context
        stay_data = StayServiceSerializer(stays, many=True, context={'request': request}).data
        ride_data = RideServiceSerializer(rides, many=True, context={'request': request}).data
        go_data = GoServiceSerializer(gos, many=True, context={'request': request}).data

        # --- Printed Output Inspections ---
        print(f"\n📊 Summary Counts:")
        print(f"  - Stay Services: {len(stay_data)}")
        print(f"  - Ride Services: {len(ride_data)}")
        print(f"  - Go Services:   {len(go_data)}")

        print("\n🚗 Ride Services Serialized Output:")
        for ride in ride_data:
            print(
                f"  • ID: {ride.get('id')} | Title: {ride.get('title')} | "
                f"Assigned Driver: {ride.get('assigned_driver')} | "
                f"Is Current User Driver: {ride.get('is_current_user_assigned_driver')}"
            )

        print(f"⚡ Total SQL Queries Executed: {len(connection.queries)}")
        print("==================================================================\n")

        return Response({
            "stay_services": stay_data,
            "ride_services": ride_data,
            "go_services": go_data,
        }, status=status.HTTP_200_OK)









from django.contrib.contenttypes.models import ContentType
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
import redis
from django.conf import settings

from search.serializers import UnifiedServiceSearchResultSerializer
from services.models import GoService, RideService, ServiceMedia, StayService

import redis
from django.conf import settings

REDIS_URL = getattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0")

# Synchronous Redis client for REST endpoint views (forces RESP2 for Windows Redis)
r = redis.from_url(
    REDIS_URL,
    protocol=2,
    decode_responses=True
)

class AreaServicesViewSet(viewsets.ViewSet):
    """
    Public API ViewSet for querying active services (Stays, Rides, Go) 
    within a map viewport or radius.
    """
    permission_classes = [permissions.AllowAny]

    def _filter_by_area(self, queryset, sw_lat, sw_lng, ne_lat, ne_lng, lat, lng, radius_km):
        """Helper method to apply bounding box or radius coordinate filters for static assets."""
        # 1. Bounding Box Filter (Map Pan/Zoom)
        if all([sw_lat is not None, sw_lng is not None, ne_lat is not None, ne_lng is not None]):
            return queryset.filter(
                latitude__gte=sw_lat,
                latitude__lte=ne_lat,
                longitude__gte=sw_lng,
                longitude__lte=ne_lng,
            )
        # 2. Point + Radius Filter (Initial GPS / Center)
        elif lat is not None and lng is not None:
            lat_delta = radius_km / 111.0
            lng_delta = radius_km / (111.0 * max(abs(lat), 1e-5))

            return queryset.filter(
                latitude__gte=lat - lat_delta,
                latitude__lte=lat + lat_delta,
                longitude__gte=lng - lng_delta,
                longitude__lte=lng + lng_delta,
            )
        return queryset

    def _get_live_nearby_drivers(self, sw_lat, sw_lng, ne_lat, ne_lng, lat, lng, radius_km):
            """
            Queries Redis GEO index for provider_ids that fall within the current viewport or radius.
            Uses GEORADIUS for backward compatibility with Redis < 6.2.
            Returns a dictionary mapping provider_id (str) -> dict(latitude, longitude, distance_km)
            """
            # Determine center point and radius for Redis search
            if lat is not None and lng is not None:
                center_lat, center_lng = lat, lng
                search_radius = radius_km
            elif all([sw_lat is not None, sw_lng is not None, ne_lat is not None, ne_lng is not None]):
                center_lat = (sw_lat + ne_lat) / 2.0
                center_lng = (sw_lng + ne_lng) / 2.0
                lat_diff = (ne_lat - sw_lat) * 111.0 / 2.0
                lng_diff = (ne_lng - sw_lng) * 111.0 / 2.0
                search_radius = max(lat_diff, lng_diff, 5.0)
            else:
                return {}

            try:
                # 🌟 Uses georadius (Redis 3.2+) instead of geosearch (Redis 6.2+)
                raw_drivers = r.georadius(
                    name="drivers_locations",
                    longitude=float(center_lng),
                    latitude=float(center_lat),
                    radius=float(search_radius),
                    unit="km",
                    withcoord=True,
                    withdist=True
                )
                
                drivers_map = {}
                for item in raw_drivers:
                    provider_id, distance, coords = str(item[0]), item[1], item[2]
                    driver_lng, driver_lat = coords[0], coords[1]

                    # Double-check bounding box filtering if viewport coordinates are given
                    if all([sw_lat is not None, sw_lng is not None, ne_lat is not None, ne_lng is not None]):
                        if not (sw_lat <= driver_lat <= ne_lat and sw_lng <= driver_lng <= ne_lng):
                            continue

                    drivers_map[provider_id] = {
                        "latitude": driver_lat,
                        "longitude": driver_lng,
                        "distance_km": round(distance, 2)
                    }
                return drivers_map
            except Exception as e:
                print(f"[AreaServicesViewSet] Redis GEORADIUS error: {e}")
                return {}
                
    def _get_cover_image(self, item, request=None):
        try:
            content_type = ContentType.objects.get_for_model(item)
            media = ServiceMedia.objects.filter(
                content_type=content_type, 
                object_id=item.id
            ).order_by("-is_cover", "display_order", "-created_at").first()

            if media and media.file:
                if request is not None:
                    return request.build_absolute_uri(media.file.url)
                return media.file.url
        except Exception:
            pass
        return None

    def _format_item(self, item, pillar_name, detail_serializer, request=None, override_lat=None, override_lng=None, distance_km=None):
        cover_url = self._get_cover_image(item, request=request)
        
        if request and not detail_serializer.context.get("request"):
            detail_serializer.context["request"] = request
            
        pillar_details = detail_serializer.get_pillar_details(item)
        pillar_details["image_url"] = cover_url

        # Dynamic location substitution for Rides
        final_lat = float(override_lat) if override_lat is not None else (float(item.latitude) if item.latitude is not None else None)
        final_lng = float(override_lng) if override_lng is not None else (float(item.longitude) if item.longitude is not None else None)

        return {
            "id": str(item.id),
            "pillar": pillar_name,
            "title": item.title,
            "tagline": getattr(item, "tagline", None),
            "city_county": getattr(item, "city_county", ""),
            "latitude": final_lat,
            "longitude": final_lng,
            "base_price": item.base_price,
            "currency": getattr(item, "currency", "KES"),
            "rate_unit": getattr(item, "rate_unit", "PER_TRIP"),
            "is_featured": getattr(item, "is_featured", False),
            "category": getattr(item, "category", ""),
            "distance_km": distance_km,
            "score": 100.0,
            "cover_image_url": cover_url,
            "pillar_details": pillar_details,
        }

    @action(detail=False, methods=["get"], url_path="in-area")
    def services_in_area(self, request):
        """
        GET /api/services/area/in-area/?sw_lat=...&sw_lng=...&ne_lat=...&ne_lng=...
        GET /api/services/area/in-area/?lat=...&lng=...&radius=10
        """
        try:
            sw_lat = float(request.query_params["sw_lat"]) if "sw_lat" in request.query_params else None
            sw_lng = float(request.query_params["sw_lng"]) if "sw_lng" in request.query_params else None
            ne_lat = float(request.query_params["ne_lat"]) if "ne_lat" in request.query_params else None
            ne_lng = float(request.query_params["ne_lng"]) if "ne_lng" in request.query_params else None

            lat = float(request.query_params["lat"]) if "lat" in request.query_params else None
            lng = float(request.query_params["lng"]) if "lng" in request.query_params else None
            radius_km = float(request.query_params.get("radius", 10.0))
        except ValueError:
            return Response(
                {"error": "Invalid location or bounding box parameters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 1. Filter Stays & Go services by static database coordinates
        stays_qs = self._filter_by_area(
            StayService.objects.filter(status="APPROVED"),
            sw_lat, sw_lng, ne_lat, ne_lng, lat, lng, radius_km
        )
        go_qs = self._filter_by_area(
            GoService.objects.filter(status="APPROVED"),
            sw_lat, sw_lng, ne_lat, ne_lng, lat, lng, radius_km
        )

        # 2. Get active live drivers from Redis GEOINDEX
        live_drivers = self._get_live_nearby_drivers(sw_lat, sw_lng, ne_lat, ne_lng, lat, lng, radius_km)
        active_provider_ids = list(live_drivers.keys())

        # 3. Filter RideService instances belonging ONLY to active live drivers using assigned_driver_id
        rides_qs = RideService.objects.filter(
            status="APPROVED",
            assigned_driver_id__in=active_provider_ids
        )

        detail_serializer = UnifiedServiceSearchResultSerializer(context={"request": request})

        # 4. Format items, overriding Ride coordinates with live GPS coordinates
        stays_data = [self._format_item(item, "STAY", detail_serializer, request=request) for item in stays_qs]
        go_data = [self._format_item(item, "GO", detail_serializer, request=request) for item in go_qs]

        rides_data = []
        for ride in rides_qs:
            # Match using assigned_driver_id converted to string
            p_id = str(ride.assigned_driver_id)
            driver_info = live_drivers.get(p_id)
            if driver_info:
                rides_data.append(
                    self._format_item(
                        ride,
                        "RIDE",
                        detail_serializer,
                        request=request,
                        override_lat=driver_info["latitude"],
                        override_lng=driver_info["longitude"],
                        distance_km=driver_info["distance_km"]
                    )
                )

        all_primary = stays_data + rides_data + go_data

        # Calculate central point for map_center response
        center_lat = lat or ((sw_lat + ne_lat) / 2.0 if sw_lat is not None and ne_lat is not None else -1.286389)
        center_lng = lng or ((sw_lng + ne_lng) / 2.0 if sw_lng is not None and ne_lng is not None else 36.817223)

        return Response({
            "query": "area_search",
            "location_searched": None,
            "detected_pillar": "ALL",
            "map_center": {
                "lat": center_lat,
                "lng": center_lng,
            },
            "primary_results": all_primary,
            "nearby_services": {
                "stays": stays_data,
                "rides": rides_data,
                "go": go_data,
            },
            "cross_sell": {
                "stays": [],
                "rides": [],
                "go": []
            }
        })









from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

from services.models import StayService, RideService, GoService, ServiceStatus
from services.serializers import (
    StayServiceSerializer,
    RideServiceSerializer,
    GoServiceSerializer,
)

class PublicServiceDetailView(APIView):
    """
    Public API endpoint to retrieve full details for a single service by ID.
    GET /api/services/detail/<uuid:service_id>/
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, service_id, *args, **kwargs):
        service, serializer_cls, pillar_name = self._resolve_service(service_id)

        if not service:
            return Response(
                {"detail": "Service not found or is no longer available."},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = serializer_cls(service, context={"request": request})
        data = serializer.data
        data["pillar"] = pillar_name  # Injected so the Android app knows which UI specs layout to render

        return Response(data, status=status.HTTP_200_OK)

    def _resolve_service(self, service_id):
        pillars = [
            (StayService, StayServiceSerializer, "STAY"),
            (RideService, RideServiceSerializer, "RIDE"),
            (GoService, GoServiceSerializer, "GO"),
        ]
        for model_cls, serializer_cls, pillar_name in pillars:
            try:
                service = model_cls.objects.get(id=service_id, status=ServiceStatus.APPROVED)
                return service, serializer_cls, pillar_name
            except model_cls.DoesNotExist:
                continue
        return None, None, None






import json
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from django.db.models import Q
from .models import StayService, RideService, GoService, ServiceStatus
from .serializers import (
    StayExploreCardSerializer,
    RideExploreCardSerializer,
    GoExploreCardSerializer,
)

class ExploreFeedView(APIView):
    """
    Public discovery endpoint for approved services.
    Supports query filters: ?city=Nairobi&service_type=STAY&limit=10
    """
    permission_classes = [permissions.AllowAny] # Public access

    def _apply_common_filters(self, queryset, city, search_query):
        """Applies basic search and location filters to any service queryset."""
        queryset = queryset.filter(status=ServiceStatus.APPROVED)

        if city:
            queryset = queryset.filter(city_county__iexact=city)

        if search_query:
            queryset = queryset.filter(
                Q(title__icontains=search_query) | 
                Q(tagline__icontains=search_query) |
                Q(city_county__icontains=search_query)
            )

        return queryset

    def get(self, request):
        city = request.query_params.get("city")
        search_query = request.query_params.get("q")
        service_type = request.query_params.get("type") # STAY, RIDE, GO, or None (ALL)
        limit = int(request.query_params.get("limit", 10))

        print("\n================ [GET EXPLORE FEED REQUEST] ================")
        print(f"🔍 Filters -> City: {city} | Type: {service_type} | Query: {search_query} | Limit: {limit}")

        response_data = {}

        # 1. Fetch Stay Services
        if not service_type or service_type.upper() == "STAY":
            stays = StayService.objects.select_related("organization")
            stays = self._apply_common_filters(stays, city, search_query)
            stays = stays.order_by("-is_featured", "-created_at")[:limit]
            response_data["stays"] = StayExploreCardSerializer(stays, many=True, context={'request': request}).data

        # 2. Fetch Ride Services
        if not service_type or service_type.upper() == "RIDE":
            rides = RideService.objects.select_related("organization")
            rides = self._apply_common_filters(rides, city, search_query)
            rides = rides.order_by("-is_featured", "-created_at")[:limit]
            response_data["rides"] = RideExploreCardSerializer(rides, many=True, context={'request': request}).data

        # 3. Fetch Go Services
        if not service_type or service_type.upper() == "GO":
            gos = GoService.objects.select_related("organization")
            gos = self._apply_common_filters(gos, city, search_query)
            gos = gos.order_by("-is_featured", "-created_at")[:limit]
            response_data["experiences"] = GoExploreCardSerializer(gos, many=True, context={'request': request}).data

        # ── Diagnostic Print Inspection ─────────────────────────────
        print("\n📊 EXPLORE FEED RESPONSE PAYLOAD SUMMARY:")
        for key, services in response_data.items():
            print(f"\n📁 Category [{key.upper()}]: {len(services)} items returned.")
            for index, service in enumerate(services, 1):
                title = service.get("title")
                service_id = service.get("id")
                media_list = service.get("media")
                
                print(f"  {index}. [ID: {service_id}] '{title}'")
                if media_list is None:
                    print("     ⚠️ 'media' key is NULL in serialized JSON!")
                elif len(media_list) == 0:
                    print("     ⚠️ 'media' array is EMPTY ([])!")
                else:
                    print(f"     🖼️ media_count={len(media_list)}:")
                    for m in media_list:
                        file_path = m.get("file")
                        is_cover = m.get("is_cover")
                        print(f"        -> is_cover={is_cover} | file='{file_path}'")

        print("============================================================\n")

        return Response(response_data, status=status.HTTP_200_OK)






import json
from django.db import IntegrityError
from django.contrib.contenttypes.models import ContentType
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import Wishlist, WishlistItem
from .serializers import WishlistSerializer, WishlistItemSerializer, SERVICE_MODEL_MAP


class WishlistViewSet(viewsets.ModelViewSet):
    """ViewSet for managing user trip wishlists and toggling saved services."""
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = WishlistSerializer

    def get_queryset(self):
        user = self.request.user
        print(f"\n--- [WISHLIST GET_QUERYSET] Action: '{self.action}' | User: {user.email} ---")
        qs = Wishlist.objects.filter(user=user).prefetch_related("items")
        print(f"📊 Collections Found: {qs.count()}")
        return qs

    def perform_create(self, serializer):
        print(f"✅ [CREATE WISHLIST] '{serializer.validated_data.get('name')}' for {self.request.user.email}")
        serializer.save(user=self.request.user)

    @action(detail=True, methods=["post"], url_path="toggle-item")
    def toggle_item(self, request, pk=None):
        """
        Like/Unlike toggle endpoint for a specific collection.
        Payload: { "service_type": "stay" | "ride" | "go", "service_id": "<uuid>", "note": "optional" }
        """
        wishlist = self.get_object()
        print(f"\n================ [TOGGLE WISHLIST ITEM] ================")
        print(f"Collection: '{wishlist.name}' ({wishlist.id}) | User: {request.user.email}")
        print(f"Payload: {json.dumps(request.data, default=str)}")

        serializer = WishlistItemSerializer(data=request.data, context={"request": request})
        if not serializer.is_valid():
            print(f"❌ Validation Failed: {serializer.errors}")
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        content_type = serializer.validated_data["content_type"]
        object_id = serializer.validated_data["object_id"]
        note = serializer.validated_data.get("note", "")

        existing_item = WishlistItem.objects.filter(
            wishlist=wishlist,
            content_type=content_type,
            object_id=object_id
        ).first()

        if existing_item:
            existing_item.delete()
            wishlist.save(update_fields=["updated_at"]) # Bump collection timestamp
            print(f"💔 [REMOVED] Service {object_id} removed from '{wishlist.name}'")
            print("==================================================================\n")
            return Response(
                {"status": "removed", "message": "Removed from wishlist."}, 
                status=status.HTTP_200_OK
            )

        new_item = WishlistItem.objects.create(
            wishlist=wishlist,
            content_type=content_type,
            object_id=object_id,
            note=note
        )
        wishlist.save(update_fields=["updated_at"])
        print(f"❤️ [ADDED] Service {object_id} added to '{wishlist.name}'")
        print("==================================================================\n")
        
        out_serializer = WishlistItemSerializer(new_item, context={"request": request})
        return Response(
            {"status": "added", "item": out_serializer.data}, 
            status=status.HTTP_201_CREATED
        )

    @action(detail=False, methods=["get"], url_path="saved-ids")
    def saved_ids(self, request):
        """
        Lightweight endpoint returning all service IDs saved across all user wishlists.
        Useful on app launch so heart icons render filled/unfilled without heavy payloads.
        """
        items = WishlistItem.objects.filter(wishlist__user=request.user).select_related("content_type")
        result = {"stay": [], "ride": [], "go": []}
        
        reverse_map = {cls: key for key, cls in SERVICE_MODEL_MAP.items()}
        for item in items:
            key = reverse_map.get(item.content_type.model_class())
            if key:
                result[key].append(str(item.object_id))
                
        return Response(result, status=status.HTTP_200_OK)
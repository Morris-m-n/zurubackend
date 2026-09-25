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


class BaseServiceViewSet(viewsets.ModelViewSet):
    """Base ViewSet enforcing provider ownership upon creation."""
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_profile(self, user):
        """Direct traversal: User -> profile (UserProfile) -> provider_profile (ProviderProfile)"""
        if user and user.is_authenticated and hasattr(user, "profile"):
            if hasattr(user.profile, "provider_profile"):
                return user.profile.provider_profile
        return None

    def create(self, request, *args, **kwargs):
        # 🔍 LOG RAW FRONTEND PAYLOAD
        print("\n================ [INCOMING PAYLOAD FROM FRONTEND] ================")
        print(f"User: {request.user} (ID: {request.user.id})")
        print(f"Headers Content-Type: {request.content_type}")
        print("Data Payload:")
        print(json.dumps(request.data, indent=2, default=str))
        print("==================================================================\n")

        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            # 🔍 LOG SERIALIZER VALIDATION ERRORS
            print("\n❌ [SERIALIZER VALIDATION FAILED]")
            print(json.dumps(serializer.errors, indent=2, default=str))
            print("==================================================================\n")
            return super().create(request, *args, **kwargs)

        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        user = self.request.user
        provider_profile = self._get_provider_profile(user)

        if not provider_profile:
            logger.warning(f"[REJECTED] User {user.id} ({user.email}) lacks an active ProviderProfile.")
            raise serializers.ValidationError({
                "detail": "User is not registered as a service provider."
            })

        # Resolve primary organization (defaults to own profile if primary owner)
        effective_org = provider_profile.organization or provider_profile

        print(f"✅ [APPROVED] Registering for Org: {effective_org.business_name} ({effective_org.id})")
        
        # Force status to PENDING_APPROVAL upon provider creation
        serializer.save(
            organization=effective_org,
            status=ServiceStatus.PENDING_APPROVAL
        )

    def get_queryset(self):
        provider_profile = self._get_provider_profile(self.request.user)

        if provider_profile:
            effective_org = provider_profile.organization or provider_profile
            return self.model.objects.filter(organization=effective_org)

        return self.model.objects.none()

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

    
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from django.contrib.contenttypes.models import ContentType
from .models import ServiceMedia, StayService, RideService, GoService
from .serializers import ServiceMediaSerializer


class ServiceMediaViewSet(viewsets.ModelViewSet):
    """ViewSet dedicated to uploading, viewing, and managing media files for services."""
    queryset = ServiceMedia.objects.all()
    serializer_class = ServiceMediaSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]  # Allows file/multipart form data

    def get_queryset(self):
        queryset = super().get_queryset()
        service_id = self.request.query_params.get("service_id")
        
        if service_id:
            queryset = queryset.filter(object_id=service_id)
            
        return queryset

    def perform_create(self, serializer):
        # Enforce that user owns the service they are attaching media to
        service_obj = serializer.validated_data["service_obj"]
        provider_profile = getattr(self.request.user, "provider_profile", None)

        if not provider_profile or service_obj.organization != provider_profile:
            raise permissions.PermissionDenied("You do not have permission to add media to this service.")

        serializer.save()







from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.db.models import Q
from .models import StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer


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
            return Response(
                {"detail": "User is not a registered service provider."},
                status=status.HTTP_403_FORBIDDEN
            )

        # Determine effective parent organization vs member status
        effective_org = provider_profile.organization or provider_profile
        is_member = provider_profile.organization is not None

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

        return Response({
            "stay_services": StayServiceSerializer(stays, many=True, context={'request': request}).data,
            "ride_services": RideServiceSerializer(rides, many=True, context={'request': request}).data,
            "go_services": GoServiceSerializer(gos, many=True, context={'request': request}).data,
        }, status=status.HTTP_200_OK)
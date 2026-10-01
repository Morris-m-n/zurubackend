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

    def perform_update(self, serializer):
        user = self.request.user
        provider_profile = self._get_provider_profile(user)

        if not provider_profile:
            raise serializers.ValidationError({"detail": "Permission denied."})

        # Re-set status to PENDING_APPROVAL whenever the provider edits service parameters
        serializer.save(status=ServiceStatus.PENDING_APPROVAL)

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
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


class BaseServiceViewSet(viewsets.ModelViewSet):
    """Base ViewSet enforcing provider ownership upon creation."""
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_profile(self, user):
        """Direct attribute traversal with fallback for related_name variations."""
        if not user or not user.is_authenticated:
            return None
        
        # Try user.user_profile then fallback to user.profile
        user_prof = getattr(user, "user_profile", None) or getattr(user, "profile", None)
        if user_prof and hasattr(user_prof, "provider_profile"):
            return user_prof.provider_profile
        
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
        serializer.save(organization=effective_org)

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
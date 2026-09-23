from django.shortcuts import render

# Create your views here.
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from .models import StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer


class BaseServiceViewSet(viewsets.ModelViewSet):
    """Base ViewSet enforcing provider ownership upon creation."""
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        # Automatically attach the provider profile of the logged-in user
        provider_profile = getattr(self.request.user, "provider_profile", None)
        if not provider_profile:
            raise serializers.ValidationError({"detail": "User is not registered as a service provider."})
        serializer.save(organization=provider_profile)

    def get_queryset(self):
        # Filter services to only show those belonging to the authenticated provider
        user = self.request.user
        if hasattr(user, "provider_profile"):
            return self.model.objects.filter(organization=user.provider_profile)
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
from django.shortcuts import render

# Create your views here.
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.authentication import TokenAuthentication # or JWT/Firebase Auth
from django.shortcuts import get_object_or_404

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from users.models import ProviderProfile
from .serializers import ProviderFullDetailsSerializer


import logging

logger = logging.getLogger(__name__)

class ProviderMeDetailsView(APIView):
    """
    Fetch and update details for the authenticated user's Provider profile.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_queryset(self, user_profile):
        """Helper to fetch optimized provider profile."""
        return ProviderProfile.objects.select_related(
            'kyc_data'
        ).prefetch_related(
            'kyc_data__documents',
            'payout_methods'
        ).get(pk=user_profile.provider_profile.pk)

    def get(self, request):
        user_profile = getattr(request.user, 'profile', None)
        
        if not user_profile or not hasattr(user_profile, 'provider_profile'):
            return Response(
                {"detail": "Provider profile not found for this user."},
                status=status.HTTP_404_NOT_FOUND
            )

        provider = self._get_provider_queryset(user_profile)
        serializer = ProviderFullDetailsSerializer(provider, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request):
        user_profile = getattr(request.user, 'profile', None)

        if not user_profile or not hasattr(user_profile, 'provider_profile'):
            return Response(
                {"detail": "Provider profile not found for this user."},
                status=status.HTTP_404_NOT_FOUND
            )

        provider = self._get_provider_queryset(user_profile)

        # DEBUG PRINTS
        print("\n--- INCOMING REQUEST DATA ---")
        print(request.data)
        print("-----------------------------\n")

        serializer = ProviderFullDetailsSerializer(
            provider, 
            data=request.data, 
            partial=True
        )

        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)

        # DEBUG PRINTS FOR VALIDATION ERRORS
        print("\n--- SERIALIZER ERRORS ---")
        print(serializer.errors)
        print("-------------------------\n")

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


import os
import uuid
from django.core.files.storage import default_storage
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
# from users.views import FirebaseAuthentication
from users.models import ProviderProfile
from api.authentication import FirebaseAuthentication

class ProviderImageUploadView(APIView):
    """
    Dedicated endpoint to upload/update Provider logo and cover images independently.
    Accepts multipart multipart/form-data with keys 'logo' and/or 'cover'.
    """
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, *args, **kwargs):
        if not request.FILES:
            return Response(
                {"error": "No image files provided in request.FILES."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_profile = getattr(request.user, "profile", None)
        if not user_profile or not hasattr(user_profile, "provider_profile"):
            return Response(
                {"error": "Provider profile not found for this user."},
                status=status.HTTP_404_NOT_FOUND,
            )

        provider = user_profile.provider_profile
        response_data = {}
        updated_fields = []

        # 1. Process Logo Image
        if "logo" in request.FILES:
            logo_file = request.FILES["logo"]
            ext = os.path.splitext(logo_file.name)[1]
            logo_path = f"provider_branding/logos/{uuid.uuid4()}{ext}"

            saved_logo_path = default_storage.save(logo_path, logo_file)
            logo_relative_url = default_storage.url(saved_logo_path)
            logo_absolute_url = request.build_absolute_uri(logo_relative_url)

            provider.logo_url = logo_relative_url
            updated_fields.append("logo_url")

            response_data["logo_url"] = logo_relative_url
            response_data["logo_display_url"] = logo_absolute_url

        # 2. Process Cover Image
        if "cover" in request.FILES:
            cover_file = request.FILES["cover"]
            ext = os.path.splitext(cover_file.name)[1]
            cover_path = f"provider_branding/covers/{uuid.uuid4()}{ext}"

            saved_cover_path = default_storage.save(cover_path, cover_file)
            cover_relative_url = default_storage.url(saved_cover_path)
            cover_absolute_url = request.build_absolute_uri(cover_relative_url)

            provider.cover_image_url = cover_relative_url
            updated_fields.append("cover_image_url")

            response_data["cover_image_url"] = cover_relative_url
            response_data["cover_display_url"] = cover_absolute_url

        # 3. Save model instance if fields updated
        if updated_fields:
            updated_fields.append("updated_at")
            provider.save(update_fields=updated_fields)

        response_data["message"] = "Branding images updated successfully."
        return Response(response_data, status=status.HTTP_200_OK)
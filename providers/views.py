from django.shortcuts import render

# Create your views here.
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.authentication import TokenAuthentication # or JWT/Firebase Auth
from django.shortcuts import get_object_or_404

from users.models import ProviderProfile
from .serializers import ProviderFullDetailsSerializer


class ProviderMeDetailsView(APIView):
    """
    Fetch all details for the authenticated user's Provider profile.
    Optimized to retrieve nested KYC, documents, and payout methods without N+1 queries.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user_profile = getattr(request.user, 'profile', None)
        
        if not user_profile or not hasattr(user_profile, 'provider_profile'):
            return Response(
                {"detail": "Provider profile not found for this user."},
                status=status.HTTP_404_NOT_FOUND
            )

        # Single SQL query optimized via select_related and prefetch_related
        provider = ProviderProfile.objects.select_related(
            'kyc_data'
        ).prefetch_related(
            'kyc_data__documents',
            'payout_methods'
        ).get(pk=user_profile.provider_profile.pk)

        serializer = ProviderFullDetailsSerializer(provider)
        return Response(serializer.data, status=status.HTTP_200_OK)
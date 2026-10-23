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
from .serializers import ProviderFullDetailsSerializer, OrganizationMemberSerializer 


import logging
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


class ProviderMeDetailsView(APIView):
    """
    Fetch and update details for the authenticated user's Provider profile.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_queryset(self, user_profile):
        """Helper to fetch optimized provider profile including parent organization."""
        return ProviderProfile.objects.select_related(
            'kyc_data',
            'organization'  # 👈 Prevents extra N+1 queries for organization details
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

        serializer = ProviderFullDetailsSerializer(
            provider, 
            data=request.data, 
            partial=True,
            context={'request': request}
        )

        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)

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













from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db.models import Q

from users.models import ProviderProfile, ProviderStatus
from .models import OrganizationInvitation, OrganizationInvitationStatus
from .serializers import ProviderSearchSerializer


class SearchApprovedProvidersView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        query = request.query_params.get("q", "").strip()

        if not query or len(query) < 2:
            return Response([])

        current_provider = getattr(request.user.profile, "provider_profile", None)

        if not current_provider:
            return Response(
                {"error": "User does not have an active provider profile."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Query verified providers excluding self and already attached members
        providers = (
            ProviderProfile.objects.filter(
                status=ProviderStatus.ACTIVE,
                organization__isnull=True,
            )
            .exclude(id=current_provider.id)
            .filter(
                Q(business_name__icontains=query) | Q(official_email__icontains=query)
            )[:20]
        )

        serializer = ProviderSearchSerializer(
            providers, many=True, context={"request": request}
        )
        return Response(serializer.data)


from api.authentication import FirebaseAuthentication
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

# ... other imports ...


class SendProviderInviteView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        invitee_id = request.data.get("invitee_id")
        org_provider = getattr(request.user.profile, "provider_profile", None)

        if not org_provider:
            return Response(
                {"error": "Only valid provider accounts can send invitations."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not invitee_id:
            return Response(
                {"error": "invitee_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Prevent self-invitation
        if str(org_provider.id) == str(invitee_id):
            return Response(
                {"error": "You cannot send an invitation to yourself."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            invitee = ProviderProfile.objects.select_related(
                "user_profile__user"
            ).get(id=invitee_id, status=ProviderStatus.ACTIVE)
        except ProviderProfile.DoesNotExist:
            return Response(
                {"error": "Verified provider not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if invitee.organization is not None:
            return Response(
                {"error": "Provider is already attached to an organization."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        invitation, created = OrganizationInvitation.objects.update_or_create(
            organization=org_provider,
            invitee=invitee,
            defaults={"status": OrganizationInvitationStatus.PENDING},
        )

        # --- Dispatch Notification ---
        recipient_user = invitee.user_profile.user
        send_notification(
            recipient=recipient_user,
            title="New Organization Invitation",
            message=f"{org_provider.business_name} invited you to join their organization team.",
            notification_type=NotificationType.TEAM_INVITATION,
            metadata={
                "invitation_id": str(invitation.id),
                "organization_id": str(org_provider.id),
                "organization_name": org_provider.business_name,
            },
        )

        return Response(
            {
                "message": "Invitation sent successfully.",
                "invitation_id": str(invitation.id),
            },
            status=status.HTTP_201_CREATED,
        )
from django.db import transaction
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from api.authentication import FirebaseAuthentication
from notifications.models import Notification, NotificationType
from notifications.utils import send_notification
from users.models import ProviderProfile
from .models import OrganizationInvitation, OrganizationInvitationStatus


class AcceptProviderInviteView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, invitation_id):
        invitee_provider = getattr(request.user.profile, "provider_profile", None)

        if not invitee_provider:
            return Response(
                {"error": "User does not have an active provider profile."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Retrieve the invitation meant for this specific provider
        try:
            invitation = OrganizationInvitation.objects.select_related(
                "organization__user_profile__user", "invitee"
            ).get(id=invitation_id, invitee=invitee_provider)
        except OrganizationInvitation.DoesNotExist:
            return Response(
                {"error": "Invitation not found or access denied."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Ensure the invitation hasn't already been processed
        if invitation.status != OrganizationInvitationStatus.PENDING:
            return Response(
                {"error": f"Invitation is already {invitation.status.lower()}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Check if the invitee was attached to an organization in the meantime
        if invitee_provider.organization is not None:
            return Response(
                {"error": "You are already a member of an organization."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Execute membership assignment, invitation update, and notification state sync atomically
        with transaction.atomic():
            invitation.status = OrganizationInvitationStatus.ACCEPTED
            invitation.save(update_fields=["status"])

            invitee_provider.organization = invitation.organization
            invitee_provider.save(update_fields=["organization"])

            # Mark recipient's invitation notification as read
            Notification.objects.filter(
                recipient=request.user,
                notification_type=NotificationType.TEAM_INVITATION,
                metadata__invitation_id=str(invitation.id),
            ).update(is_read=True)

        # --- Dispatch Notification to the Organization Owner ---
        org_owner_user = invitation.organization.user_profile.user
        send_notification(
            recipient=org_owner_user,
            title="Invitation Accepted",
            message=f"{invitee_provider.business_name} accepted your invitation to join the organization.",
            notification_type=NotificationType.TEAM_INVITATION,
            metadata={
                "invitation_id": str(invitation.id),
                "member_id": str(invitee_provider.id),
                "member_name": invitee_provider.business_name,
            },
        )

        return Response(
            {"message": "Invitation accepted successfully."},
            status=status.HTTP_200_OK,
        )


class DeclineProviderInviteView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, invitation_id):
        invitee_provider = getattr(request.user.profile, "provider_profile", None)

        if not invitee_provider:
            return Response(
                {"error": "User does not have an active provider profile."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Retrieve the invitation meant for this specific provider
        try:
            invitation = OrganizationInvitation.objects.select_related(
                "organization__user_profile__user", "invitee"
            ).get(id=invitation_id, invitee=invitee_provider)
        except OrganizationInvitation.DoesNotExist:
            return Response(
                {"error": "Invitation not found or access denied."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Ensure the invitation hasn't already been processed
        if invitation.status != OrganizationInvitationStatus.PENDING:
            return Response(
                {"error": f"Invitation is already {invitation.status.lower()}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Execute invitation update and notification state sync atomically
        with transaction.atomic():
            invitation.status = OrganizationInvitationStatus.REJECTED
            invitation.save(update_fields=["status"])

            # Mark recipient's invitation notification as read
            Notification.objects.filter(
                recipient=request.user,
                notification_type=NotificationType.TEAM_INVITATION,
                metadata__invitation_id=str(invitation.id),
            ).update(is_read=True)

        # --- Dispatch Notification to the Organization Owner ---
        org_owner_user = invitation.organization.user_profile.user
        send_notification(
            recipient=org_owner_user,
            title="Invitation Declined",
            message=f"{invitee_provider.business_name} declined your invitation to join the organization.",
            notification_type=NotificationType.TEAM_INVITATION,
            metadata={
                "invitation_id": str(invitation.id),
                "invitee_id": str(invitee_provider.id),
                "invitee_name": invitee_provider.business_name,
            },
        )

        return Response(
            {"message": "Invitation declined successfully."},
            status=status.HTTP_200_OK,
        )
    

class OrganizationMembersListView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        org_provider = getattr(request.user.profile, "provider_profile", None)

        if not org_provider:
            return Response(
                {"error": "User does not have an active provider profile."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Retrieve all member provider profiles attached to this organization
        members = ProviderProfile.objects.filter(
            organization=org_provider
        ).select_related("user_profile__user")

        serializer = OrganizationMemberSerializer(members, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)



class LeaveOrganizationView(APIView):
    """Allows an attached provider to leave their current organization."""
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        member_provider = getattr(request.user.profile, "provider_profile", None)

        if not member_provider:
            return Response(
                {"error": "User does not have an active provider profile."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        org_provider = member_provider.organization
        if not org_provider:
            return Response(
                {"error": "You are not currently a member of any organization."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            # Detach the provider from the organization
            member_provider.organization = None
            member_provider.save(update_fields=["organization"])

            # Mark accepted invitation as REVOKED (do not delete)
            OrganizationInvitation.objects.filter(
                organization=org_provider,
                invitee=member_provider,
                status=OrganizationInvitationStatus.ACCEPTED,
            ).update(status=OrganizationInvitationStatus.REVOKED)

        # --- Notify Organization Owner (Informational alert, not an invitation) ---
        org_owner_user = org_provider.user_profile.user
        send_notification(
            recipient=org_owner_user,
            title="Member Left Organization",
            message=f"{member_provider.business_name} has left your organization team.",
            notification_type=NotificationType.SYSTEM,  # 👈 Changed from TEAM_INVITATION
            metadata={
                "member_id": str(member_provider.id),
                "member_name": member_provider.business_name,
            },
        )

        return Response(
            {"message": "Successfully left the organization."},
            status=status.HTTP_200_OK,
        )


class RemoveOrganizationMemberView(APIView):
    """Allows an organization owner to kick/remove a member from their team."""
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, member_id):
        org_provider = getattr(request.user.profile, "provider_profile", None)

        if not org_provider:
            return Response(
                {"error": "Only valid organization accounts can remove members."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Retrieve the member ensuring they are currently attached to this organization
        try:
            member_provider = ProviderProfile.objects.select_related(
                "user_profile__user"
            ).get(id=member_id, organization=org_provider)
        except ProviderProfile.DoesNotExist:
            return Response(
                {"error": "Provider member not found in your organization."},
                status=status.HTTP_404_NOT_FOUND,
            )

        with transaction.atomic():
            # Detach provider from organization
            member_provider.organization = None
            member_provider.save(update_fields=["organization"])

            # Mark accepted invitation as REVOKED (do not delete)
            OrganizationInvitation.objects.filter(
                organization=org_provider,
                invitee=member_provider,
                status=OrganizationInvitationStatus.ACCEPTED,
            ).update(status=OrganizationInvitationStatus.REVOKED)

        # --- Notify the Removed Member (Informational alert) ---
        removed_user = member_provider.user_profile.user
        send_notification(
            recipient=removed_user,
            title="Removed from Organization",
            message=f"You have been removed from {org_provider.business_name}.",
            notification_type=NotificationType.SYSTEM,  # 👈 Changed from TEAM_INVITATION
            metadata={
                "organization_id": str(org_provider.id),
                "organization_name": org_provider.business_name,
            },
        )

        return Response(
            {"message": f"{member_provider.business_name} removed from organization."},
            status=status.HTTP_200_OK,
        )






from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.exceptions import NotFound
from .models import ProviderProfile
from .serializers import DriverOnlineStatusSerializer

class ToggleDriverOnlineStatusView(APIView):
    """
    GET:  Fetch current driver status (e.g. on app launch)
    PATCH: Toggle driver online/offline state
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_profile(self, user):
        try:
            return user.profile.provider_profile
        except AttributeError:
            raise NotFound("Provider profile not found for the current user.")

    def get(self, request):
        provider = self._get_provider_profile(request.user)
        serializer = DriverOnlineStatusSerializer(provider)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request):
        provider = self._get_provider_profile(request.user)
        serializer = DriverOnlineStatusSerializer(
            provider, 
            data=request.data, 
            partial=True
        )
        
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)
            
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
import logging
import os
import uuid

import firebase_admin
from firebase_admin import auth, credentials

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from rest_framework import authentication, exceptions, permissions, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    DocumentType,
    KYCDocument,
    ProviderKYC,
    ProviderPayoutMethod,
    ProviderProfile,
    ProviderStatus,
    UserProfile,
)
from .serializers import (
    KYCDocumentUploadSerializer,
    ProviderProfileSerializer,
    SubmitKYCSerializer,
    UserProfileSerializer,
)

logger = logging.getLogger(__name__)

# --- Firebase Initialization ---
cred_path = os.path.join(settings.BASE_DIR, 'firebase-key.json')

if not firebase_admin._apps:
    if os.path.exists(cred_path):
        cred = credentials.Certificate(cred_path)
        firebase_admin.initialize_app(cred)
        logger.info(f"Firebase Admin SDK initialized using JSON key at: {cred_path}")
    else:
        firebase_admin.initialize_app()
        logger.info("Firebase Admin SDK initialized using default environment credentials.")


# --- Authentication Class ---
class FirebaseAuthentication(authentication.BaseAuthentication):
    """
    Validates Firebase ID Tokens and attaches current app context (request.app_client).
    Expects headers:
        Authorization: Bearer <FIREBASE_ID_TOKEN>
        X-App-Client: zuru-client | zuru-provider
    """
    def authenticate(self, request):
        auth_header = request.META.get('HTTP_AUTHORIZATION')
        app_client = request.META.get('HTTP_X_APP_CLIENT')  # 'zuru-client' or 'zuru-provider'

        if not auth_header or not auth_header.startswith('Bearer '):
            return None

        if not app_client or app_client not in ['zuru-client', 'zuru-provider']:
            logger.warning("[FirebaseAuth] Request missing or invalid 'X-App-Client' header.")
            raise exceptions.AuthenticationFailed(
                "Missing or invalid 'X-App-Client' header. Expected 'zuru-client' or 'zuru-provider'."
            )

        id_token = auth_header.split('Bearer ')[1].strip()

        try:
            decoded_token = auth.verify_id_token(id_token)
            uid = decoded_token['uid']
            email = decoded_token.get('email', '')

            user, created = User.objects.get_or_create(
                username=uid,
                defaults={'email': email}
            )

            if created:
                logger.info(f"[FirebaseAuth] New Django user created for UID: {uid}")

            # Attach app context to request
            request.app_client = app_client
            return (user, None)

        except (exceptions.PermissionDenied, exceptions.AuthenticationFailed) as e:
            raise e
        except Exception as e:
            logger.error(f"[FirebaseAuth] Token validation error: {str(e)}")
            raise exceptions.AuthenticationFailed(f'Invalid or expired Firebase token: {str(e)}')


# --- API Views ---
class UserProfileView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        """Returns full capability flags and profile status for the user."""
        logger.info(f"[UserProfileView] Fetching profile for User: {request.user.username} (App: {request.app_client})")

        profile, created = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username}
        )
        
        serializer = UserProfileSerializer(profile)
        return Response(serializer.data, status=status.HTTP_200_OK)


class CompleteOnboardingView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        """
        Handles initial user identity profile completion or enabling Provider role capabilities.
        """
        target_role = request.data.get('target_role', 'CLIENT').upper()

        profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username}
        )

        # Update personal identity details on UserProfile
        profile.first_name = request.data.get('first_name', profile.first_name)
        profile.last_name = request.data.get('last_name', profile.last_name)
        profile.phone_number = request.data.get('phone_number', profile.phone_number)
        profile.country = request.data.get('country', profile.country)

        # Update role access flags
        if target_role == 'PROVIDER':
            profile.is_provider = True
        else:
            profile.is_client = True

        profile.is_profile_complete = True
        profile.save()

        logger.info(
            f"[CompleteOnboardingView] Profile saved for UID: {request.user.username}. "
            f"Provider Flag: {profile.is_provider}"
        )

        return Response({
            "message": "Onboarding/Upgrade completed successfully!",
            "is_client": profile.is_client,
            "is_provider": profile.is_provider,
            "is_profile_complete": True
        }, status=status.HTTP_200_OK)


class ProviderProfileSetupView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        """Fetch current user's provider profile and KYC verification status."""
        try:
            # FIX: Access via request.user.profile (matching related_name='profile')
            profile = request.user.profile.provider_profile
            serializer = ProviderProfileSerializer(profile)
            return Response(serializer.data, status=status.HTTP_200_OK)
        except (UserProfile.DoesNotExist, ProviderProfile.DoesNotExist):
            return Response(
                {"detail": "No provider profile found for this account."}, 
                status=status.HTTP_404_NOT_FOUND
            )

    @transaction.atomic
    def post(self, request):
        """
        Create or update Provider Profile, KYC info, Payouts, and Document URLs atomically.
        """
        user_profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username, 'is_provider': True}
        )
        if not user_profile.is_provider:
            user_profile.is_provider = True
            user_profile.save(update_fields=['is_provider'])

        data = request.data

        # Fetch existing provider profile if it exists (for fallback values during partial updates)
        existing_provider = ProviderProfile.objects.filter(user_profile=user_profile).first()

        # 1. ProviderProfile
        provider, _ = ProviderProfile.objects.update_or_create(
            user_profile=user_profile,
            defaults={
                'business_name': data.get('business_name') or getattr(existing_provider, 'business_name', ''),
                'tagline': data.get('tagline', getattr(existing_provider, 'tagline', '')),
                'bio': data.get('bio', getattr(existing_provider, 'bio', '')),
                'category': data.get('category', getattr(existing_provider, 'category', 'TOUR_GUIDE')),
                'logo_url': data.get('logo_url', getattr(existing_provider, 'logo_url', None)),
                'cover_image_url': data.get('cover_image_url', getattr(existing_provider, 'cover_image_url', None)),
                'official_email': data.get('official_email', request.user.email or ''),
                'support_phone': data.get('support_phone', user_profile.phone_number or ''),
                'website_url': data.get('website_url', getattr(existing_provider, 'website_url', None)),
                'physical_address': data.get('physical_address', getattr(existing_provider, 'physical_address', '')),
                'city_county': data.get('city_county', getattr(existing_provider, 'city_county', '')),
                'country': data.get('country', getattr(existing_provider, 'country', 'Kenya')),
            }
        )

        # 2. KYC Record
        kyc, _ = ProviderKYC.objects.update_or_create(
            provider=provider,
            defaults={
                'business_type': data.get('business_type', 'INDIVIDUAL'),
                'id_or_passport_number': data.get('id_or_passport_number', ''),
                'kra_pin': data.get('kra_pin', ''),
                'business_registration_number': data.get('business_registration_number', ''),
            }
        )

        # 3. KYC Documents
        for doc in data.get('documents', []):
            if doc.get('document_type') and doc.get('file_url'):
                KYCDocument.objects.update_or_create(
                    kyc=kyc,
                    document_type=doc['document_type'],
                    defaults={'file_url': doc['file_url']}
                )

        # 4. Payout Method
        # FIX: Safer lookup targeting the provider directly instead of filter-matching on is_primary
        payout_data = data.get('payout_method')
        if payout_data:
            payout_instance = ProviderPayoutMethod.objects.filter(provider=provider).first()
            payout_defaults = {
                'is_primary': True,
                'payout_type': payout_data.get('payout_type', 'MPESA_PHONE'),
                'account_name': payout_data.get('account_name', ''),
                'phone_or_till_number': payout_data.get('phone_or_till_number'),
                'paybill_account_number': payout_data.get('paybill_account_number'),
                'bank_name': payout_data.get('bank_name'),
                'bank_branch': payout_data.get('bank_branch'),
                'account_number': payout_data.get('account_number'),
            }
            if payout_instance:
                for key, value in payout_defaults.items():
                    setattr(payout_instance, key, value)
                payout_instance.save()
            else:
                ProviderPayoutMethod.objects.create(provider=provider, **payout_defaults)

        # 5. Review State Transition
        if data.get('submit_for_review', False):
            provider.status = ProviderStatus.PENDING_REVIEW
            provider.save(update_fields=['status'])

        serializer = ProviderProfileSerializer(provider)
        return Response(serializer.data, status=status.HTTP_200_OK)

import os
import uuid
import logging

from django.db import transaction
from django.utils import timezone
from django.core.files.storage import default_storage

from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser

logger = logging.getLogger(__name__)


class SubmitKYCView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        user_profile = getattr(request.user, 'profile', None)
        if not user_profile:
            return Response(
                {"error": "UserProfile missing for this account."},
                status=status.HTTP_400_BAD_REQUEST
            )

        provider_profile = getattr(user_profile, 'provider_profile', None)
        if not provider_profile:
            return Response(
                {"error": "ProviderProfile missing. Please complete setup first."},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = SubmitKYCSerializer(data=request.data)
        if serializer.is_valid():
            try:
                with transaction.atomic():
                    # Passes provider_profile to create() as part of validated_data
                    serializer.save(provider_profile=provider_profile)

                    provider_profile.status = ProviderStatus.PENDING_REVIEW
                    provider_profile.save(update_fields=['status'])

                return Response(
                    {"message": "KYC details submitted successfully."},
                    status=status.HTTP_200_OK
                )
            except Exception as e:
                logger.error(
                    f"Unexpected error saving KYC for ProviderProfile ID {provider_profile.id}: {str(e)}",
                    exc_info=True
                )
                return Response(
                    {"error": "An error occurred while saving your KYC details. Please try again."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class KYCDocumentUploadView(APIView):
    """
    Handles single and bulk document uploads via Multipart.
    Accepts keys like 'id_front', 'id_back', 'kra_pin_cert', 'business_permit',
    'certificate_of_incorporation', or 'documents'.
    """
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, *args, **kwargs):
        if not request.FILES:
            return Response(
                {"error": "No file payload received in request.FILES."},
                status=status.HTTP_400_BAD_REQUEST
            )

        uploaded_docs = []

        # Iterate over all file fields sent in the request
        for part_name, file_list in request.FILES.lists():
            for file_obj in file_list:
                # 1. Save file to storage
                ext = os.path.splitext(file_obj.name)[1]
                file_path = f"kyc_docs/{uuid.uuid4()}{ext}"
                saved_path = default_storage.save(file_path, file_obj)

                # Build absolute URL (e.g., http://127.0.0.1:8000/media/kyc_docs/...)
                file_url = request.build_absolute_uri(default_storage.url(saved_path))

                # 2. Determine document_type from metadata or fallback to key map
                doc_type = request.data.get('document_type')

                if not doc_type:
                    key_map = {
                        'id_front': DocumentType.NATIONAL_ID_FRONT,
                        'id_back': DocumentType.NATIONAL_ID_BACK,
                        'kra_pin_cert': DocumentType.KRA_PIN_CERT,
                        'business_permit': DocumentType.BUSINESS_PERMIT,
                        'certificate_of_incorporation': DocumentType.CERTIFICATE_OF_INCORPORATION,
                    }
                    doc_type = key_map.get(part_name, DocumentType.NATIONAL_ID_FRONT)

                uploaded_docs.append({
                    "message": "File uploaded successfully.",
                    "document_type": doc_type,
                    "file_url": file_url,
                    "uploaded_at": timezone.now().isoformat()
                })

        # Match single-document response expected by Android ViewModel
        if len(uploaded_docs) == 1:
            return Response(uploaded_docs[0], status=status.HTTP_201_CREATED)

        return Response({
            "message": "Documents uploaded successfully.",
            "documents": uploaded_docs
        }, status=status.HTTP_201_CREATED)

# import logging
# import os
# import firebase_admin
# from firebase_admin import auth, credentials

# from django.conf import settings
# from django.contrib.auth.models import User
# from django.db import transaction

# from rest_framework import authentication, exceptions, permissions, status
# from rest_framework.response import Response
# from rest_framework.views import APIView

# from .models import (
#     KYCDocument,
#     ProviderKYC,
#     ProviderPayoutMethod,
#     ProviderProfile,
#     ProviderStatus,
#     UserProfile,
# )
# from .serializers import ProviderProfileSerializer, UserProfileSerializer

# logger = logging.getLogger(__name__)

# # --- Firebase Initialization ---
# cred_path = os.path.join(settings.BASE_DIR, 'firebase-key.json')

# if not firebase_admin._apps:
#     if os.path.exists(cred_path):
#         cred = credentials.Certificate(cred_path)
#         firebase_admin.initialize_app(cred)
#         logger.info(f"Firebase Admin SDK initialized using JSON key at: {cred_path}")
#     else:
#         firebase_admin.initialize_app()
#         logger.info("Firebase Admin SDK initialized using default environment credentials.")


# # --- Authentication Class ---
# class FirebaseAuthentication(authentication.BaseAuthentication):
#     """
#     Validates Firebase ID Tokens and attaches current app context (request.app_client).
#     Expects headers:
#         Authorization: Bearer <FIREBASE_ID_TOKEN>
#         X-App-Client: zuru-client | zuru-provider
#     """
#     def authenticate(self, request):
#         auth_header = request.META.get('HTTP_AUTHORIZATION')
#         app_client = request.META.get('HTTP_X_APP_CLIENT')  # 'zuru-client' or 'zuru-provider'

#         if not auth_header or not auth_header.startswith('Bearer '):
#             return None

#         if not app_client or app_client not in ['zuru-client', 'zuru-provider']:
#             logger.warning("[FirebaseAuth] Request missing or invalid 'X-App-Client' header.")
#             raise exceptions.AuthenticationFailed(
#                 "Missing or invalid 'X-App-Client' header. Expected 'zuru-client' or 'zuru-provider'."
#             )

#         id_token = auth_header.split('Bearer ')[1].strip()

#         try:
#             decoded_token = auth.verify_id_token(id_token)
#             uid = decoded_token['uid']
#             email = decoded_token.get('email', '')

#             user, created = User.objects.get_or_create(
#                 username=uid,
#                 defaults={'email': email}
#             )

#             if created:
#                 logger.info(f"[FirebaseAuth] New Django user created for UID: {uid}")

#             # Attach app context to request
#             request.app_client = app_client
#             return (user, None)

#         except (exceptions.PermissionDenied, exceptions.AuthenticationFailed) as e:
#             raise e
#         except Exception as e:
#             logger.error(f"[FirebaseAuth] Token validation error: {str(e)}")
#             raise exceptions.AuthenticationFailed(f'Invalid or expired Firebase token: {str(e)}')


# # --- API Views ---
# class UserProfileView(APIView):
#     authentication_classes = [FirebaseAuthentication]
#     permission_classes = [permissions.IsAuthenticated]

#     def get(self, request):
#         """Returns full capability flags and profile status for the user."""
#         logger.info(f"[UserProfileView] Fetching profile for User: {request.user.username} (App: {request.app_client})")

#         profile, created = UserProfile.objects.get_or_create(
#             user=request.user,
#             defaults={'firebase_uid': request.user.username}
#         )
        
#         serializer = UserProfileSerializer(profile)
#         return Response(serializer.data, status=status.HTTP_200_OK)


# class CompleteOnboardingView(APIView):
#     authentication_classes = [FirebaseAuthentication]
#     permission_classes = [permissions.IsAuthenticated]

#     def post(self, request):
#         """
#         Handles initial user identity profile completion or enabling Provider role capabilities.
#         """
#         target_role = request.data.get('target_role', 'CLIENT').upper()

#         profile, _ = UserProfile.objects.get_or_create(
#             user=request.user,
#             defaults={'firebase_uid': request.user.username}
#         )

#         # Update personal identity details on UserProfile
#         profile.first_name = request.data.get('first_name', profile.first_name)
#         profile.last_name = request.data.get('last_name', profile.last_name)
#         profile.phone_number = request.data.get('phone_number', profile.phone_number)
#         profile.country = request.data.get('country', profile.country)

#         # Update role access flags
#         if target_role == 'PROVIDER':
#             profile.is_provider = True
#         else:
#             profile.is_client = True

#         profile.is_profile_complete = True
#         profile.save()

#         logger.info(
#             f"[CompleteOnboardingView] Profile saved for UID: {request.user.username}. "
#             f"Provider Flag: {profile.is_provider}"
#         )

#         return Response({
#             "message": "Onboarding/Upgrade completed successfully!",
#             "is_client": profile.is_client,
#             "is_provider": profile.is_provider,
#             "is_profile_complete": True
#         }, status=status.HTTP_200_OK)

# class ProviderProfileSetupView(APIView):
#     authentication_classes = [FirebaseAuthentication]
#     permission_classes = [permissions.IsAuthenticated]

#     def get(self, request):
#         """Fetch current user's provider profile and KYC verification status."""
#         try:
#             profile = request.user.profile.provider_profile
#             serializer = ProviderProfileSerializer(profile)
#             return Response(serializer.data, status=status.HTTP_200_OK)
#         except (UserProfile.DoesNotExist, ProviderProfile.DoesNotExist):
#             return Response(
#                 {"detail": "No provider profile found for this account."}, 
#                 status=status.HTTP_404_NOT_FOUND
#             )

#     @transaction.atomic
#     def post(self, request):
#         """
#         Create or update Provider Profile, KYC info, Payouts, and Document URLs atomically.
#         """
#         user_profile, _ = UserProfile.objects.get_or_create(
#             user=request.user,
#             defaults={'firebase_uid': request.user.username, 'is_provider': True}
#         )
#         if not user_profile.is_provider:
#             user_profile.is_provider = True
#             user_profile.save(update_fields=['is_provider'])

#         data = request.data

#         # Fetch existing provider profile if it exists (for fallback values during partial updates)
#         existing_provider = ProviderProfile.objects.filter(user_profile=user_profile).first()

#         # 1. ProviderProfile
#         provider, _ = ProviderProfile.objects.update_or_create(
#             user_profile=user_profile,
#             defaults={
#                 'business_name': data.get('business_name') or getattr(existing_provider, 'business_name', ''),
#                 'tagline': data.get('tagline', getattr(existing_provider, 'tagline', '')),
#                 'bio': data.get('bio', getattr(existing_provider, 'bio', '')),
#                 'category': data.get('category', getattr(existing_provider, 'category', 'TOUR_GUIDE')),
#                 'logo_url': data.get('logo_url', getattr(existing_provider, 'logo_url', None)),
#                 'cover_image_url': data.get('cover_image_url', getattr(existing_provider, 'cover_image_url', None)),
#                 'official_email': data.get('official_email', request.user.email or ''),
#                 'support_phone': data.get('support_phone', user_profile.phone_number or ''),
#                 'website_url': data.get('website_url', getattr(existing_provider, 'website_url', None)),
#                 'physical_address': data.get('physical_address', getattr(existing_provider, 'physical_address', '')),
#                 'city_county': data.get('city_county', getattr(existing_provider, 'city_county', '')),
#                 'country': data.get('country', getattr(existing_provider, 'country', 'Kenya')),
#             }
#         )

#         # 2. KYC Record
#         kyc, _ = ProviderKYC.objects.update_or_create(
#             provider=provider,
#             defaults={
#                 'business_type': data.get('business_type', 'INDIVIDUAL'),
#                 'id_or_passport_number': data.get('id_or_passport_number', ''),
#                 'kra_pin': data.get('kra_pin', ''),
#                 'business_registration_number': data.get('business_registration_number', ''),
#             }
#         )

#         # 3. KYC Documents
#         for doc in data.get('documents', []):
#             if doc.get('document_type') and doc.get('file_url'):
#                 KYCDocument.objects.update_or_create(
#                     kyc=kyc,
#                     document_type=doc['document_type'],
#                     defaults={'file_url': doc['file_url']}
#                 )

#         # 4. Payout Method
#         payout_data = data.get('payout_method')
#         if payout_data:
#             ProviderPayoutMethod.objects.update_or_create(
#                 provider=provider,
#                 is_primary=True,
#                 defaults={
#                     'payout_type': payout_data.get('payout_type', 'MPESA_PHONE'),
#                     'account_name': payout_data.get('account_name', ''),
#                     'phone_or_till_number': payout_data.get('phone_or_till_number'),
#                     'paybill_account_number': payout_data.get('paybill_account_number'),
#                     'bank_name': payout_data.get('bank_name'),
#                     'bank_branch': payout_data.get('bank_branch'),
#                     'account_number': payout_data.get('account_number'),
#                 }
#             )

#         # 5. Review State Transition
#         if data.get('submit_for_review', False):
#             provider.status = ProviderStatus.PENDING_REVIEW
#             provider.save(update_fields=['status'])

#         serializer = ProviderProfileSerializer(provider)
#         return Response(serializer.data, status=status.HTTP_200_OK)




# import os
# import uuid
# from rest_framework import status, permissions
# from rest_framework.views import APIView
# from rest_framework.response import Response
# from rest_framework.parsers import MultiPartParser, FormParser
# from django.core.files.storage import default_storage

# from .models import ProviderProfile, DocumentType
# from .serializers import SubmitKYCSerializer, KYCDocumentUploadSerializer


# class SubmitKYCView(APIView):
#     permission_classes = [permissions.IsAuthenticated]

#     def post(self, request, *args, **kwargs):
#         provider_profile = getattr(request.user.userprofile, 'provider_profile', None)
#         if not provider_profile:
#             return Response(
#                 {"error": "User profile is not registered as a provider."},
#                 status=status.HTTP_400_BAD_REQUEST
#             )

#         serializer = SubmitKYCSerializer(data=request.data)
#         if serializer.is_valid():
#             serializer.save(provider_profile=provider_profile)
#             return Response(
#                 {"message": "KYC details submitted successfully."},
#                 status=status.HTTP_200_OK
#             )

#         return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

# import os
# import uuid
# from rest_framework import status, permissions
# from rest_framework.views import APIView
# from rest_framework.response import Response
# from rest_framework.parsers import MultiPartParser, FormParser
# from django.core.files.storage import default_storage
# from django.utils import timezone

# from .models import DocumentType


# class KYCDocumentUploadView(APIView):
#     """
#     Handles single and bulk document uploads via Multipart.
#     Accepts keys like 'id_front', 'id_back', 'kra_pin_cert', 'business_permit', or 'documents'.
#     """
#     permission_classes = [permissions.IsAuthenticated]
#     parser_classes = [MultiPartParser, FormParser]

#     def post(self, request, *args, **kwargs):
#         if not request.FILES:
#             return Response(
#                 {"error": "No file payload received in request.FILES."},
#                 status=status.HTTP_400_BAD_REQUEST
#             )

#         uploaded_docs = []

#         # Iterate over all file fields sent in the request
#         for part_name, file_list in request.FILES.lists():
#             for file_obj in file_list:
#                 # 1. Save file to storage
#                 ext = os.path.splitext(file_obj.name)[1]
#                 file_path = f"kyc_docs/{uuid.uuid4()}{ext}"
#                 saved_path = default_storage.save(file_path, file_obj)
                
#                 # Build absolute URL (e.g., http://127.0.0.1:8000/media/kyc_docs/...)
#                 file_url = request.build_absolute_uri(default_storage.url(saved_path))

#                 # 2. Determine document_type from metadata or fallback to key name
#                 doc_type = request.data.get('document_type')
                
#                 if not doc_type:
#                     key_map = {
#                         'id_front': DocumentType.NATIONAL_ID_FRONT,
#                         'id_back': DocumentType.NATIONAL_ID_BACK,
#                         'kra_pin_cert': DocumentType.KRA_PIN_CERT,
#                         'business_permit': DocumentType.BUSINESS_PERMIT,
#                     }
#                     doc_type = key_map.get(part_name, DocumentType.NATIONAL_ID_FRONT)

#                 uploaded_docs.append({
#                     "message": "File uploaded successfully.",
#                     "document_type": doc_type,
#                     "file_url": file_url,
#                     "uploaded_at": timezone.now().isoformat()
#                 })

#         # Match single-document response expected by uploadSingleDocument()
#         if len(uploaded_docs) == 1:
#             return Response(uploaded_docs[0], status=status.HTTP_201_CREATED)

#         return Response({
#             "message": "Documents uploaded successfully.",
#             "documents": uploaded_docs
#         }, status=status.HTTP_201_CREATED)
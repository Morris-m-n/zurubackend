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

from api.authentication import FirebaseAuthentication
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser

logger = logging.getLogger(__name__)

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


import json

class UserProfileView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        """Returns full capability flags and profile status for the user."""
        logger.info(f"[UserProfileView] Fetching profile for User: {request.user.email}")

        profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username}
        )
        
        serializer = UserProfileSerializer(profile, context={'request': request})
        
        # 🚀 PRINT GET RESPONSE PAYLOAD TO CONSOLE
        print("\n==================== [GET USER PROFILE PAYLOAD] ====================")
        print(json.dumps(serializer.data, indent=2, default=str))
        print("====================================================================\n")

        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request):
        """
        Handles partial profile updates (first_name, last_name, phone_number, profile_image).
        Supports Retrofit @Multipart @PATCH requests.
        """
        logger.info(f"[UserProfileView] Updating profile for User: {request.user.email}")

        profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username}
        )

        serializer = UserProfileSerializer(
            instance=profile,
            data=request.data,
            partial=True,
            context={'request': request}
        )

        if serializer.is_valid():
            serializer.save()
            
            # 🚀 PRINT PATCH RESPONSE PAYLOAD TO CONSOLE
            print("\n==================== [PATCH USER PROFILE PAYLOAD] ====================")
            print(json.dumps(serializer.data, indent=2, default=str))
            print("======================================================================\n")

            return Response(serializer.data, status=status.HTTP_200_OK)

        logger.error(f"[UserProfileView] Update failed for User {request.user.email}: {serializer.errors}")
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


from django.db import IntegrityError

class CompleteOnboardingView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        """
        Handles initial user identity profile completion or enabling Provider role capabilities.
        Enforces strict phone number uniqueness across accounts.
        """
        target_role = request.data.get('target_role', 'CLIENT').upper()
        raw_phone = request.data.get('phone_number')

        profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username}
        )

        # 🚀 1. Sanitize & Validate Phone Number Uniqueness
        if raw_phone:
            # Clean spaces, hyphens, and formatting brackets
            cleaned_phone = raw_phone.replace(" ", "").replace("-", "").replace("(", "").replace(")", "").strip()

            # Check if another user profile is using this phone number
            existing_phone_owner = UserProfile.objects.filter(phone_number=cleaned_phone).exclude(pk=profile.pk)
            if existing_phone_owner.exists():
                logger.warning(
                    f"[CompleteOnboardingView] Phone conflict: '{cleaned_phone}' already registered to another account."
                )
                return Response(
                    {"phone_number": ["An account with this phone number already exists."]},
                    status=status.HTTP_400_BAD_REQUEST
                )

            profile.phone_number = cleaned_phone

        # 2. Update remaining profile details
        profile.first_name = request.data.get('first_name', profile.first_name)
        profile.last_name = request.data.get('last_name', profile.last_name)
        profile.country = request.data.get('country', profile.country)

        # 3. Update role access flags
        if target_role == 'PROVIDER':
            profile.is_provider = True
        else:
            profile.is_client = True

        profile.is_profile_complete = True

        # 4. Save with DB IntegrityError handling as a safety fallback
        try:
            profile.save()
        except IntegrityError:
            return Response(
                {"phone_number": ["An account with this phone number already exists."]},
                status=status.HTTP_400_BAD_REQUEST
            )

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

import logging
import requests
from django.conf import settings
from django.db import transaction
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# API View with Frontend Request Monitoring
# ------------------------------------------------------------------
class ProviderProfileSetupView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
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
        data = request.data
        
        print("\n==================== [FRONTEND POST REQUEST] ====================")
        print(f"Authenticated User: {request.user.username} (Email: {request.user.email})")
        print(f"Received JSON Payload:\n{json.dumps(data, indent=2, default=str)}")
        print("=================================================================\n")

        user_profile, created = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username, 'is_provider': True}
        )
        if not user_profile.is_provider:
            user_profile.is_provider = True
            user_profile.save(update_fields=['is_provider'])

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
        print(f"[STEP 1] Saved ProviderProfile (ID: {provider.id})")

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
        print(f"[STEP 2] Saved ProviderKYC (ID: {kyc.id})")

        # 3. KYC Documents
        docs_list = data.get('documents', [])
        print(f"[STEP 3] Processing {len(docs_list)} KYC Documents...")
        for doc in docs_list:
            if doc.get('document_type') and doc.get('file_url'):
                KYCDocument.objects.update_or_create(
                    kyc=kyc,
                    document_type=doc['document_type'],
                    defaults={'file_url': doc['file_url']}
                )

        # 4. Payout Method & Paystack Recipient Generation
        payout_data = data.get('payout_details') or data.get('payout_method')
        
        print("\n-------------------- [STEP 4: PAYOUT PROCESSING] --------------------")
        print(f"Extracted Payout Block: {payout_data}")

        if payout_data:
            payout_instance = ProviderPayoutMethod.objects.filter(provider=provider).first()

            raw_payout_type = payout_data.get('payout_type', 'MPESA_PHONE')
            account_name = payout_data.get('account_name', '')
            phone_or_till = payout_data.get('phone_or_till_number')
            account_num = payout_data.get('account_number')
            bank_code = payout_data.get('bank_code')

            # Map payout details for Paystack API payload based on type
            if raw_payout_type in ['MPESA_PHONE', 'MPESA_TILL', 'MPESA_PAYBILL']:
                paystack_type = 'mobile_money'
                paystack_account_number = phone_or_till
                paystack_bank_code = bank_code or 'MPESA'
            else:
                paystack_type = 'nuban'
                paystack_account_number = account_num
                paystack_bank_code = bank_code

            print(f"Raw Payout Type: {raw_payout_type}")
            print(f"Mapped Paystack Type: {paystack_type}")
            print(f"Account Name: {account_name}")
            print(f"Paystack Account Number: {paystack_account_number}")
            print(f"Paystack Bank Code: {paystack_bank_code}")

            # Check existing recipient code & evaluate diffs
            recipient_code = getattr(payout_instance, 'paystack_recipient_code', None)
            
            details_changed = (
                not payout_instance or
                payout_instance.account_number != account_num or
                payout_instance.phone_or_till_number != phone_or_till or
                payout_instance.bank_code != paystack_bank_code
            )

            print(f"Existing Recipient Code in DB: {recipient_code}")
            print(f"Details Changed / Needs New Code: {details_changed}")

            if not recipient_code or details_changed:
                print("Triggering Paystack recipient code API call...")
                try:
                    recipient_code = create_paystack_recipient(
                        account_name=account_name,
                        account_number=paystack_account_number,
                        bank_code=paystack_bank_code,
                        payout_type=paystack_type,
                        currency="KES"
                    )
                except ValueError as err:
                    print(f"REJECTED: Paystack creation failed -> {str(err)}")
                    return Response(
                        {"detail": f"Payout setup failed: {str(err)}"},
                        status=status.HTTP_400_BAD_REQUEST
                    )

            payout_defaults = {
                'is_primary': True,
                'payout_type': raw_payout_type,
                'account_name': account_name,
                'phone_or_till_number': phone_or_till,
                'paybill_account_number': payout_data.get('paybill_account_number'),
                'bank_name': payout_data.get('bank_name'),
                'bank_branch': payout_data.get('bank_branch'),
                'bank_code': paystack_bank_code,
                'account_number': account_num,
                'paystack_recipient_code': recipient_code,
            }

            if payout_instance:
                for key, value in payout_defaults.items():
                    setattr(payout_instance, key, value)
                payout_instance.save()
                print(f"UPDATED ProviderPayoutMethod ID: {payout_instance.id} with recipient code '{recipient_code}'")
            else:
                created_payout = ProviderPayoutMethod.objects.create(provider=provider, **payout_defaults)
                print(f"CREATED ProviderPayoutMethod ID: {created_payout.id} with recipient code '{recipient_code}'")
        else:
            print("WARNING: Neither 'payout_details' nor 'payout_method' was present in the incoming payload!")
        print("---------------------------------------------------------------------\n")

        # 5. Review State Transition
        if data.get('submit_for_review', False):
            provider.status = ProviderStatus.PENDING_REVIEW
            provider.save(update_fields=['status'])
            print(f"[STEP 5] Provider status transitioned to {ProviderStatus.PENDING_REVIEW}")

        serializer = ProviderProfileSerializer(provider)
        print("SUCCESS: Responding to frontend with updated profile details.\n")
        return Response(serializer.data, status=status.HTTP_200_OK)

# class ProviderProfileSetupView(APIView):
#     authentication_classes = [FirebaseAuthentication]
#     permission_classes = [permissions.IsAuthenticated]

#     def get(self, request):
#         """Fetch current user's provider profile and KYC verification status."""
#         try:
#             # FIX: Access via request.user.profile (matching related_name='profile')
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
#         # FIX: Safer lookup targeting the provider directly instead of filter-matching on is_primary
#         payout_data = data.get('payout_method')
#         if payout_data:
#             payout_instance = ProviderPayoutMethod.objects.filter(provider=provider).first()
#             payout_defaults = {
#                 'is_primary': True,
#                 'payout_type': payout_data.get('payout_type', 'MPESA_PHONE'),
#                 'account_name': payout_data.get('account_name', ''),
#                 'phone_or_till_number': payout_data.get('phone_or_till_number'),
#                 'paybill_account_number': payout_data.get('paybill_account_number'),
#                 'bank_name': payout_data.get('bank_name'),
#                 'bank_branch': payout_data.get('bank_branch'),
#                 'account_number': payout_data.get('account_number'),
#             }
#             if payout_instance:
#                 for key, value in payout_defaults.items():
#                     setattr(payout_instance, key, value)
#                 payout_instance.save()
#             else:
#                 ProviderPayoutMethod.objects.create(provider=provider, **payout_defaults)

#         # 5. Review State Transition
#         if data.get('submit_for_review', False):
#             provider.status = ProviderStatus.PENDING_REVIEW
#             provider.save(update_fields=['status'])

#         serializer = ProviderProfileSerializer(provider)
#         return Response(serializer.data, status=status.HTTP_200_OK)

import os
import uuid
import json
import logging

from django.db import transaction
from django.utils import timezone
from django.core.files.storage import default_storage

from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from .models import (
    ProviderProfile,
    ProviderStatus,
    ProviderKYC,
    KYCDocument,
    ProviderPayoutMethod,
)
from .serializers import ProviderKYCDetailSerializer

logger = logging.getLogger(__name__)


class SubmitKYCView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_profile(self, user):
        user_profile = getattr(user, "profile", None)
        if not user_profile:
            return None, Response(
                {"error": "UserProfile missing for this account."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        provider_profile = getattr(user_profile, "provider_profile", None)
        if not provider_profile:
            return None, Response(
                {
                    "error": (
                        "ProviderProfile missing. Please complete setup first."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return provider_profile, None

    def get(self, request, *args, **kwargs):
        provider_profile, error_response = self._get_provider_profile(request.user)
        if error_response:
            return error_response

        kyc_instance = getattr(
            provider_profile,
            "kyc",
            ProviderKYC.objects.filter(provider=provider_profile).first(),
        )

        if not kyc_instance:
            return Response(
                {
                    "overall_status": provider_profile.status,
                    "documents": [],
                    "payout_details": None,
                },
                status=status.HTTP_200_OK,
            )

        serializer = ProviderKYCDetailSerializer(
            kyc_instance, context={"request": request}
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        provider_profile, error_response = self._get_provider_profile(request.user)
        if error_response:
            return error_response

        data = request.data
        print("\n==================== [SUBMIT KYC POST REQUEST] ====================")
        print(f"Authenticated User: {request.user.username} ({request.user.email})")
        print(f"Received JSON Payload:\n{json.dumps(data, indent=2, default=str)}")
        print("===================================================================\n")

        kyc_instance = getattr(
            provider_profile,
            "kyc",
            ProviderKYC.objects.filter(provider=provider_profile).first(),
        )

        # 1. Validate & Save ProviderKYC instance
        serializer = ProviderKYCDetailSerializer(
            kyc_instance,
            data=data,
            partial=True,
            context={"request": request},
        )

        if serializer.is_valid():
            has_changes = False

            if not kyc_instance:
                has_changes = True
            else:
                for field, new_val in serializer.validated_data.items():
                    current_val = getattr(kyc_instance, field, None)
                    if current_val != new_val:
                        has_changes = True
                        break

            kyc = serializer.save(provider=provider_profile)
            print(f"[STEP 1] Saved ProviderKYC (ID: {kyc.id})")

            # 2. Process KYC Document URLs from request payload
            doc_urls = {
                'NATIONAL_ID_FRONT': data.get('id_front_url'),
                'NATIONAL_ID_BACK': data.get('id_back_url'),
                'KRA_PIN_CERT': data.get('kra_pin_cert_url'),
                'BUSINESS_PERMIT': data.get('business_permit_url'),
                'CERTIFICATE_OF_INCORPORATION': data.get('certificate_of_incorporation_url'),
            }

            for doc_type, url in doc_urls.items():
                if url:
                    KYCDocument.objects.update_or_create(
                        kyc=kyc,
                        document_type=doc_type,
                        defaults={'file_url': url}
                    )
            print("[STEP 2] Processed Document URLs")

            # 3. Process Payout Details & Generate Paystack Recipient Code
            payout_data = data.get('payout_details') or data.get('payout_method')
            print(f"\n-------------------- [STEP 3: PAYOUT PROCESSING] --------------------")
            print(f"Extracted Payout Data: {payout_data}")

            if payout_data:
                payout_instance = ProviderPayoutMethod.objects.filter(provider=provider_profile).first()

                raw_payout_type = payout_data.get('payout_type', 'MPESA_PHONE')
                account_name = payout_data.get('account_name', '')
                phone_or_till = payout_data.get('phone_or_till_number')
                account_num = payout_data.get('account_number')
                bank_code = payout_data.get('bank_code')

                if raw_payout_type in ['MPESA_PHONE', 'MPESA_TILL', 'MPESA_PAYBILL']:
                    paystack_type = 'mobile_money'
                    paystack_account_number = phone_or_till
                    paystack_bank_code = bank_code or 'MPESA'
                else:
                    paystack_type = 'nuban'
                    paystack_account_number = account_num
                    paystack_bank_code = bank_code

                print(f"Mapped Paystack Type: {paystack_type} | Bank Code: {paystack_bank_code}")

                recipient_code = getattr(payout_instance, 'paystack_recipient_code', None)
                details_changed = (
                    not payout_instance or
                    payout_instance.account_number != account_num or
                    payout_instance.phone_or_till_number != phone_or_till or
                    payout_instance.bank_code != paystack_bank_code
                )

                if not recipient_code or details_changed:
                    print("Triggering Paystack transfer recipient creation...")
                    try:
                        from wallets.paystack_utils import create_paystack_recipient  # Adjust import path if needed
                        recipient_code = create_paystack_recipient(
                            account_name=account_name,
                            account_number=paystack_account_number,
                            bank_code=paystack_bank_code,
                            payout_type=paystack_type,
                            currency="KES"
                        )
                        print(f"Successfully generated recipient code: {recipient_code}")
                    except ValueError as err:
                        print(f"Paystack creation failed: {str(err)}")
                        return Response(
                            {"detail": f"Payout registration failed: {str(err)}"},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                payout_defaults = {
                    'is_primary': True,
                    'payout_type': raw_payout_type,
                    'account_name': account_name,
                    'phone_or_till_number': phone_or_till,
                    'paybill_account_number': payout_data.get('paybill_account_number'),
                    'bank_name': payout_data.get('bank_name'),
                    'bank_branch': payout_data.get('bank_branch'),
                    'bank_code': paystack_bank_code,
                    'account_number': account_num,
                    'paystack_recipient_code': recipient_code,
                }

                if payout_instance:
                    for key, value in payout_defaults.items():
                        setattr(payout_instance, key, value)
                    payout_instance.save()
                    print(f"UPDATED ProviderPayoutMethod ID: {payout_instance.id}")
                else:
                    created_payout = ProviderPayoutMethod.objects.create(provider=provider_profile, **payout_defaults)
                    print(f"CREATED ProviderPayoutMethod ID: {created_payout.id}")
            else:
                print("WARNING: No payout_details found in request body!")
            print("---------------------------------------------------------------------\n")

            # 4. Move Provider to PENDING_REVIEW if status changed
            if has_changes or provider_profile.status == ProviderStatus.UNVERIFIED:
                if provider_profile.status != ProviderStatus.PENDING_REVIEW:
                    provider_profile.status = ProviderStatus.PENDING_REVIEW
                    provider_profile.save(update_fields=["status"])

            response_data = serializer.data
            return Response(response_data, status=status.HTTP_200_OK)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class KYCDocumentUploadView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, *args, **kwargs):
        if not request.FILES:
            return Response(
                {"error": "No file payload received in request.FILES."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_profile = getattr(request.user, "profile", None)
        if not user_profile or not getattr(
            user_profile, "provider_profile", None
        ):
            return Response(
                {"error": "Provider profile not found for this user."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        provider_profile = user_profile.provider_profile
        kyc_instance, _ = ProviderKYC.objects.get_or_create(
            provider=provider_profile
        )

        uploaded_docs = []
        any_doc_changed = False

        for part_name, file_list in request.FILES.lists():
            for file_obj in file_list:
                doc_type = request.data.get("document_type")
                if not doc_type:
                    key_map = {
                        "id_front": DocumentType.NATIONAL_ID_FRONT,
                        "id_back": DocumentType.NATIONAL_ID_BACK,
                        "kra_pin_cert": DocumentType.KRA_PIN_CERT,
                        "business_permit": DocumentType.BUSINESS_PERMIT,
                        "certificate_of_incorporation": DocumentType.CERTIFICATE_OF_INCORPORATION,
                    }
                    doc_type = key_map.get(
                        part_name, DocumentType.NATIONAL_ID_FRONT
                    )

                # Check existing document record state
                existing_doc = kyc_instance.documents.filter(
                    document_type=doc_type
                ).first()

                ext = os.path.splitext(file_obj.name)[1]
                file_path = f"kyc_docs/{uuid.uuid4()}{ext}"
                saved_path = default_storage.save(file_path, file_obj)

                relative_url = default_storage.url(saved_path)
                absolute_url = request.build_absolute_uri(relative_url)

                # Track if this file upload represents a real state update
                if (
                    not existing_doc
                    or existing_doc.status != "PENDING"
                    or existing_doc.file_url != relative_url
                ):
                    any_doc_changed = True

                doc_record, created = (
                    kyc_instance.documents.update_or_create(
                        document_type=doc_type,
                        defaults={
                            "file_url": relative_url,
                            "status": "PENDING",
                            "rejection_note": "",
                        },
                    )
                )

                uploaded_docs.append(
                    {
                        "id": doc_record.id,
                        "message": (
                            "File uploaded and database record updated."
                        ),
                        "document_type": doc_type,
                        "file_url": relative_url,
                        "display_url": absolute_url,
                        "status": doc_record.status,
                        "uploaded_at": timezone.now().isoformat(),
                    }
                )

        # Transition profile status only if a document actually changed or profile needs re-review
        should_update_profile = any_doc_changed or provider_profile.status in [
            ProviderStatus.UNVERIFIED,
            ProviderStatus.REJECTED,
        ]

        if (
            should_update_profile
            and provider_profile.status != ProviderStatus.PENDING_REVIEW
        ):
            provider_profile.status = ProviderStatus.PENDING_REVIEW
            provider_profile.save(update_fields=["status"])

        if len(uploaded_docs) == 1:
            return Response(uploaded_docs[0], status=status.HTTP_201_CREATED)

        return Response(
            {
                "message": "Documents processed successfully.",
                "documents": uploaded_docs,
            },
            status=status.HTTP_201_CREATED,
        )


from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions, parsers
from .models import UserVerification, VerificationStatus
from .serializers import VerificationStatusSerializer, UserVerificationSubmitSerializer

class VerificationStatusView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
            verification = request.user.profile.verification
            serializer = VerificationStatusSerializer(verification)
            return Response(serializer.data, status=status.HTTP_200_OK)
        except UserVerification.DoesNotExist:
            return Response(
                {
                    "status": VerificationStatus.NOT_SUBMITTED,
                    "document_type": None,
                    "id_number": None,
                    "rejection_reason": None
                },
                status=status.HTTP_200_OK
            )


class SubmitVerificationView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser]

    def post(self, request):
        serializer = UserVerificationSubmitSerializer(
            data=request.data,
            context={'request': request}
        )
        if serializer.is_valid():  # 👈 Fixed: changed isValid() to is_valid()
            verification = serializer.save()
            response_serializer = VerificationStatusSerializer(verification)
            return Response(response_serializer.data, status=status.HTTP_201_CREATED)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        


import logging
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from django.shortcuts import get_object_or_404

from .models import UserProfile, EmergencyContact
from .serializers import EmergencyContactSerializer

logger = logging.getLogger(__name__)


class EmergencyContactListCreateView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        """Lists all emergency contacts registered for the authenticated user."""
        profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username}
        )
        contacts = profile.emergency_contacts.all()
        serializer = EmergencyContactSerializer(contacts, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        """Adds a new emergency contact for the user."""
        profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={'firebase_uid': request.user.username}
        )

        serializer = EmergencyContactSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            # Automatically assign primary flag if this is the user's first contact
            is_first = not profile.emergency_contacts.exists()
            serializer.save(
                user_profile=profile,
                is_primary=serializer.validated_data.get('is_primary', is_first)
            )
            logger.info(f"[EmergencyContact] Created contact for User: {request.user.email}")
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class EmergencyContactDetailView(APIView):
    authentication_classes = [FirebaseAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def _get_contact(self, request, contact_id):
        profile = get_object_or_404(UserProfile, user=request.user)
        return get_object_or_404(EmergencyContact, id=contact_id, user_profile=profile)

    def get(self, request, contact_id):
        """Retrieves a single emergency contact by ID."""
        contact = self._get_contact(request, contact_id)
        serializer = EmergencyContactSerializer(contact, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request, contact_id):
        """Updates details of an existing emergency contact."""
        contact = self._get_contact(request, contact_id)
        serializer = EmergencyContactSerializer(
            instance=contact,
            data=request.data,
            partial=True,
            context={'request': request}
        )
        if serializer.is_valid():
            serializer.save()
            logger.info(f"[EmergencyContact] Updated contact {contact_id} for User: {request.user.email}")
            return Response(serializer.data, status=status.HTTP_200_OK)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, contact_id):
        """Deletes an emergency contact."""
        contact = self._get_contact(request, contact_id)
        contact.delete()
        logger.info(f"[EmergencyContact] Deleted contact {contact_id} for User: {request.user.email}")
        return Response(
            {"message": "Emergency contact deleted successfully."},
            status=status.HTTP_204_NO_CONTENT
        )


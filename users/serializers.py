import logging
from django.db import transaction
from rest_framework import permissions, status, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

# Replace with your actual authentication and provider model imports
from .models import (
    BusinessType,
    DocumentType,
    KYCDocument,
    PayoutType,
    ProviderKYC,
    ProviderPayoutMethod,
    ProviderProfile,
    ProviderStatus,
    UserProfile,
)

logger = logging.getLogger(__name__)


# --- User Profile Serializers ---
class UserProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source='user.email', read_only=True)
    full_name = serializers.SerializerMethodField()
    has_provider_profile = serializers.SerializerMethodField()
    provider_status = serializers.SerializerMethodField()

    class Meta:
        model = UserProfile
        fields = [
            'id',
            'email',
            'firebase_uid',
            'first_name',
            'last_name',
            'full_name',
            'phone_number',
            'country',
            'profile_picture_url',
            'bio',
            'is_client',
            'is_provider',
            'is_provider_approved',
            'is_profile_complete',
            'has_provider_profile',
            'provider_status',
            'created_at',
        ]
        read_only_fields = [
            'id',
            'email',
            'firebase_uid',
            'is_client',
            'is_provider',
            'is_provider_approved',
            'is_profile_complete',
            'created_at',
        ]

    def get_full_name(self, obj) -> str:
        return f"{obj.first_name or ''} {obj.last_name or ''}".strip()

    def get_has_provider_profile(self, obj) -> bool:
        return hasattr(obj, 'provider_profile') and obj.provider_profile is not None

    def get_provider_status(self, obj) -> str | None:
        if hasattr(obj, 'provider_profile') and obj.provider_profile:
            return obj.provider_profile.status
        return None

    def validate_phone_number(self, value):
        if not value:
            return value

        qs = UserProfile.objects.filter(phone_number=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)

        if qs.exists():
            logger.warning(f"Validation failure: Phone number '{value}' already exists.")
            raise serializers.ValidationError("A user with this phone number already exists.")
        return value


# --- Read/Response Serializers ---
class KYCDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = KYCDocument
        fields = [
            'id',
            'document_type',
            'file_url',
            'is_verified',
            'rejection_note',
            'uploaded_at',
        ]
        read_only_fields = ['id', 'is_verified', 'rejection_note', 'uploaded_at']


class ProviderKYCSerializer(serializers.ModelSerializer):
    documents = KYCDocumentSerializer(many=True, read_only=True)

    class Meta:
        model = ProviderKYC
        fields = [
            'id',
            'business_type',
            'id_or_passport_number',
            'kra_pin',
            'business_registration_number',
            'documents',
        ]
        read_only_fields = ['id']


class ProviderPayoutMethodSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProviderPayoutMethod
        fields = [
            'id',
            'payout_type',
            'account_name',
            'phone_or_till_number',
            'paybill_account_number',
            'bank_name',
            'bank_branch',
            'account_number',
            'is_primary',
        ]
        read_only_fields = ['id']


class ProviderProfileSerializer(serializers.ModelSerializer):
    kyc_data = ProviderKYCSerializer(source='providerkyc', read_only=True)
    payout_methods = ProviderPayoutMethodSerializer(
        many=True, 
        read_only=True
    )

    class Meta:
        model = ProviderProfile
        fields = [
            'id',
            'business_name',
            'tagline',
            'bio',
            'category',
            'logo_url',
            'cover_image_url',
            'official_email',
            'support_phone',
            'website_url',
            'physical_address',
            'city_county',
            'country',
            'status',
            'admin_rejection_reason',
            'kyc_data',
            'payout_methods',
            'created_at',
        ]
        read_only_fields = ['id', 'status', 'admin_rejection_reason', 'created_at']


# --- Submission Serializers ---
class PayoutDetailsSerializer(serializers.Serializer):
    payout_type = serializers.ChoiceField(choices=PayoutType.choices)
    account_name = serializers.CharField(max_length=150)
    phone_or_till_number = serializers.CharField(max_length=30, required=False, allow_blank=True, allow_null=True)
    paybill_account_number = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)
    bank_name = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    bank_branch = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    account_number = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)

    def validate(self, data):
        payout_type = data.get('payout_type')
        if payout_type in [PayoutType.MPESA_PHONE, PayoutType.MPESA_TILL, PayoutType.MPESA_PAYBILL]:
            if not data.get('phone_or_till_number'):
                raise serializers.ValidationError(
                    {"phone_or_till_number": f"Phone or till number is required for {payout_type}."}
                )
        elif payout_type == PayoutType.BANK_ACCOUNT:
            if not data.get('bank_name') or not data.get('account_number'):
                raise serializers.ValidationError(
                    {"bank_name": "Bank name and account number are required for bank payouts."}
                )
        return data


class SubmitKYCSerializer(serializers.Serializer):
    business_type = serializers.ChoiceField(choices=BusinessType.choices)
    id_or_passport_number = serializers.CharField(max_length=50)
    kra_pin = serializers.CharField(max_length=30)
    business_registration_number = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)
    
    id_front_url = serializers.URLField(max_length=500)
    id_back_url = serializers.URLField(max_length=500)
    kra_pin_cert_url = serializers.URLField(max_length=500)
    business_permit_url = serializers.URLField(max_length=500, required=False, allow_blank=True, allow_null=True)
    certificate_of_incorporation_url = serializers.URLField(max_length=500, required=False, allow_blank=True, allow_null=True)
    
    payout_details = PayoutDetailsSerializer()

    def validate(self, data):
        if data.get('business_type') == BusinessType.REGISTERED_COMPANY:
            if not data.get('business_registration_number'):
                raise serializers.ValidationError(
                    {"business_registration_number": "Required for registered companies."}
                )
            if not data.get('business_permit_url'):
                raise serializers.ValidationError(
                    {"business_permit_url": "Business permit URL is required for registered companies."}
                )
        return data

    @transaction.atomic
    def create(self, validated_data):
        """
        Overriding standard `create` method allows `serializer.save(provider_profile=...)` 
        to naturally pass provider_profile into validated_data.
        """
        provider_profile = validated_data.pop('provider_profile')
        payout_data = validated_data.pop('payout_details')

        # Extract document URLs
        id_front_url = validated_data.pop('id_front_url')
        id_back_url = validated_data.pop('id_back_url')
        kra_pin_cert_url = validated_data.pop('kra_pin_cert_url')
        business_permit_url = validated_data.pop('business_permit_url', None)
        cert_incorp_url = validated_data.pop('certificate_of_incorporation_url', None)

        # 1. Save or Update ProviderKYC
        # validated_data now cleanly contains business_type, id_or_passport_number, kra_pin, etc.
        kyc, created = ProviderKYC.objects.update_or_create(
            provider=provider_profile,
            defaults=validated_data
        )
        logger.info(f"ProviderKYC record {'created' if created else 'updated'} for ProviderProfile ID: {provider_profile.id}")

        # 2. Save Document Records
        doc_mappings = [
            (DocumentType.NATIONAL_ID_FRONT, id_front_url),
            (DocumentType.NATIONAL_ID_BACK, id_back_url),
            (DocumentType.KRA_PIN_CERT, kra_pin_cert_url),
            (DocumentType.BUSINESS_PERMIT, business_permit_url),
            (DocumentType.CERTIFICATE_OF_INCORPORATION, cert_incorp_url),
        ]

        for doc_type, file_url in doc_mappings:
            if file_url:
                KYCDocument.objects.update_or_create(
                    kyc=kyc,
                    document_type=doc_type,
                    defaults={
                        'file_url': file_url,
                        'is_verified': False,
                        'rejection_note': None
                    }
                )
        logger.info(f"KYC documents updated successfully for ProviderProfile ID: {provider_profile.id}")

        # 3. Save or Update Primary Payout Method
        ProviderPayoutMethod.objects.update_or_create(
            provider=provider_profile,
            is_primary=True,
            defaults={
                'payout_type': payout_data['payout_type'],
                'account_name': payout_data['account_name'],
                'phone_or_till_number': payout_data.get('phone_or_till_number'),
                'paybill_account_number': payout_data.get('paybill_account_number'),
                'bank_name': payout_data.get('bank_name'),
                'bank_branch': payout_data.get('bank_branch'),
                'account_number': payout_data.get('account_number'),
            }
        )
        logger.info(f"Primary payout method updated/created for ProviderProfile ID: {provider_profile.id}")

        return kyc

class KYCDocumentUploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = KYCDocument
        fields = ['document_type', 'file_url', 'uploaded_at']

# from rest_framework import serializers

# from .models import (
#     KYCDocument,
#     ProviderKYC,
#     ProviderPayoutMethod,
#     ProviderProfile,
#     UserProfile,
# )


# # --- User Profile Serializer ---
# class UserProfileSerializer(serializers.ModelSerializer):
#     email = serializers.EmailField(source='user.email', read_only=True)
#     full_name = serializers.SerializerMethodField()
#     has_provider_profile = serializers.SerializerMethodField()
#     provider_status = serializers.SerializerMethodField()

#     class Meta:
#         model = UserProfile
#         fields = [
#             'id',
#             'email',
#             'firebase_uid',
#             'first_name',
#             'last_name',
#             'full_name',
#             'phone_number',
#             'country',
#             'profile_picture_url',
#             'bio',
#             'is_client',
#             'is_provider',
#             'is_provider_approved',
#             'is_profile_complete',
#             'has_provider_profile',
#             'provider_status',
#             'created_at',
#         ]
#         read_only_fields = [
#             'id',
#             'email',
#             'firebase_uid',
#             'is_client',
#             'is_provider',
#             'is_provider_approved',
#             'is_profile_complete',
#             'created_at',
#         ]

#     def get_full_name(self, obj) -> str:
#         return f"{obj.first_name} {obj.last_name}".strip()

#     def get_has_provider_profile(self, obj) -> bool:
#         """Returns True if a ProviderProfile instance linked to this UserProfile exists."""
#         return hasattr(obj, 'provider_profile') and obj.provider_profile is not None

#     def get_provider_status(self, obj) -> str | None:
#         """
#         Returns the current verification lifecycle status string 
#         (e.g., 'UNVERIFIED', 'PENDING_REVIEW', 'ACTIVE', 'REJECTED') 
#         if a provider profile exists, else None.
#         """
#         if hasattr(obj, 'provider_profile') and obj.provider_profile:
#             return obj.provider_profile.status
#         return None

#     def validate_phone_number(self, value):
#         if not value:
#             return value

#         qs = UserProfile.objects.filter(phone_number=value)
#         if self.instance:
#             qs = qs.exclude(pk=self.instance.pk)

#         if qs.exists():
#             raise serializers.ValidationError("A user with this phone number already exists.")
#         return value


# # --- Provider & KYC Serializers ---
# class KYCDocumentSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = KYCDocument
#         fields = [
#             'id',
#             'document_type',
#             'file_url',
#             'is_verified',
#             'rejection_note',
#             'uploaded_at',
#         ]
#         read_only_fields = ['id', 'is_verified', 'rejection_note', 'uploaded_at']


# class ProviderKYCSerializer(serializers.ModelSerializer):
#     documents = KYCDocumentSerializer(many=True, read_only=True)

#     class Meta:
#         model = ProviderKYC
#         fields = [
#             'id',
#             'business_type',
#             'id_or_passport_number',
#             'kra_pin',
#             'business_registration_number',
#             'documents',
#         ]
#         read_only_fields = ['id']


# class ProviderPayoutMethodSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = ProviderPayoutMethod
#         fields = [
#             'id',
#             'payout_type',
#             'account_name',
#             'phone_or_till_number',
#             'paybill_account_number',
#             'bank_name',
#             'bank_branch',
#             'account_number',
#             'is_primary',
#         ]
#         read_only_fields = ['id']


# class ProviderProfileSerializer(serializers.ModelSerializer):
#     kyc_data = ProviderKYCSerializer(source='providerkyc', read_only=True)
#     payout_methods = ProviderPayoutMethodSerializer(
#         many=True, 
#         read_only=True
#     )

#     class Meta:
#         model = ProviderProfile
#         fields = [
#             'id',
#             'business_name',
#             'tagline',
#             'bio',
#             'category',
#             'logo_url',
#             'cover_image_url',
#             'official_email',
#             'support_phone',
#             'website_url',
#             'physical_address',
#             'city_county',
#             'country',
#             'status',
#             'admin_rejection_reason',
#             'kyc_data',
#             'payout_methods',
#             'created_at',
#         ]
#         read_only_fields = ['id', 'status', 'admin_rejection_reason', 'created_at']











# from rest_framework import serializers
# from django.db import transaction
# from .models import (
#     ProviderProfile,
#     ProviderKYC,
#     KYCDocument,
#     ProviderPayoutMethod,
#     BusinessType,
#     DocumentType,
#     PayoutType,
# )


# class PayoutDetailsSerializer(serializers.Serializer):
#     payout_type = serializers.ChoiceField(choices=PayoutType.choices)
#     account_name = serializers.CharField(max_length=150)
#     phone_or_till_number = serializers.CharField(max_length=30, required=False, allow_blank=True, allow_null=True)
#     paybill_account_number = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)
#     bank_name = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
#     bank_branch = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
#     account_number = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)

#     def validate(self, data):
#         payout_type = data.get('payout_type')
#         if payout_type in [PayoutType.MPESA_PHONE, PayoutType.MPESA_TILL, PayoutType.MPESA_PAYBILL]:
#             if not data.get('phone_or_till_number'):
#                 raise serializers.ValidationError(
#                     {"phone_or_till_number": f"Phone or till number is required for {payout_type}."}
#                 )
#         elif payout_type == PayoutType.BANK_ACCOUNT:
#             if not data.get('bank_name') or not data.get('account_number'):
#                 raise serializers.ValidationError(
#                     {"bank_name": "Bank name and account number are required for bank payouts."}
#                 )
#         return data


# class SubmitKYCSerializer(serializers.Serializer):
#     business_type = serializers.ChoiceField(choices=BusinessType.choices)
#     id_or_passport_number = serializers.CharField(max_length=50)
#     kra_pin = serializers.CharField(max_length=30)
#     business_registration_number = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)
    
#     id_front_url = serializers.URLField(max_length=500)
#     id_back_url = serializers.URLField(max_length=500)
#     kra_pin_cert_url = serializers.URLField(max_length=500)
#     business_permit_url = serializers.URLField(max_length=500, required=False, allow_blank=True, allow_null=True)
    
#     payout_details = PayoutDetailsSerializer()

#     def validate(self, data):
#         if data.get('business_type') == BusinessType.REGISTERED_COMPANY:
#             if not data.get('business_registration_number'):
#                 raise serializers.ValidationError(
#                     {"business_registration_number": "Required for registered companies."}
#                 )
#             if not data.get('business_permit_url'):
#                 raise serializers.ValidationError(
#                     {"business_permit_url": "Business permit URL is required for registered companies."}
#                 )
#         return data

#     @transaction.atomic
#     def save(self, provider_profile: ProviderProfile):
#         data = self.validated_data
#         payout_data = data.pop('payout_details')

#         # 1. Save or Update ProviderKYC
#         kyc, _ = ProviderKYC.objects.update_or_create(
#             provider=provider_profile,
#             defaults={
#                 'business_type': data['business_type'],
#                 'id_or_passport_number': data['id_or_passport_number'],
#                 'kra_pin': data['kra_pin'],
#                 'business_registration_number': data.get('business_registration_number'),
#             }
#         )

#         # 2. Save Document Records
#         doc_mappings = [
#             (DocumentType.NATIONAL_ID_FRONT, data.get('id_front_url')),
#             (DocumentType.NATIONAL_ID_BACK, data.get('id_back_url')),
#             (DocumentType.KRA_PIN_CERT, data.get('kra_pin_cert_url')),
#             (DocumentType.BUSINESS_PERMIT, data.get('business_permit_url')),
#         ]

#         for doc_type, file_url in doc_mappings:
#             if file_url:
#                 KYCDocument.objects.update_or_create(
#                     kyc=kyc,
#                     document_type=doc_type,
#                     defaults={
#                         'file_url': file_url,
#                         'is_verified': False,
#                         'rejection_note': None
#                     }
#                 )

#         # 3. Save Payout Method
#         ProviderPayoutMethod.objects.filter(provider=provider_profile, is_primary=True).update(is_primary=False)
#         ProviderPayoutMethod.objects.create(
#             provider=provider_profile,
#             payout_type=payout_data['payout_type'],
#             account_name=payout_data['account_name'],
#             phone_or_till_number=payout_data.get('phone_or_till_number'),
#             paybill_account_number=payout_data.get('paybill_account_number'),
#             bank_name=payout_data.get('bank_name'),
#             bank_branch=payout_data.get('bank_branch'),
#             account_number=payout_data.get('account_number'),
#             is_primary=True
#         )

#         return kyc


# class KYCDocumentUploadSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = KYCDocument
#         fields = ['document_type', 'file_url', 'uploaded_at']
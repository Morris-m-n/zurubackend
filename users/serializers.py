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


import logging
from rest_framework import serializers
from .models import UserProfile

logger = logging.getLogger(__name__)

import logging
from rest_framework import serializers
from .models import UserProfile

logger = logging.getLogger(__name__)


class UserProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source='user.email', read_only=True)
    full_name = serializers.SerializerMethodField()
    has_provider_profile = serializers.SerializerMethodField()
    provider_status = serializers.SerializerMethodField()

    # 🚀 Dynamic URL resolution matching OrganizationSummarySerializer pattern
    profile_image_url = serializers.SerializerMethodField()

    # Write-only image field mapped to Retrofit multipart key 'profile_image'
    profile_image = serializers.ImageField(
        source='profile_picture', write_only=True, required=False, allow_null=True
    )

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
            'profile_image',
            'profile_image_url',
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

    def _build_absolute_url(self, raw_url: str | None) -> str | None:
        """Helper to build absolute URLs for relative media paths."""
        if not raw_url:
            return None
        if raw_url.startswith(('http://', 'https://')):
            return raw_url
        request = self.context.get('request')
        return request.build_absolute_uri(raw_url) if request else raw_url

    def get_profile_image_url(self, obj) -> str | None:
        """
        Resolves the user's avatar URL using _build_absolute_url.
        Prefers uploaded profile_picture over external profile_picture_url.
        """
        if obj.profile_picture:
            try:
                return self._build_absolute_url(obj.profile_picture.url)
            except Exception:
                pass
        return self._build_absolute_url(obj.profile_picture_url)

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

        cleaned_value = value.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")

        qs = UserProfile.objects.filter(phone_number=cleaned_value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)

        if qs.exists():
            logger.warning(f"Validation failure: Phone number '{cleaned_value}' already exists.")
            raise serializers.ValidationError("A user with this phone number already exists.")

        return cleaned_value

class KYCDocumentSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = KYCDocument
        fields = [
            'id', 
            'document_type', 
            'file_url', 
            'status', 
            'rejection_note', 
            'uploaded_at',
            'updated_at',
        ]

    def get_file_url(self, obj):
        if not obj.file_url:
            return None
        
        # If it's already an absolute URL (e.g. stored on S3 or Firebase directly)
        if obj.file_url.startswith('http://') or obj.file_url.startswith('https://'):
            return obj.file_url

        # Build absolute URL using request context passed from the view
        request = self.context.get('request')
        if request is not None:
            return request.build_absolute_uri(obj.file_url)
        
        return obj.file_url
                
# # --- Read/Response Serializers ---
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


from rest_framework import serializers
from .models import ProviderProfile, ProviderStatus, ServiceCategory

class ProviderProfileSerializer(serializers.ModelSerializer):
    kyc_data = ProviderKYCSerializer(source='providerkyc', read_only=True)
    
    # Expose all payout methods as a list
    payout_methods = ProviderPayoutMethodSerializer(many=True, read_only=True)

    # FIX: Use standard DRF SerializerMethodField
    payout_details = serializers.SerializerMethodField(read_only=True)

    # Human-readable choice representations
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    category_display = serializers.CharField(source='get_category_display', read_only=True)

    class Meta:
        model = ProviderProfile
        fields = [
            'id',
            'business_name',
            'tagline',
            'bio',
            'category',
            'category_display',
            'logo_url',
            'cover_image_url',
            'official_email',
            'support_phone',
            'website_url',
            'physical_address',
            'city_county',
            'country',
            'status',
            'status_display',
            'admin_rejection_reason',
            'verified_at',
            'is_online',
            'is_busy',
            'kyc_data',
            'payout_methods',
            'payout_details',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id', 
            'status', 
            'status_display',
            'category_display',
            'admin_rejection_reason', 
            'verified_at', 
            'is_busy', 
            'created_at', 
            'updated_at'
        ]

    def get_payout_details(self, obj):
        """Returns the primary payout method object formatted for payout_details key."""
        primary_payout = obj.payout_methods.filter(is_primary=True).first()
        if not primary_payout:
            primary_payout = obj.payout_methods.first()
            
        if primary_payout:
            return ProviderPayoutMethodSerializer(primary_payout).data
        return None

    def validate_is_online(self, value):
        if value is True and self.instance:
            if self.instance.status != ProviderStatus.ACTIVE:
                raise serializers.ValidationError(
                    f"Cannot go online. Account status is currently '{self.instance.get_status_display()}'."
                )
        return value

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
    
    business_registration_number = serializers.CharField(
        max_length=50, required=False, allow_blank=True, allow_null=True
    )
    institution_registration_number = serializers.CharField(
        max_length=50, required=False, allow_blank=True, allow_null=True
    )
    institution_type = serializers.CharField(
        max_length=50, required=False, allow_blank=True, allow_null=True
    )
    
    # Changed from URLField to CharField to accept relative media paths (e.g. /media/...)
    id_front_url = serializers.CharField(max_length=500)
    id_back_url = serializers.CharField(max_length=500)
    kra_pin_cert_url = serializers.CharField(max_length=500)
    business_permit_url = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True
    )
    certificate_of_incorporation_url = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True
    )
    
    payout_details = PayoutDetailsSerializer()

    def validate_url_field(self, value, field_name):
        """Helper to accept both relative path URIs and absolute HTTP(S) URLs."""
        if not value:
            return value
        val_str = value.strip()
        if val_str.startswith('/') or val_str.startswith('http://') or val_str.startswith('https://'):
            return val_str
        raise serializers.ValidationError(f"Enter a valid URL or path for {field_name}.")

    def validate(self, data):
        business_type = data.get('business_type')

        # ----------------------------------------------------
        # 0. Validate document URLs / paths
        # ----------------------------------------------------
        url_fields = [
            'id_front_url', 'id_back_url', 'kra_pin_cert_url',
            'business_permit_url', 'certificate_of_incorporation_url'
        ]
        for field in url_fields:
            if data.get(field):
                data[field] = self.validate_url_field(data[field], field)

        # Helper to check if a field contains a non-empty string
        def has_value(field_name):
            val = data.get(field_name)
            if val is None:
                return False
            if isinstance(val, str) and not val.strip():
                return False
            return True

        # Clean up empty strings to None for optional fields based on business_type
        if business_type != BusinessType.REGISTERED_COMPANY:
            data['business_registration_number'] = None

        if business_type != BusinessType.INSTITUTION:
            data['institution_registration_number'] = None
            data['institution_type'] = None

        # ----------------------------------------------------
        # 1. Validation for REGISTERED COMPANY
        # ----------------------------------------------------
        if business_type == BusinessType.REGISTERED_COMPANY:
            if not has_value('business_registration_number'):
                raise serializers.ValidationError(
                    {"business_registration_number": "Required for registered companies."}
                )
            if not has_value('business_permit_url'):
                raise serializers.ValidationError(
                    {"business_permit_url": "Business permit URL is required for registered companies."}
                )
            if not has_value('certificate_of_incorporation_url'):
                raise serializers.ValidationError(
                    {"certificate_of_incorporation_url": "Certificate of incorporation URL is required for registered companies."}
                )

        # ----------------------------------------------------
        # 2. Validation strictly for INSTITUTION
        # ----------------------------------------------------
        elif business_type == BusinessType.INSTITUTION:
            if not has_value('institution_registration_number'):
                raise serializers.ValidationError(
                    {"institution_registration_number": "Required for institutions."}
                )
            if not has_value('institution_type'):
                raise serializers.ValidationError(
                    {"institution_type": "Institution type is required."}
                )
            if not has_value('business_permit_url') and not has_value('certificate_of_incorporation_url'):
                raise serializers.ValidationError(
                    {"documents": "At least one registration document (Business Permit or Certificate of Incorporation) is required for institutions."}
                )

        # ----------------------------------------------------
        # 3. INDIVIDUAL (No extra validation needed)
        # ----------------------------------------------------

        return data

    @transaction.atomic
    def create(self, validated_data):
        provider_profile = validated_data.pop('provider_profile')
        payout_data = validated_data.pop('payout_details')

        # Extract document URLs
        id_front_url = validated_data.pop('id_front_url')
        id_back_url = validated_data.pop('id_back_url')
        kra_pin_cert_url = validated_data.pop('kra_pin_cert_url')
        business_permit_url = validated_data.pop('business_permit_url', None)
        cert_incorp_url = validated_data.pop('certificate_of_incorporation_url', None)

        # Save or Update ProviderKYC
        kyc, created = ProviderKYC.objects.update_or_create(
            provider=provider_profile,
            defaults=validated_data
        )
        logger.info(f"ProviderKYC record {'created' if created else 'updated'} for ProviderProfile ID: {provider_profile.id}")

        # Save Document Records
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

        # Save or Update Primary Payout Method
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

        return kyc
        
class KYCDocumentUploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = KYCDocument
        fields = ['document_type', 'file_url', 'uploaded_at']

class ProviderKYCDetailSerializer(serializers.ModelSerializer):
    documents = KYCDocumentSerializer(many=True, read_only=True)
    payout_details = serializers.SerializerMethodField()
    overall_status = serializers.CharField(source='provider.status', read_only=True)

    class Meta:
        model = ProviderKYC
        fields = [
            'id',
            'business_type',
            'id_or_passport_number',
            'kra_pin',
            'business_registration_number',
            'institution_registration_number',
            'institution_type',
            'overall_status',
            'documents',
            'payout_details',
            'submitted_at',
        ]

    def get_payout_details(self, obj):
        primary_payout = ProviderPayoutMethod.objects.filter(
            provider=obj.provider, 
            is_primary=True
        ).first()
        if primary_payout:
            return ProviderPayoutMethodSerializer(
                primary_payout, 
                context=self.context
            ).data
        return None







from rest_framework import serializers
from .models import UserVerification, VerificationStatus, VerificationDocumentType

class VerificationStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserVerification
        fields = [
            'status', 
            'document_type', 
            'id_number', 
            'id_front', 
            'id_back', 
            'selfie', 
            'rejection_reason'
        ]

class UserVerificationSubmitSerializer(serializers.ModelSerializer):
    document_type = serializers.ChoiceField(choices=VerificationDocumentType.choices)
    id_number = serializers.CharField(max_length=100)
    id_front = serializers.ImageField(required=True)
    id_back = serializers.ImageField(required=False, allow_null=True)
    selfie = serializers.ImageField(required=True)

    class Meta:
        model = UserVerification
        fields = ['document_type', 'id_number', 'id_front', 'id_back', 'selfie']

    def validate(self, attrs):
        doc_type = attrs.get('document_type')
        id_back = attrs.get('id_back')

        # National ID requires both front and back
        if doc_type == VerificationDocumentType.NATIONAL_ID and not id_back:
            raise serializers.ValidationError({"id_back": "Back of National ID is required."})

        return attrs

    def create(self, validated_data):
        user_profile = self.context['request'].user.profile
        
        # Update or create submission record
        verification, _ = UserVerification.objects.update_or_create(
            user_profile=user_profile,
            defaults={
                'document_type': validated_data['document_type'],
                'id_number': validated_data['id_number'],
                'id_front': validated_data['id_front'],
                'id_back': validated_data.get('id_back'),
                'selfie': validated_data['selfie'],
                'status': VerificationStatus.PENDING,
                'rejection_reason': None
            }
        )
        return verification



import logging
from rest_framework import serializers
from .models import EmergencyContact, RelationshipType

logger = logging.getLogger(__name__)


class EmergencyContactSerializer(serializers.ModelSerializer):
    relationship_display = serializers.CharField(
        source='get_relationship_display', read_only=True
    )

    class Meta:
        model = EmergencyContact
        fields = [
            'id',
            'full_name',
            'relationship',
            'relationship_display',
            'phone_number',
            'email',
            'is_primary',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_phone_number(self, value):
        if not value:
            raise serializers.ValidationError("Phone number is required.")

        # Sanitize spaces, hyphens, and brackets
        cleaned_phone = value.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
        return cleaned_phone
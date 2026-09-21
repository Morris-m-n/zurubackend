from rest_framework import serializers
from users.models import (
    ProviderProfile,
    ProviderKYC,
    KYCDocument,
    ProviderPayoutMethod,
)


class KYCDocumentSerializer(serializers.ModelSerializer):
    document_type_display = serializers.CharField(
        source="get_document_type_display", read_only=True
    )

    class Meta:
        model = KYCDocument
        fields = [
            "id",
            "document_type",
            "document_type_display",
            "file_url",
            "status",
            "rejection_note",
            "uploaded_at",
        ]


class ProviderKYCSerializer(serializers.ModelSerializer):
    documents = KYCDocumentSerializer(many=True, read_only=True)
    business_type_display = serializers.CharField(
        source="get_business_type_display", read_only=True
    )

    class Meta:
        model = ProviderKYC
        fields = [
            "business_type",
            "business_type_display",
            "id_or_passport_number",
            "kra_pin",
            "business_registration_number",
            "institution_registration_number",
            "institution_type",
            "submitted_at",
            "documents",
        ]


class ProviderPayoutMethodSerializer(serializers.ModelSerializer):
    payout_type_display = serializers.CharField(
        source="get_payout_type_display", read_only=True
    )

    class Meta:
        model = ProviderPayoutMethod
        fields = [
            "id",
            "payout_type",
            "payout_type_display",
            "account_name",
            "phone_or_till_number",
            "paybill_account_number",
            "bank_name",
            "bank_branch",
            "account_number",
            "is_primary",
        ]


class OrganizationSummarySerializer(serializers.ModelSerializer):
    """
    Exposes enriched public organization metadata to member providers.
    """
    category_display = serializers.CharField(
        source="get_category_display", read_only=True
    )
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )
    logo_url = serializers.SerializerMethodField()
    cover_image_url = serializers.SerializerMethodField()
    rating = serializers.SerializerMethodField()
    review_count = serializers.SerializerMethodField()

    class Meta:
        model = ProviderProfile
        fields = [
            "id",
            "business_name",
            "tagline",
            "bio",
            "category_display",
            "logo_url",
            "cover_image_url",
            "official_email",
            "support_phone",
            "website_url",
            "city_county",
            "country",
            "status",
            "status_display",
            "rating",
            "review_count",
        ]

    def _build_absolute_url(self, raw_url: str | None) -> str | None:
        if not raw_url:
            return None
        if raw_url.startswith(("http://", "https://")):
            return raw_url
        request = self.context.get("request")
        return request.build_absolute_uri(raw_url) if request else raw_url

    def get_logo_url(self, obj) -> str | None:
        return self._build_absolute_url(obj.logo_url)

    def get_cover_image_url(self, obj) -> str | None:
        return self._build_absolute_url(obj.cover_image_url)

    def get_rating(self, obj) -> float:
        # Replace with your actual review aggregation logic
        return getattr(obj, "average_rating", 4.8)

    def get_review_count(self, obj) -> int:
        # Replace with your actual review count logic
        return getattr(obj, "total_reviews", 0)

        
class ProviderFullDetailsSerializer(serializers.ModelSerializer):
    kyc_data = ProviderKYCSerializer(read_only=True)
    payout_methods = ProviderPayoutMethodSerializer(many=True, read_only=True)
    
    # 👈 Expose restricted organization details
    organization = OrganizationSummarySerializer(read_only=True)

    category_display = serializers.CharField(
        source="get_category_display", read_only=True
    )
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )

    logo_url = serializers.SerializerMethodField()
    cover_image_url = serializers.SerializerMethodField()

    rating = serializers.SerializerMethodField()
    review_count = serializers.SerializerMethodField()
    active_services_count = serializers.SerializerMethodField()

    class Meta:
        model = ProviderProfile
        fields = [
            "id",
            "business_name",
            "tagline",
            "bio",
            "category",
            "category_display",
            "logo_url",
            "cover_image_url",
            "official_email",
            "support_phone",
            "website_url",
            "physical_address",
            "city_county",
            "country",
            "status",
            "status_display",
            "admin_rejection_reason",
            "verified_at",
            "rating",
            "review_count",
            "active_services_count",
            "kyc_data",
            "payout_methods",
            "organization",  # 👈 Included in output
        ]
        read_only_fields = [
            "id",
            "business_name",
            "category",
            "logo_url",
            "cover_image_url",
            "status",
            "admin_rejection_reason",
            "verified_at",
            "organization",
        ]
        extra_kwargs = {
            "tagline": {"allow_null": True, "allow_blank": True, "required": False},
            "bio": {"allow_null": True, "allow_blank": True, "required": False},
            "website_url": {"allow_null": True, "allow_blank": True, "required": False},
            "physical_address": {"allow_blank": True, "required": False},
            "support_phone": {"required": False},
            "official_email": {"required": False},
        }

    def _build_absolute_url(self, raw_url: str | None) -> str | None:
        if not raw_url:
            return None
        if raw_url.startswith(("http://", "https://")):
            return raw_url
        request = self.context.get("request")
        if request is not None:
            return request.build_absolute_uri(raw_url)
        return raw_url

    def get_logo_url(self, obj) -> str | None:
        return self._build_absolute_url(obj.logo_url)

    def get_cover_image_url(self, obj) -> str | None:
        return self._build_absolute_url(obj.cover_image_url)
        
    def get_rating(self, obj) -> float:
        return 4.8

    def get_review_count(self, obj) -> int:
        return 12

    def get_active_services_count(self, obj) -> int:
        return 0

from rest_framework import status, permissions, serializers
from rest_framework.views import APIView
from rest_framework.response import Response
from django.db.models import Q
from .models import ProviderProfile, OrganizationInvitation, OrganizationInvitationStatus
from users.models import ProviderStatus

from rest_framework import serializers
from users.models import ProviderProfile


from rest_framework import serializers
from users.models import ProviderProfile
from .models import OrganizationInvitation, OrganizationInvitationStatus


class ProviderSearchSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(
        source="get_category_display", read_only=True
    )
    logo_url = serializers.SerializerMethodField()
    is_invited = serializers.SerializerMethodField()

    class Meta:
        model = ProviderProfile
        fields = [
            "id",
            "business_name",
            "category_display",
            "logo_url",
            "city_county",
            "is_invited",
        ]

    def get_logo_url(self, obj) -> str | None:
        if not obj.logo_url:
            return None
        if obj.logo_url.startswith(("http://", "https://")):
            return obj.logo_url
        request = self.context.get("request")
        return request.build_absolute_uri(obj.logo_url) if request else obj.logo_url

    def get_is_invited(self, obj) -> bool:
        request = self.context.get("request")
        if not request or not hasattr(request.user, "profile"):
            return False

        org_provider = getattr(request.user.profile, "provider_profile", None)
        if not org_provider:
            return False

        return OrganizationInvitation.objects.filter(
            organization=org_provider,
            invitee=obj,
            status=OrganizationInvitationStatus.PENDING,
        ).exists()


from rest_framework import serializers
from users.models import ProviderProfile

class OrganizationMemberSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="official_email", read_only=True)
    full_name = serializers.CharField(source="user_profile.user.get_full_name", read_only=True)

    class Meta:
        model = ProviderProfile
        fields = [
            "id",
            "business_name",
            "email",
            "full_name",
            "status",
            "created_at",
        ]
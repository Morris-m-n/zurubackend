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


class ProviderFullDetailsSerializer(serializers.ModelSerializer):
    """
    Consolidated Serializer fetching Profile, KYC, Payouts, and Performance Metrics.
    """

    kyc_data = ProviderKYCSerializer(read_only=True)
    payout_methods = ProviderPayoutMethodSerializer(many=True, read_only=True)
    category_display = serializers.CharField(
        source="get_category_display", read_only=True
    )
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )

    # Placeholders for metrics (Wire up to actual Booking models when ready)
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
        ]

    def get_rating(self, obj) -> float:
        return 4.8  # Replace with dynamic aggregation (e.g., obj.reviews.aggregate(Avg('score')))

    def get_review_count(self, obj) -> int:
        return 12  # Replace with dynamic count (e.g., obj.reviews.count())

    def get_active_services_count(self, obj) -> int:
        return 0  # Replace with dynamic count (e.g., obj.services.filter(is_active=True).count())
from rest_framework import serializers
from .models import StayService, RideService, GoService, ServiceStatus, Currency
from django.contrib.contenttypes.models import ContentType
from .models import ServiceMedia


from decimal import Decimal, ROUND_HALF_UP
from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers
from .models import ServiceMedia

class BaseServiceSerializer(serializers.ModelSerializer):
    # Fixed field reference to match ProviderProfile.business_name
    organization_name = serializers.CharField(source="organization.business_name", read_only=True)
    media = serializers.SerializerMethodField()

    class Meta:
        fields = [
            "id",
            "organization",
            "organization_name",
            "title",
            "tagline",
            "description",
            "physical_address",
            "city_county",
            "country",
            "latitude",
            "longitude",
            "base_price",
            "rate_unit",
            "currency",
            "status",
            "is_featured",
            "media",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "organization", "status", "created_at", "updated_at"]

    def validate_latitude(self, value):
        if value is not None:
            # Safely quantize floating-point values to max 6 decimal places (e.g. -1.319167)
            return Decimal(str(value)).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)
        return value

    def validate_longitude(self, value):
        if value is not None:
            # Safely quantize floating-point values to max 6 decimal places (e.g. 36.927500)
            return Decimal(str(value)).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)
        return value

    def get_media(self, obj):
        content_type = ContentType.objects.get_for_model(obj)
        media_qs = ServiceMedia.objects.filter(content_type=content_type, object_id=obj.id)
        return ServiceMediaSerializer(media_qs, many=True, context=self.context).data


class StayServiceSerializer(BaseServiceSerializer):
    class Meta(BaseServiceSerializer.Meta):
        model = StayService
        fields = BaseServiceSerializer.Meta.fields + [
            "category",
            "accommodation_type",
            "max_guests",
            "bedrooms",
            "beds",
            "bathrooms",
            "check_in_time",
            "check_out_time",
            "has_wifi",
            "has_swimming_pool",
            "has_air_con",
            "has_parking",
            "has_backup_generator",
            "is_pet_friendly",
            "has_kitchen",
            "house_rules",
            "cancellation_policy",
        ]


from rest_framework import serializers
from .serializers import BaseServiceSerializer
from .models import RideService


class RideServiceSerializer(BaseServiceSerializer):
    is_current_user_assigned_driver = serializers.SerializerMethodField()

    class Meta(BaseServiceSerializer.Meta):
        model = RideService
        fields = BaseServiceSerializer.Meta.fields + [
            "category",
            "vehicle_type",
            "vehicle_make",
            "vehicle_model",
            "registration_number",
            "registration_year",
            "transmission",
            "fuel_type",
            "passenger_capacity",
            "luggage_capacity",
            "is_4x4",
            "has_pop_up_roof",
            "has_air_con",
            "has_roof_rack",
            "is_driver_included",
            "assigned_driver",
            "is_current_user_assigned_driver",
            "requires_deposit",
            "security_deposit_amount",
            "min_driver_age",
        ]

    def get_is_current_user_assigned_driver(self, obj) -> bool:
        request = self.context.get("request")
        if not request or not request.user or request.user.is_anonymous:
            return False

        user_profile = getattr(request.user, "profile", None)
        if not user_profile or not hasattr(user_profile, "provider_profile"):
            return False

        current_provider = user_profile.provider_profile

        # 1. Direct assigned driver match (Fleet/Chauffeur)
        if obj.assigned_driver_id and obj.assigned_driver_id == current_provider.id:
            return True

        # 2. Independent operator match (Solo driver listing without parent organization)
        if hasattr(obj, "organization") and obj.organization:
            if not obj.organization.organization and obj.organization_id == current_provider.id:
                return True

        return False

    def validate(self, attrs):
        # Validate self-drive vs chauffeur rules
        is_driver_included = attrs.get(
            "is_driver_included", getattr(self.instance, "is_driver_included", False)
        )
        requires_deposit = attrs.get(
            "requires_deposit", getattr(self.instance, "requires_deposit", False)
        )
        deposit_amount = attrs.get(
            "security_deposit_amount",
            getattr(self.instance, "security_deposit_amount", None),
        )

        if not is_driver_included and requires_deposit and not deposit_amount:
            raise serializers.ValidationError(
                {
                    "security_deposit_amount": "Deposit amount is required when self-drive requires a deposit."
                }
            )
        return attrs

class GoServiceSerializer(BaseServiceSerializer):
    class Meta(BaseServiceSerializer.Meta):
        model = GoService
        fields = BaseServiceSerializer.Meta.fields + [
            "category",
            "duration_hours",
            "min_group_size",
            "max_group_size",
            "difficulty",
            "distance_km",
            "is_guide_included",
            "assigned_guide",
            "includes_gear",
            "includes_meals_snacks",
            "min_age",
            "included_items",
            "requirements",
        ]

    def validate(self, attrs):
        is_guide_included = attrs.get("is_guide_included", getattr(self.instance, "is_guide_included", True))
        assigned_guide = attrs.get("assigned_guide", getattr(self.instance, "assigned_guide", None))

        # Clear assigned_guide if is_guide_included is explicitly toggled off
        if not is_guide_included and assigned_guide is not None:
            attrs["assigned_guide"] = None

        return attrs

        
class ServiceMediaSerializer(serializers.ModelSerializer):
    # Field to specify which service type we are attaching media to ('stay', 'ride', 'go')
    service_type = serializers.ChoiceField(
        choices=["stay", "ride", "go"], 
        write_only=True, 
        required=True
    )
    service_id = serializers.UUIDField(write_only=True, required=True)

    class Meta:
        model = ServiceMedia
        fields = [
            "id",
            "service_type",
            "service_id",
            "media_type",
            "file",
            "caption",
            "is_cover",
            "display_order",
            "created_at",
        ]
        read_only_fields = ["id", "media_type", "created_at"]

    def validate(self, attrs):
        service_type = attrs.get("service_type")
        service_id = attrs.get("service_id")

        # Map string service_type to model class
        model_map = {
            "stay": StayService,
            "ride": RideService,
            "go": GoService,
        }
        model_cls = model_map.get(service_type)

        try:
            service_obj = model_cls.objects.get(id=service_id)
        except model_cls.DoesNotExist:
            raise serializers.ValidationError({"service_id": f"{service_type.capitalize()}Service with this ID does not exist."})

        # Store validated service object in attrs for perform_create
        attrs["service_obj"] = service_obj
        return attrs

    def create(self, validated_data):
        service_obj = validated_data.pop("service_obj")
        validated_data.pop("service_type")
        validated_data.pop("service_id")

        content_type = ContentType.objects.get_for_model(service_obj)
        
        return ServiceMedia.objects.create(
            content_type=content_type,
            object_id=service_obj.id,
            **validated_data
        )






from django.contrib.contenttypes.models import ContentType
from .models import StayService, RideService, GoService, ServiceMedia


class BaseExploreCardSerializer(serializers.ModelSerializer):
    """Common fields across all explore cards."""
    service_type = serializers.SerializerMethodField()
    provider_name = serializers.CharField(source="organization.business_name", read_only=True)
    media = serializers.SerializerMethodField()

    def get_service_type(self, obj):
        if isinstance(obj, StayService):
            return "STAY"
        elif isinstance(obj, RideService):
            return "RIDE"
        elif isinstance(obj, GoService):
            return "GO"
        return "UNKNOWN"

    def get_media(self, obj):
        content_type = ContentType.objects.get_for_model(obj)
        media_qs = ServiceMedia.objects.filter(
            content_type=content_type, object_id=obj.id
        ).order_by("-is_cover", "display_order", "-created_at")
        return ServiceMediaSerializer(media_qs, many=True, context=self.context).data

class StayExploreCardSerializer(BaseExploreCardSerializer):
    class Meta:
        model = StayService
        fields = [
            "id", "service_type", "title", "tagline", "city_county", "country",
            "base_price", "currency", "rate_unit", "is_featured", "category",
            "accommodation_type", "max_guests", "bedrooms", "provider_name",
            "media",
        ]


class RideExploreCardSerializer(BaseExploreCardSerializer):
    class Meta:
        model = RideService
        fields = [
            "id", "service_type", "title", "tagline", "city_county", "country",
            "base_price", "currency", "rate_unit", "is_featured", "category",
            "vehicle_type", "transmission", "passenger_capacity", "provider_name",
            "media",
        ]


class GoExploreCardSerializer(BaseExploreCardSerializer):
    class Meta:
        model = GoService
        fields = [
            "id", "service_type", "title", "tagline", "city_county", "country",
            "base_price", "currency", "rate_unit", "is_featured", "category",
            "duration_hours", "difficulty", "provider_name",
            "media",
        ]




from rest_framework import serializers
from django.contrib.contenttypes.models import ContentType
from .models import Wishlist, WishlistItem, StayService, RideService, GoService
from .serializers import StayServiceSerializer, RideServiceSerializer, GoServiceSerializer

SERVICE_MODEL_MAP = {
    "stay": StayService,
    "ride": RideService,
    "go": GoService,
}

class WishlistItemSerializer(serializers.ModelSerializer):
    # Write-only inputs for easy frontend payload
    service_type = serializers.ChoiceField(choices=["stay", "ride", "go"], write_only=True)
    service_id = serializers.UUIDField(write_only=True) # Change to IntegerField if using int PKs
    
    # Read-only outputs for the mobile app
    resolved_service_type = serializers.SerializerMethodField()
    service_details = serializers.SerializerMethodField()

    class Meta:
        model = WishlistItem
        fields = [
            "id", 
            "service_type", 
            "service_id", 
            "resolved_service_type", 
            "service_details", 
            "note", 
            "added_at"
        ]
        read_only_fields = ["id", "added_at"]

    def get_resolved_service_type(self, obj):
        model_cls = obj.content_type.model_class()
        for key, cls in SERVICE_MODEL_MAP.items():
            if cls == model_cls:
                return key
        return "unknown"

    def get_service_details(self, obj):
        """Dynamically serialize the underlying Stay, Ride, or Go service."""
        service = obj.service
        if not service:
            return None # Service may have been deleted by provider

        context = self.context
        if isinstance(service, StayService):
            return StayServiceSerializer(service, context=context).data
        elif isinstance(service, RideService):
            return RideServiceSerializer(service, context=context).data
        elif isinstance(service, GoService):
            return GoServiceSerializer(service, context=context).data
        return None

    def validate(self, attrs):
        service_type = attrs.pop("service_type")
        service_id = attrs.pop("service_id")
        model_cls = SERVICE_MODEL_MAP[service_type]

        # Ensure the service actually exists (and optionally is active)
        if not model_cls.objects.filter(id=service_id).exists():
            raise serializers.ValidationError({
                "service_id": f"No {service_type} service found with ID {service_id}."
            })

        attrs["content_type"] = ContentType.objects.get_for_model(model_cls)
        attrs["object_id"] = service_id
        return attrs


class WishlistSerializer(serializers.ModelSerializer):
    items = WishlistItemSerializer(many=True, read_only=True)
    item_count = serializers.IntegerField(source="items.count", read_only=True)

    class Meta:
        model = Wishlist
        fields = [
            "id", 
            "name", 
            "description", 
            "planned_date", 
            "item_count", 
            "items", 
            "created_at", 
            "updated_at"
        ]
        read_only_fields = ["id", "created_at", "updated_at"]







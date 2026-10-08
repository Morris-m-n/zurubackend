from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers
from services.models import ServiceMedia


class UnifiedServiceSearchResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    pillar = serializers.CharField(help_text="STAY, RIDE, or GO")
    title = serializers.CharField()
    tagline = serializers.CharField(allow_null=True, allow_blank=True, required=False)
    city_county = serializers.CharField(allow_blank=True)
    latitude = serializers.FloatField(allow_null=True)
    longitude = serializers.FloatField(allow_null=True)
    base_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    rate_unit = serializers.CharField()
    is_featured = serializers.BooleanField()
    category = serializers.CharField(allow_blank=True, required=False)
    distance_km = serializers.FloatField(allow_null=True)
    score = serializers.FloatField()

    # Plain fields (NOT SerializerMethodField) so values supplied by the views
    # pass through both validation and representation untouched.
    cover_image_url = serializers.CharField(allow_null=True, required=False)
    pillar_details = serializers.DictField(required=False)

    # ------------------------------------------------------------------
    # Helpers used directly by the views (not bound to a field)
    # ------------------------------------------------------------------
    def get_cover_image_url(self, obj):
        """Cover image for a dict (already built by a view) or a model instance."""
        if isinstance(obj, dict):
            if obj.get("cover_image_url"):
                return obj["cover_image_url"]
            return (obj.get("pillar_details") or {}).get("image_url")

        # Model instance fallback. Views batch this lookup, so this is only
        # hit if a caller did not pre-attach `cover_image_url`.
        pre_attached = getattr(obj, "cover_image_url", None)
        if pre_attached:
            return pre_attached

        try:
            content_type = ContentType.objects.get_for_model(obj)
            media = (
                ServiceMedia.objects.filter(content_type=content_type, object_id=obj.id)
                .order_by("-is_cover", "display_order", "-created_at")
                .first()
            )
            if media and media.file:
                request = self.context.get("request")
                if request is not None:
                    return request.build_absolute_uri(media.file.url)
                return media.file.url
        except Exception:
            pass
        return None

    def get_pillar_details(self, obj):
        """Pillar-specific details for a dict or a model instance."""
        if isinstance(obj, dict):
            details = dict(obj.get("pillar_details") or {})
            if not details.get("image_url"):
                details["image_url"] = self.get_cover_image_url(obj)
            return details

        model_name = obj.__class__.__name__
        details = {}

        if model_name == "StayService":
            details = {
                "accommodation_type": obj.accommodation_type,
                "max_guests": obj.max_guests,
                "bedrooms": obj.bedrooms,
                "has_wifi": obj.has_wifi,
                "has_pool": obj.has_swimming_pool,
            }
        elif model_name == "GoService":
            details = {
                "duration_hours": float(obj.duration_hours) if obj.duration_hours else None,
                "difficulty": obj.difficulty,
                "is_guide_included": obj.is_guide_included,
            }
        elif model_name == "RideService":
            details = {
                "vehicle_make": obj.vehicle_make,
                "vehicle_model": obj.vehicle_model,
                "vehicle_type": obj.vehicle_type,
                "passenger_capacity": obj.passenger_capacity,
                "is_driver_included": obj.is_driver_included,
            }

        details["image_url"] = self.get_cover_image_url(obj)
        return details


class NearbyServicesSerializer(serializers.Serializer):
    """Services strictly inside the search radius, grouped by pillar."""
    stays = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    go = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    rides = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)


class CrossSellPillarsSerializer(serializers.Serializer):
    """Recommended services outside the primary search intent."""
    stays = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    go = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    rides = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)


class GlobalSearchResponseSerializer(serializers.Serializer):
    query = serializers.CharField(allow_blank=True)
    location_searched = serializers.CharField(allow_null=True, allow_blank=True)
    detected_pillar = serializers.CharField(help_text="STAY, RIDE, GO, or ALL")
    map_center = serializers.DictField(help_text="{'lat': float, 'lng': float}")

    primary_results = UnifiedServiceSearchResultSerializer(many=True)
    nearby_services = NearbyServicesSerializer()
    cross_sell = CrossSellPillarsSerializer()
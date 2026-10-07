from rest_framework import serializers

class UnifiedServiceSearchResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    pillar = serializers.CharField(help_text="STAY, RIDE, or GO")
    title = serializers.CharField()
    tagline = serializers.CharField(allow_null=True)
    city_county = serializers.CharField()
    latitude = serializers.FloatField(allow_null=True)
    longitude = serializers.FloatField(allow_null=True)
    base_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    rate_unit = serializers.CharField()
    is_featured = serializers.BooleanField()
    category = serializers.CharField()
    distance_km = serializers.FloatField(allow_null=True)
    score = serializers.FloatField()

    # Dynamic Pillar Specifics
    pillar_details = serializers.SerializerMethodField()

    def get_pillar_details(self, obj):
        # Support dict mapping for dynamically formatted dictionaries passing through views
        if isinstance(obj, dict):
            return obj.get("pillar_details", {})
            
        model_name = obj.__class__.__name__
        if model_name == "StayService":
            return {
                "accommodation_type": obj.accommodation_type,
                "max_guests": obj.max_guests,
                "bedrooms": obj.bedrooms,
                "has_wifi": obj.has_wifi,
                "has_pool": obj.has_swimming_pool,
            }
        elif model_name == "GoService":
            return {
                "duration_hours": float(obj.duration_hours) if obj.duration_hours else None,
                "difficulty": obj.difficulty,
                "is_guide_included": obj.is_guide_included,
            }
        elif model_name == "RideService":
            return {
                "vehicle_make": obj.vehicle_make,
                "vehicle_model": obj.vehicle_model,
                "vehicle_type": obj.vehicle_type,
                "passenger_capacity": obj.passenger_capacity,
                "is_driver_included": obj.is_driver_included,
            }
        return {}


class NearbyServicesSerializer(serializers.Serializer):
    """
    Sub-segment dedicated to services strictly located within the 
    defined geographical boundaries (e.g., inside 35-60km of Nairobi/the search anchor).
    """
    stays = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    go = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    rides = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)


class CrossSellPillarsSerializer(serializers.Serializer):
    """
    Recommended services outside the primary search intent to spark exploration.
    """
    stays = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    go = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)
    rides = UnifiedServiceSearchResultSerializer(many=True, required=False, default=list)


class GlobalSearchResponseSerializer(serializers.Serializer):
    query = serializers.CharField()
    location_searched = serializers.CharField(allow_null=True)
    detected_pillar = serializers.CharField(help_text="STAY, RIDE, GO, or ALL")
    map_center = serializers.DictField(help_text="{'lat': float, 'lng': float}")
    
    # Payload segments for Map and Bottom Sheet
    primary_results = UnifiedServiceSearchResultSerializer(many=True)
    
    # 🌟 NEW: Targeted nearby listings for maps/interactive highlights
    nearby_services = NearbyServicesSerializer()
    
    # Recommended non-primary items
    cross_sell = CrossSellPillarsSerializer()
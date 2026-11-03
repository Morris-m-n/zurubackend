import uuid
import secrets
from decimal import Decimal
from datetime import datetime
from django.db import transaction
from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers

from services.models import StayService, RideService, GoService, ServiceMedia
from services.serializers import (
    StayServiceSerializer,
    RideServiceSerializer,
    GoServiceSerializer,
)
from .models import Booking, TripLeg, StayLegDetail, RideLegDetail, GoLegDetail

# Import Modular Price Calculators
from .services.calculators.base import BasePriceCalculator
from .services.calculators.ride_calculator import RidePriceCalculator
from .services.calculators.stay_calculator import StayPriceCalculator
from .services.calculators.go_calculator import GoPriceCalculator


import secrets
from decimal import Decimal
from django.db import transaction
from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers

from .models import (
    Booking, 
    TripLeg, 
    StayLegDetail, 
    RideLegDetail, 
    GoLegDetail
)
from services.models import (
    StayService, 
    RideService, 
    GoService, 
    ServiceMedia
)

# ==============================================================================
# 1. PILLAR LEG DETAILS SERIALIZERS
# ==============================================================================

class StayLegDetailSerializer(serializers.ModelSerializer):
    """Serializer for STAY pillar parameters."""
    nights_count = serializers.ReadOnlyField()

    class Meta:
        model = StayLegDetail
        fields = [
            'check_in_date',
            'check_out_date',
            'guests_count',
            'rooms_count',
            'special_requests',
            'nights_count',
        ]


from decimal import Decimal
from rest_framework import serializers
from .models import RideLegDetail, TripLeg


class RideLegDetailSerializer(serializers.ModelSerializer):
    """Serializer for RIDE pillar parameters with explicit float fields for coordinates."""
    pickup_latitude = serializers.FloatField()
    pickup_longitude = serializers.FloatField()
    dropoff_latitude = serializers.FloatField()
    dropoff_longitude = serializers.FloatField()

    class Meta:
        model = RideLegDetail
        fields = [
            'pickup_address',
            'pickup_latitude',
            'pickup_longitude',
            'pickup_datetime',
            'dropoff_address',
            'dropoff_latitude',
            'dropoff_longitude',
            'passengers_count',
            'driver_notes',
        ]
    def validate(self, data):
        for field in ['pickup_latitude', 'pickup_longitude', 'dropoff_latitude', 'dropoff_longitude']:
            if field in data and data[field] is not None:
                data[field] = round(Decimal(str(data[field])), 6)
        return data


class GoLegDetailSerializer(serializers.ModelSerializer):
    """Serializer for GO pillar parameters."""
    class Meta:
        model = GoLegDetail
        fields = ['scheduled_date', 'time_slot', 'participants_count', 'addons_selected']


# ==============================================================================
# 2. READOUT / FETCH SERIALIZERS (POLYMORPHIC MAPPING)
# ==============================================================================

from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers

from .models import TripLeg, StayLegDetail, RideLegDetail, GoLegDetail
from services.models import ServiceMedia  # Adjust import path if needed


class TripLegSerializer(serializers.ModelSerializer):
    provider_name = serializers.CharField(source="provider.business_name", read_only=True)
    service_summary = serializers.SerializerMethodField()
    pillar_details = serializers.SerializerMethodField()
    can_accept = serializers.SerializerMethodField()

    class Meta:
        model = TripLeg
        fields = [
            'id',
            'pillar',
            'status',
            'is_primary',
            'unit_base_price',
            'leg_total_price',
            'is_completed',
            'completed_at',
            'provider',
            'provider_name',
            'service_summary',
            'pillar_details',
            'can_accept',
        ]

    def get_can_accept(self, obj) -> bool:
        """
        Dynamically calculates if the requesting user can accept this leg:
        1. Leg status must be PENDING.
        2. If a RIDE service has an assigned_driver, ONLY that driver gets True.
        3. Otherwise, permits primary organization owner or unassigned fleet driver.
        """
        if obj.status != TripLeg.Status.PENDING:
            return False

        request = self.context.get('request')
        if not request or not request.user or request.user.is_anonymous:
            return False

        user_profile = getattr(request.user, 'profile', None)
        if not user_profile or not hasattr(user_profile, 'provider_profile'):
            return False

        current_provider = user_profile.provider_profile

        if obj.pillar == TripLeg.Pillar.RIDE:
            service_instance = obj.service
            assigned_driver = getattr(service_instance, 'assigned_driver', None)
            if assigned_driver:
                return assigned_driver.id == current_provider.id

        effective_org = current_provider.organization or current_provider
        return obj.provider_id in [current_provider.id, effective_org.id]

    def get_service_summary(self, obj):
        service_instance = obj.service
        if not service_instance:
            return None

        request = self.context.get('request')
        content_type = ContentType.objects.get_for_model(service_instance)
        first_media = ServiceMedia.objects.filter(
            content_type=content_type, 
            object_id=service_instance.id
        ).first()

        cover_image_url = None
        if first_media and first_media.file:
            cover_image_url = request.build_absolute_uri(first_media.file.url) if request else first_media.file.url

        assigned_driver_data = None
        if hasattr(service_instance, 'assigned_driver') and service_instance.assigned_driver:
            driver = service_instance.assigned_driver
            assigned_driver_data = {
                "id": str(driver.id),
                "business_name": driver.business_name,
                "support_phone": driver.support_phone,
                "official_email": driver.official_email,
            }

        return {
            "id": str(service_instance.id),
            "title": getattr(service_instance, 'title', ''),
            "tagline": getattr(service_instance, 'tagline', ''),
            "physical_address": getattr(service_instance, 'physical_address', ''),
            "city_county": getattr(service_instance, 'city_county', ''),
            "cover_image": cover_image_url,
            "base_price": str(service_instance.base_price),
            "rate_unit": getattr(service_instance, 'rate_unit', ''),
            "currency": getattr(service_instance, 'currency', 'KES'),
            "assigned_driver": assigned_driver_data,
        }

    def get_pillar_details(self, obj):
        context = self.context
        if obj.pillar == TripLeg.Pillar.STAY and hasattr(obj, 'stay_details'):
            return StayLegDetailSerializer(obj.stay_details, context=context).data
        elif obj.pillar == TripLeg.Pillar.RIDE and hasattr(obj, 'ride_details'):
            return RideLegDetailSerializer(obj.ride_details, context=context).data
        elif obj.pillar == TripLeg.Pillar.GO and hasattr(obj, 'go_details'):
            return GoLegDetailSerializer(obj.go_details, context=context).data
        return None

class BookingDetailSerializer(serializers.ModelSerializer):
    """Customer-facing Serializer displaying the full trip itinerary."""
    customer_name = serializers.CharField(source="customer.get_full_name", read_only=True)
    customer_email = serializers.EmailField(source="customer.email", read_only=True)
    legs = TripLegSerializer(many=True, read_only=True)

    class Meta:
        model = Booking
        fields = [
            'id',
            'reference_code',
            'customer',
            'customer_name',
            'customer_email',
            'currency',
            'total_amount',
            'platform_commission',
            'provider_payout_total',
            'status',
            'paystack_reference',
            'paid_at',
            'created_at',
            'updated_at',
            'legs',
        ]
        read_only_fields = fields

from django.db.models import Q
from rest_framework import serializers
from .models import Booking
from .serializers import TripLegSerializer


class ProviderBookingListSerializer(serializers.ModelSerializer):
    """
    Provider-facing Serializer.
    Exposes customer profile details and filters legs visible to the requesting provider.
    """
    customer_name = serializers.SerializerMethodField()
    customer_phone = serializers.SerializerMethodField()
    legs = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = [
            'id',
            'reference_code',
            'customer_name',
            'customer_phone',
            'status',
            'created_at',
            'legs',
        ]
        read_only_fields = fields

    def get_customer_name(self, obj) -> str:
        customer = obj.customer
        if hasattr(customer, 'profile'):
            profile = customer.profile
            full_name = f"{profile.first_name} {profile.last_name}".strip()
            if full_name:
                return full_name
        return customer.get_full_name() or customer.username or customer.email

    def get_customer_phone(self, obj) -> str | None:
        customer = obj.customer
        if hasattr(customer, 'profile'):
            return getattr(customer.profile, 'phone_number', None)
        return None

    def get_legs(self, obj):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return []

        user_profile = getattr(request.user, 'profile', None)
        if not user_profile or not hasattr(user_profile, 'provider_profile'):
            return []

        provider = user_profile.provider_profile
        effective_org = provider.organization or provider

        relevant_legs = []
        for leg in obj.legs.all():
            if leg.provider_id in [provider.id, effective_org.id]:
                relevant_legs.append(leg)
                continue

            if leg.pillar == 'RIDE':
                service_instance = leg.service
                assigned_driver = getattr(service_instance, 'assigned_driver', None)
                if assigned_driver and assigned_driver.id == provider.id:
                    relevant_legs.append(leg)

        return TripLegSerializer(relevant_legs, many=True, context=self.context).data
        
# ==============================================================================
# 3. BOOKING CREATION SERIALIZERS
# ==============================================================================

class TripLegInputSerializer(serializers.Serializer):
    service_id = serializers.UUIDField()
    pillar = serializers.ChoiceField(choices=TripLeg.Pillar.choices)
    is_primary = serializers.BooleanField(default=False)
    quote_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    
    distance_km = serializers.FloatField(required=False, allow_null=True)
    duration_minutes = serializers.FloatField(required=False, allow_null=True)
    rental_days = serializers.IntegerField(required=False, allow_null=True)

    stay_details = StayLegDetailSerializer(required=False, allow_null=True)
    ride_details = RideLegDetailSerializer(required=False, allow_null=True)
    go_details = GoLegDetailSerializer(required=False, allow_null=True)

    def validate(self, data):
        pillar = data.get('pillar')
        if pillar == TripLeg.Pillar.STAY and not data.get('stay_details'):
            raise serializers.ValidationError({"stay_details": "Required for STAY pillar legs."})
        elif pillar == TripLeg.Pillar.RIDE and not data.get('ride_details'):
            raise serializers.ValidationError({"ride_details": "Required for RIDE pillar legs."})
        elif pillar == TripLeg.Pillar.GO and not data.get('go_details'):
            raise serializers.ValidationError({"go_details": "Required for GO pillar legs."})
        return data


class CreateBookingSerializer(serializers.Serializer):
    legs = TripLegInputSerializer(many=True, allow_empty=False)

    def create(self, validated_data):
        user = self.context['request'].user
        legs_input = validated_data['legs']

        with transaction.atomic():
            ref_code = f"ZURU-{secrets.token_hex(4).upper()}"

            booking = Booking.objects.create(
                reference_code=ref_code,
                customer=user,
                total_amount=Decimal('0.00'),
                platform_commission=Decimal('0.00'),
                provider_payout_total=Decimal('0.00'),
                status=Booking.Status.PENDING
            )

            total_booking_price = Decimal('0.00')

            PILLAR_MODEL_MAP = {
                'STAY': StayService,
                'RIDE': RideService,
                'GO': GoService,
            }

            for leg_data in legs_input:
                pillar = leg_data['pillar']
                service_id = leg_data['service_id']
                model_cls = PILLAR_MODEL_MAP.get(pillar)

                if not model_cls:
                    raise serializers.ValidationError({"pillar": f"Invalid pillar '{pillar}'."})

                try:
                    service_instance = model_cls.objects.select_related('organization').get(id=service_id)
                except model_cls.DoesNotExist:
                    raise serializers.ValidationError({"service_id": f"{pillar} Service '{service_id}' not found."})

                unit_price = Decimal(str(service_instance.base_price))
                leg_price = unit_price

                # Create Polymorphic TripLeg
                trip_leg = TripLeg.objects.create(
                    booking=booking,
                    content_type=ContentType.objects.get_for_model(model_cls),
                    object_id=service_instance.id,
                    provider=service_instance.organization,
                    pillar=pillar,
                    is_primary=leg_data.get('is_primary', False),
                    unit_base_price=unit_price,
                    leg_total_price=leg_price
                )

                # Persist detail row
                if pillar == TripLeg.Pillar.STAY:
                    StayLegDetail.objects.create(leg=trip_leg, **leg_data['stay_details'])
                elif pillar == TripLeg.Pillar.RIDE:
                    RideLegDetail.objects.create(leg=trip_leg, **leg_data['ride_details'])
                elif pillar == TripLeg.Pillar.GO:
                    GoLegDetail.objects.create(leg=trip_leg, **leg_data['go_details'])

                total_booking_price += leg_price

            platform_commission = (total_booking_price * Decimal('0.10')).quantize(Decimal('0.01'))
            provider_share = total_booking_price - platform_commission

            booking.total_amount = total_booking_price
            booking.platform_commission = platform_commission
            booking.provider_payout_total = provider_share
            booking.save()

            return booking
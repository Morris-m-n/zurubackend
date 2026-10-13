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


class RideLegDetailSerializer(serializers.ModelSerializer):
    """
    Serializer for RIDE pillar parameters.
    Rounds latitude and longitude to 6 decimal places to guarantee clean 
    compatibility with DecimalField formatting (~10cm precision).
    """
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

class TripLegSerializer(serializers.ModelSerializer):
    provider_name = serializers.CharField(source="provider.business_name", read_only=True)
    service_summary = serializers.SerializerMethodField()
    pillar_details = serializers.SerializerMethodField()

    class Meta:
        model = TripLeg
        fields = [
            'id',
            'pillar',
            'is_primary',
            'unit_base_price',
            'leg_total_price',
            'is_completed',
            'completed_at',
            'provider',
            'provider_name',
            'service_summary',
            'pillar_details',
        ]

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
        }

    def get_pillar_details(self, obj):
        if obj.pillar == TripLeg.Pillar.STAY and hasattr(obj, 'stay_details'):
            return StayLegDetailSerializer(obj.stay_details).data
        elif obj.pillar == TripLeg.Pillar.RIDE and hasattr(obj, 'ride_details'):
            return RideLegDetailSerializer(obj.ride_details).data
        elif obj.pillar == TripLeg.Pillar.GO and hasattr(obj, 'go_details'):
            return GoLegDetailSerializer(obj.go_details).data
        return None


class BookingDetailSerializer(serializers.ModelSerializer):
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


# ==============================================================================
# 3. BOOKING CREATION SERIALIZERS (INTEGRATED WITH CALCULATOR STRATEGIES)
# ==============================================================================

class TripLegInputSerializer(serializers.Serializer):
    """Input serializer for validating individual trip leg items sent from the frontend."""
    service_id = serializers.UUIDField()
    pillar = serializers.ChoiceField(choices=TripLeg.Pillar.choices)
    is_primary = serializers.BooleanField(default=False)
    quote_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    
    # Optional parameters for direct backend calculation if quote_id isn't provided
    distance_km = serializers.FloatField(required=False, allow_null=True)
    duration_minutes = serializers.FloatField(required=False, allow_null=True)
    rental_days = serializers.IntegerField(required=False, allow_null=True)

    # Pillar detail payloads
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
    """
    Master serializer for constructing a complete multi-pillar booking.
    Delegates all pricing logic directly to strategy calculators or cached Redis quotes.
    """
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
                quote_id = leg_data.get('quote_id')
                model_cls = PILLAR_MODEL_MAP.get(pillar)

                if not model_cls:
                    raise serializers.ValidationError({"pillar": f"Invalid pillar '{pillar}'."})

                try:
                    service_instance = model_cls.objects.select_related('organization').get(id=service_id)
                except model_cls.DoesNotExist:
                    raise serializers.ValidationError({"service_id": f"{pillar} Service '{service_id}' not found."})

                unit_price = Decimal(str(service_instance.base_price))
                leg_price = Decimal('0.00')

                # Option A: Claim locked quote from Redis cache
                claimed_quote = None
                if quote_id:
                    claimed_quote = BasePriceCalculator.verify_and_claim_quote(quote_id)

                if claimed_quote:
                    leg_price = Decimal(str(claimed_quote['breakdown']['total_fare']))
                else:
                    # Option B: Re-calculate dynamically via respective calculator strategy
                    if pillar == TripLeg.Pillar.STAY:
                        stay_data = leg_data['stay_details']
                        check_in = stay_data['check_in_date']
                        check_out = stay_data['check_out_date']
                        nights = (check_out - check_in).days or 1
                        
                        calc = StayPriceCalculator(service=service_instance)
                        quote = calc.calculate_quote(nights=nights, guests=stay_data.get('guests_count', 1))
                        leg_price = Decimal(str(quote['breakdown']['total_fare']))

                    elif pillar == TripLeg.Pillar.GO:
                        go_data = leg_data['go_details']
                        participants = go_data.get('participants_count', 1)
                        
                        calc = GoPriceCalculator(service=service_instance)
                        quote = calc.calculate_quote(participants=participants)
                        leg_price = Decimal(str(quote['breakdown']['total_fare']))

                    elif pillar == TripLeg.Pillar.RIDE:
                        ride_data = leg_data.get('ride_details') or {}
                        calc = RidePriceCalculator(service=service_instance)
                        quote = calc.calculate_quote(
                            distance_km=leg_data.get('distance_km'),
                            duration_minutes=leg_data.get('duration_minutes'),
                            rental_days=leg_data.get('rental_days'),
                        )
                        leg_price = Decimal(str(quote['breakdown']['total_fare']))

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

            # Financial Split Calculation (10% Zuru commission / 90% Provider payout)
            platform_commission = (total_booking_price * Decimal('0.10')).quantize(Decimal('0.01'))
            provider_share = total_booking_price - platform_commission

            booking.total_amount = total_booking_price
            booking.platform_commission = platform_commission
            booking.provider_payout_total = provider_share
            booking.save()

            return booking
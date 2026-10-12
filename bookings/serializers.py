import uuid
import secrets
from decimal import Decimal
from datetime import datetime
from django.db import transaction
from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers

from services.models import StayService, RideService, GoService
from .models import Booking, TripLeg, StayLegDetail, RideLegDetail, GoLegDetail


class StayLegDetailSerializer(serializers.ModelSerializer):
    """Serializer for STAY pillar parameters."""
    class Meta:
        model = StayLegDetail
        fields = ['check_in_date', 'check_out_date', 'guests_count', 'rooms_count', 'special_requests']


class RideLegDetailSerializer(serializers.ModelSerializer):
    """
    Serializer for RIDE pillar parameters.
    Rounds latitude and longitude to 6 decimal places to guarantee clean 
    compatibility with DecimalField formatting (~10cm precision).
    """
    class Meta:
        model = RideLegDetail
        fields = [
            'pickup_address', 'pickup_latitude', 'pickup_longitude', 'pickup_datetime',
            'dropoff_address', 'dropoff_latitude', 'dropoff_longitude', 
            'passengers_count', 'driver_notes'
        ]

    def validate(self, data):
        # Round GPS coordinates to 6 decimal places to prevent DecimalField overflow errors
        for field in ['pickup_latitude', 'pickup_longitude', 'dropoff_latitude', 'dropoff_longitude']:
            if field in data and data[field] is not None:
                data[field] = round(Decimal(str(data[field])), 6)
        return data


class GoLegDetailSerializer(serializers.ModelSerializer):
    """Serializer for GO pillar parameters."""
    class Meta:
        model = GoLegDetail
        fields = ['scheduled_date', 'time_slot', 'participants_count', 'addons_selected']


class TripLegInputSerializer(serializers.Serializer):
    """Input serializer for validating individual trip leg items sent from the frontend."""
    service_id = serializers.UUIDField()
    pillar = serializers.ChoiceField(choices=TripLeg.Pillar.choices)
    is_primary = serializers.BooleanField(default=False)
    
    # Optional nested detail payloads corresponding to the selected pillar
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
    
    Performs price calculations based on duration and unit count:
    - STAY: base_price * number of nights
    - GO: base_price * number of participants
    - RIDE: base_price (flat rate/trip fee)
    """
    legs = TripLegInputSerializer(many=True, allow_empty=False)

    def create(self, validated_data):
        user = self.context['request'].user
        legs_input = validated_data['legs']

        with transaction.atomic():
            # 1. Generate unique reference code
            ref_code = f"ZURU-{secrets.token_hex(4).upper()}"

            # 2. Instantiate master booking row
            booking = Booking.objects.create(
                reference_code=ref_code,
                customer=user,
                total_amount=Decimal('0.00'),
                platform_commission=Decimal('0.00'),
                provider_payout_total=Decimal('0.00'),
                status=Booking.Status.PENDING
            )

            total_booking_price = Decimal('0.00')

            # Map pillar choice string to concrete service model
            PILLAR_MODEL_MAP = {
                'STAY': StayService,
                'RIDE': RideService,
                'GO': GoService,
            }

            # 3. Create individual TripLegs & attached Pillar details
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

                # Calculate specific line-item total depending on pillar context
                if pillar == TripLeg.Pillar.STAY:
                    stay_data = leg_data['stay_details']
                    check_in = stay_data['check_in_date']
                    check_out = stay_data['check_out_date']
                    nights = (check_out - check_in).days
                    if nights < 1:
                        nights = 1
                    leg_price = unit_price * Decimal(str(nights))

                elif pillar == TripLeg.Pillar.GO:
                    go_data = leg_data['go_details']
                    participants = go_data.get('participants_count', 1)
                    leg_price = unit_price * Decimal(str(participants))

                elif pillar == TripLeg.Pillar.RIDE:
                    leg_price = unit_price

                # Instantiate TripLeg using Generic Foreign Key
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

            # 4. Calculate Financial Split (10% Zuru commission / 90% Provider payout)
            platform_commission = total_booking_price * Decimal('0.10')
            provider_share = total_booking_price * Decimal('0.90')

            booking.total_amount = total_booking_price
            booking.platform_commission = platform_commission
            booking.provider_payout_total = provider_share
            booking.save()

            return booking
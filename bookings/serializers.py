import uuid
import secrets
from django.db import transaction
from rest_framework import serializers
# from services.models import Service  # Assuming Service is in services app
from .models import Booking, TripLeg, StayLegDetail, RideLegDetail, GoLegDetail
from decimal import Decimal

class StayLegDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = StayLegDetail
        fields = ['check_in_date', 'check_out_date', 'guests_count', 'rooms_count', 'special_requests']


class RideLegDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = RideLegDetail
        fields = [
            'pickup_address', 'pickup_latitude', 'pickup_longitude', 'pickup_datetime',
            'dropoff_address', 'dropoff_latitude', 'dropoff_longitude', 
            'passengers_count', 'driver_notes'
        ]


class GoLegDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = GoLegDetail
        fields = ['scheduled_date', 'time_slot', 'participants_count', 'addons_selected']


class TripLegInputSerializer(serializers.Serializer):
    service_id = serializers.UUIDField()
    pillar = serializers.ChoiceField(choices=TripLeg.Pillar.choices)
    is_primary = serializers.BooleanField(default=False)
    
    # Nested detail objects matching Compose state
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


import uuid
import secrets
from django.db import transaction
from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers

from services.models import StayService, RideService, GoService
from .models import Booking, TripLeg, StayLegDetail, RideLegDetail, GoLegDetail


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
                total_amount=0,
                platform_commission=0,
                provider_payout_total=0,
                status=Booking.Status.PENDING
            )

            total_booking_price = 0

            # Map pillar string to concrete model class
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
                    # Look up service in the concrete table (Stay, Ride, or Go)
                    service_instance = model_cls.objects.select_related('organization').get(id=service_id)
                except model_cls.DoesNotExist:
                    raise serializers.ValidationError({"service_id": f"{pillar} Service '{service_id}' not found."})

                unit_price = service_instance.base_price
                leg_price = unit_price

                # Create TripLeg using Generic Foreign Key
                trip_leg = TripLeg.objects.create(
                    booking=booking,
                    content_type=ContentType.objects.get_for_model(model_cls),
                    object_id=service_instance.id,
                    provider=service_instance.organization, # Mapped from organization on BaseService
                    pillar=pillar,
                    is_primary=leg_data.get('is_primary', False),
                    unit_base_price=unit_price,
                    leg_total_price=leg_price
                )

                # Save pillar-specific detail records
                if pillar == TripLeg.Pillar.STAY:
                    StayLegDetail.objects.create(leg=trip_leg, **leg_data['stay_details'])
                elif pillar == TripLeg.Pillar.RIDE:
                    RideLegDetail.objects.create(leg=trip_leg, **leg_data['ride_details'])
                elif pillar == TripLeg.Pillar.GO:
                    GoLegDetail.objects.create(leg=trip_leg, **leg_data['go_details'])

                total_booking_price += leg_price

            # Change from float (0.10) to Decimal('0.10')
            platform_commission = total_booking_price * Decimal('0.10')
            provider_share = total_booking_price * Decimal('0.90')


            booking.total_amount = total_booking_price
            booking.platform_commission = platform_commission
            booking.provider_payout_total = provider_share
            booking.save()

            return booking
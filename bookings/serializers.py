import logging
import secrets
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from rest_framework import serializers

from services.models import StayService, RideService, GoService, ServiceMedia

from .models import Booking, TripLeg, StayLegDetail, RideLegDetail, GoLegDetail

# Modular price calculators
from .services.calculators.ride_calculator import (
    RidePriceCalculator,
    GoogleRoutingService,
)
from .services.calculators.stay_calculator import StayPriceCalculator
from .services.calculators.go_calculator import GoPriceCalculator

logger = logging.getLogger(__name__)

TWO_PLACES = Decimal('0.01')

# Keys we will look for in a calculator's quote dict, in priority order.
# Adjust / trim this once you confirm what your calculators return.
QUOTE_TOTAL_KEYS = (
    'total_fare',
    'total',
    'total_price',
    'grand_total',
    'total_amount',
    'final_price',
    'price',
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

    def validate(self, data):
        check_in = data.get('check_in_date')
        check_out = data.get('check_out_date')
        if check_in and check_out and check_out <= check_in:
            raise serializers.ValidationError(
                {"check_out_date": "Check-out date must be after check-in date."}
            )
        return data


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
            cover_image_url = (
                request.build_absolute_uri(first_media.file.url) if request else first_media.file.url
            )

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

    # Pricing inputs (RIDE). Used as a fallback only if server-side routing fails.
    distance_km = serializers.FloatField(required=False, allow_null=True)
    duration_minutes = serializers.FloatField(required=False, allow_null=True)
    rental_days = serializers.IntegerField(required=False, allow_null=True)
    rental_hours = serializers.IntegerField(required=False, allow_null=True)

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

    PILLAR_MODEL_MAP = {
        'STAY': StayService,
        'RIDE': RideService,
        'GO': GoService,
    }

    # ------------------------------------------------------------------
    # Pricing helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_total(quote) -> Decimal:
        """Pull the final total out of a calculator quote and normalise it to 2dp."""
        if isinstance(quote, (int, float, Decimal, str)):
            raw = quote
        elif isinstance(quote, dict):
            raw = None
            # Calculators nest the total under quote['breakdown']['total_fare'],
            # so check the breakdown first, then the top level.
            breakdown = quote.get('breakdown')
            sources = [breakdown, quote] if isinstance(breakdown, dict) else [quote]
            for source in sources:
                for key in QUOTE_TOTAL_KEYS:
                    if source.get(key) is not None:
                        raw = source[key]
                        break
                if raw is not None:
                    break
            if raw is None:
                raise serializers.ValidationError(
                    {"legs": f"Price calculator returned no total. Keys: {list(quote.keys())}"}
                )
        else:
            raise serializers.ValidationError({"legs": "Unexpected price calculator response."})

        try:
            total = Decimal(str(raw)).quantize(TWO_PLACES)
        except (InvalidOperation, ValueError):
            raise serializers.ValidationError({"legs": f"Invalid price value '{raw}' from calculator."})

        if total <= 0:
            raise serializers.ValidationError({"legs": "Calculated leg price must be greater than zero."})
        return total

    def _calculate_leg_total(self, pillar, service_instance, leg_data) -> Decimal:
        """
        Recompute the leg price on the server using the same calculators the
        estimate endpoints use. Never trust a price sent by the client.
        """
        try:
            if pillar == TripLeg.Pillar.STAY:
                details = leg_data['stay_details']
                nights = max((details['check_out_date'] - details['check_in_date']).days, 1)
                quote = StayPriceCalculator(service=service_instance).calculate_quote(
                    nights=nights,
                    guests=int(details.get('guests_count') or 1),
                )

            elif pillar == TripLeg.Pillar.RIDE:
                details = leg_data['ride_details']
                distance_km = leg_data.get('distance_km')
                duration_minutes = leg_data.get('duration_minutes')

                # Prefer server-side route resolution from coordinates
                try:
                    route = GoogleRoutingService.get_route_matrix(
                        origin_lat=float(details['pickup_latitude']),
                        origin_lng=float(details['pickup_longitude']),
                        dest_lat=float(details['dropoff_latitude']),
                        dest_lng=float(details['dropoff_longitude']),
                    )
                    distance_km = route['distance_km']
                    duration_minutes = route['duration_minutes']
                except Exception as exc:
                    logger.warning(
                        "Google routing failed for service %s, using client-supplied values: %s",
                        service_instance.id, exc,
                    )

                quote = RidePriceCalculator(service=service_instance).calculate_quote(
                    distance_km=float(distance_km) if distance_km is not None else None,
                    duration_minutes=float(duration_minutes) if duration_minutes is not None else None,
                    rental_days=leg_data.get('rental_days'),
                    rental_hours=leg_data.get('rental_hours'),
                    surge_multiplier=1.0,  # resolve surge server-side, never from the client
                )

            elif pillar == TripLeg.Pillar.GO:
                details = leg_data['go_details']
                quote = GoPriceCalculator(service=service_instance).calculate_quote(
                    participants=int(details.get('participants_count') or 1),
                )

            else:
                raise serializers.ValidationError({"pillar": f"Invalid pillar '{pillar}'."})

        except serializers.ValidationError:
            raise
        except Exception as exc:
            logger.exception("Price calculation failed for %s service %s", pillar, service_instance.id)
            raise serializers.ValidationError({"legs": f"Could not calculate price: {exc}"})

        return self._extract_total(quote)

    # ------------------------------------------------------------------
    # Creation
    # ------------------------------------------------------------------

    def create(self, validated_data):
        user = self.context['request'].user
        legs_input = validated_data['legs']

        commission_rate = Decimal(str(getattr(settings, 'PLATFORM_COMMISSION_RATE', '0.10')))

        with transaction.atomic():
            ref_code = f"ZURU-{secrets.token_hex(4).upper()}"

            booking = Booking.objects.create(
                reference_code=ref_code,
                customer=user,
                total_amount=Decimal('0.00'),
                platform_commission=Decimal('0.00'),
                provider_payout_total=Decimal('0.00'),
                status=Booking.Status.PENDING,
            )

            total_booking_price = Decimal('0.00')

            for leg_data in legs_input:
                pillar = leg_data['pillar']
                service_id = leg_data['service_id']
                model_cls = self.PILLAR_MODEL_MAP.get(pillar)

                if not model_cls:
                    raise serializers.ValidationError({"pillar": f"Invalid pillar '{pillar}'."})

                try:
                    service_instance = model_cls.objects.select_related('organization').get(id=service_id)
                except model_cls.DoesNotExist:
                    raise serializers.ValidationError(
                        {"service_id": f"{pillar} Service '{service_id}' not found."}
                    )

                # TODO: also reject services that are not APPROVED, as the estimate views do.

                unit_price = Decimal(str(service_instance.base_price)).quantize(TWO_PLACES)
                leg_price = self._calculate_leg_total(pillar, service_instance, leg_data)

                trip_leg = TripLeg.objects.create(
                    booking=booking,
                    content_type=ContentType.objects.get_for_model(model_cls),
                    object_id=service_instance.id,
                    provider=service_instance.organization,
                    pillar=pillar,
                    is_primary=leg_data.get('is_primary', False),
                    unit_base_price=unit_price,
                    leg_total_price=leg_price,
                )

                # Persist detail row
                if pillar == TripLeg.Pillar.STAY:
                    StayLegDetail.objects.create(leg=trip_leg, **leg_data['stay_details'])
                elif pillar == TripLeg.Pillar.RIDE:
                    RideLegDetail.objects.create(leg=trip_leg, **leg_data['ride_details'])
                elif pillar == TripLeg.Pillar.GO:
                    GoLegDetail.objects.create(leg=trip_leg, **leg_data['go_details'])

                total_booking_price += leg_price

            platform_commission = (total_booking_price * commission_rate).quantize(TWO_PLACES)
            provider_share = total_booking_price - platform_commission

            booking.total_amount = total_booking_price
            booking.platform_commission = platform_commission
            booking.provider_payout_total = provider_share
            booking.save()

            return booking
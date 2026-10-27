from django.db import models

# Create your models here.
import uuid
from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator


import uuid
from decimal import Decimal
from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType

# ==============================================================================
# 1. MASTER BOOKING CONTAINER (FINANCIAL ESCROW LIFECYCLE)
# ==============================================================================

class Booking(models.Model):
    """
    Top-level order container representing a multi-pillar trip itinerary.
    
    A single Booking object groups multiple services across different pillars 
    (STAY, RIDE, GO) into one unified checkout transaction. It handles global 
    state transitions, financial calculations, Paystack gateway references, 
    and escrow holds.
    """

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Payment'          # Order created; awaiting Paystack authorization
        HELD_IN_ESCROW = 'HELD_IN_ESCROW', 'Held in Escrow' # Paid; funds locked in Paystack Subaccount
        COMPLETED = 'COMPLETED', 'Completed'            # All trip legs executed successfully
        RELEASED = 'RELEASED', 'Payout Released'        # Escrow unlocked; funds paid out to providers
        CANCELLED = 'CANCELLED', 'Cancelled'            # Abandoned or cancelled prior to completion
        REFUNDED = 'REFUNDED', 'Refunded'              # Customer refunded from escrow pool

    # --- Primary Identity ---
    id = models.UUIDField(
        primary_key=True, 
        default=uuid.uuid4, 
        editable=False,
        help_text="Unique internal UUID for system referencing."
    )
    reference_code = models.CharField(
        max_length=20, 
        unique=True, 
        db_index=True,
        help_text="Human-readable booking reference (e.g., ZURU-A8F2) passed to Paystack."
    )
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.PROTECT, 
        related_name='bookings',
        help_text="The traveler/customer who placed and paid for this booking."
    )

    # --- Aggregate Financials Across All Legs ---
    currency = models.CharField(
        max_length=3, 
        default='KES',
        help_text="ISO currency code for transaction processing (default: KES)."
    )
    total_amount = models.DecimalField(
        max_digits=12, 
        decimal_places=2,
        help_text="Gross total price charged to the customer across all legs."
    )
    platform_commission = models.DecimalField(
        max_digits=12, 
        decimal_places=2,
        help_text="Platform fee retained by Zuru (10% flat rate of total_amount)."
    )
    provider_payout_total = models.DecimalField(
        max_digits=12, 
        decimal_places=2,
        help_text="Net payout pool reserved for providers (90% of total_amount)."
    )

    # --- Lifecycle & Escrow State ---
    status = models.CharField(
        max_length=20, 
        choices=Status.choices, 
        default=Status.PENDING,
        db_index=True,
        help_text="Current financial lifecycle state of the master booking."
    )
    paystack_reference = models.CharField(
        max_length=100, 
        blank=True, 
        null=True, 
        db_index=True,
        help_text="Transaction reference string returned by Paystack during initialization."
    )
    paid_at = models.DateTimeField(
        blank=True, 
        null=True,
        help_text="Timestamp when the Paystack charge.success webhook was received."
    )

    # --- Timestamps ---
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Booking"
        verbose_name_plural = "Bookings"

    def __str__(self):
        """Returns string representation featuring reference code and customer full name."""
        customer_name = self.customer.get_full_name() or self.customer.username
        return f"Booking {self.reference_code} ({customer_name})"

    def calculate_financials(self):
        """
        Recalculates aggregate pricing, platform commission, and provider payouts
        from all attached TripLeg records. Call this before saving a booking.
        """
        total = sum(leg.leg_total_price for leg in self.legs.all())
        self.total_amount = total
        self.platform_commission = total * Decimal('0.10')
        self.provider_payout_total = total * Decimal('0.90')


# ==============================================================================
# 2. POLYMORPHIC TRIP LEG MODEL (OPERATIONAL FULFILLMENT LIFECYCLE)
# ==============================================================================

class TripLeg(models.Model):
    """
    Represents an individual line item/service leg within a Master Booking.
    
    Uses Django ContentTypes (GenericForeignKey) to polymorphicly link to concrete 
    service models (`StayService`, `RideService`, or `GoService`) without tight coupling.
    Tracks provider/driver operational acceptance and completion.
    """

    class Pillar(models.TextChoices):
        STAY = 'STAY', 'Stay / Accommodation'
        RIDE = 'RIDE', 'Ride / Transport'
        GO = 'GO', 'Go / Tour & Experience'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Acceptance'
        ACCEPTED = 'ACCEPTED', 'Accepted'
        IN_PROGRESS = 'IN_PROGRESS', 'In Progress'
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'

    # --- Primary Identity & Parent Relation ---
    id = models.UUIDField(
        primary_key=True, 
        default=uuid.uuid4, 
        editable=False,
        help_text="Unique identifier for this specific itinerary leg."
    )
    booking = models.ForeignKey(
        Booking, 
        on_delete=models.CASCADE, 
        related_name='legs',
        help_text="Master booking container this leg belongs to."
    )

    # --- Generic Foreign Key to StayService / RideService / GoService ---
    content_type = models.ForeignKey(
        ContentType, 
        on_delete=models.PROTECT,
        help_text="Django ContentType pointing to StayService, RideService, or GoService."
    )
    object_id = models.UUIDField(
        help_text="UUID primary key of the targeted concrete service instance."
    )
    service = GenericForeignKey('content_type', 'object_id')

    # --- Provider Ownership & Pillar Categorization ---
    provider = models.ForeignKey(
        'users.ProviderProfile', 
        on_delete=models.PROTECT, 
        related_name='trip_legs',
        help_text="Organization offering this service; receives payout upon release."
    )
    pillar = models.CharField(
        max_length=10, 
        choices=Pillar.choices,
        help_text="Pillar type classification (STAY, RIDE, or GO)."
    )
    is_primary = models.BooleanField(
        default=False,
        help_text="True if this leg was the anchor service that initiated the trip build."
    )

    # --- Line-Item Pricing ---
    unit_base_price = models.DecimalField(
        max_digits=10, 
        decimal_places=2,
        help_text="Standard unit price per night, participant, or trip flat rate."
    )
    leg_total_price = models.DecimalField(
        max_digits=10, 
        decimal_places=2,
        help_text="Final calculated line-item price (e.g., unit_base_price x nights)."
    )

    # --- Operational Fulfillment State ---
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        help_text="Fulfillment lifecycle state for this specific leg."
    )
    is_completed = models.BooleanField(
        default=False,
        help_text="Flag indicating whether this specific leg has been completed."
    )
    completed_at = models.DateTimeField(
        blank=True, 
        null=True,
        help_text="Timestamp marking when service rendering was completed."
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('booking', 'pillar') # At most 1 leg per pillar per trip
        verbose_name = "Trip Leg"
        verbose_name_plural = "Trip Legs"

    def __str__(self):
        """Returns readable summary string for administrative monitoring."""
        return f"{self.pillar} Leg ({self.object_id}) [{self.status}] - {self.booking.reference_code}"

# ==============================================================================
# 3. PILLAR-SPECIFIC LEG DETAILS (ONE-TO-ONE EXTENSIONS)
# ==============================================================================

class StayLegDetail(models.Model):
    """
    Stores accommodation-specific parameters for a STAY pillar leg.
    
    Tracks check-in/check-out dates, guest counts, room configurations, and
    special traveler requests for hotels, villas, or serviced apartments.
    """

    leg = models.OneToOneField(
        TripLeg, 
        on_delete=models.CASCADE, 
        related_name='stay_details',
        help_text="Parent TripLeg object."
    )
    
    check_in_date = models.DateField(help_text="Date guest arrives for stay.")
    check_out_date = models.DateField(help_text="Date guest departs from stay.")
    guests_count = models.PositiveIntegerField(
        default=1, 
        validators=[MinValueValidator(1)],
        help_text="Total number of guests staying."
    )
    rooms_count = models.PositiveIntegerField(
        default=1, 
        validators=[MinValueValidator(1)],
        help_text="Total number of rooms reserved."
    )
    special_requests = models.TextField(
        blank=True, 
        null=True,
        help_text="Optional traveler requests (e.g., high floor, late check-in)."
    )

    @property
    def nights_count(self):
        """
        Calculates total duration of the stay in nights.
        Used for billing line-item sub-totals.
        """
        if self.check_out_date and self.check_in_date:
            delta = (self.check_out_date - self.check_in_date).days
            return max(delta, 1)
        return 1

    def __str__(self):
        return f"Stay Details ({self.check_in_date} to {self.check_out_date}) - Leg {self.leg.id}"


class RideLegDetail(models.Model):
    """
    Stores transport/rental-specific parameters for a RIDE pillar leg.
    
    Captures precise geographic route details (GPS coordinates and formatted addresses)
    selected via the mobile app's RoutePicker map component.
    """

    leg = models.OneToOneField(
        TripLeg, 
        on_delete=models.CASCADE, 
        related_name='ride_details',
        help_text="Parent TripLeg object."
    )
    
    # --- Pickup Location Data ---
    pickup_address = models.CharField(
        max_length=255,
        help_text="Human-readable pickup address or landmark name."
    )
    pickup_latitude = models.DecimalField(
        max_digits=12, 
        decimal_places=8,
        help_text="Pickup point latitude coordinate."
    )
    pickup_longitude = models.DecimalField(
        max_digits=12, 
        decimal_places=8,
        help_text="Pickup point longitude coordinate."
    )
    pickup_datetime = models.DateTimeField(
        help_text="Scheduled date and time for passenger pickup."
    )

    # --- Dropoff Location Data ---
    dropoff_address = models.CharField(
        max_length=255,
        help_text="Human-readable dropoff address or landmark name."
    )
    dropoff_latitude = models.DecimalField(
        max_digits=12, 
        decimal_places=8,
        help_text="Dropoff point latitude coordinate."
    )
    dropoff_longitude = models.DecimalField(
        max_digits=12, 
        decimal_places=8,
        help_text="Dropoff point longitude coordinate."
    )

    # --- Operational Logistics ---
    passengers_count = models.PositiveIntegerField(
        default=1,
        help_text="Number of passengers occupying vehicle."
    )
    driver_notes = models.TextField(
        blank=True, 
        null=True,
        help_text="Special instructions for driver (e.g., extra luggage, child seat)."
    )

    def __str__(self):
        return f"Ride Details ({self.pickup_address} -> {self.dropoff_address}) - Leg {self.leg.id}"

class GoLegDetail(models.Model):
    """
    Stores tour/experience-specific parameters for a GO pillar leg.
    
    Captures scheduled tour dates, session time slots, participant numbers, and
    selected optional activity add-ons.
    """

    leg = models.OneToOneField(
        TripLeg, 
        on_delete=models.CASCADE, 
        related_name='go_details',
        help_text="Parent TripLeg object."
    )
    
    scheduled_date = models.DateField(
        help_text="Target date for the excursion or activity."
    )
    time_slot = models.CharField(
        max_length=50, 
        blank=True, 
        null=True, 
        help_text="Session timing (e.g., '09:00 AM', '14:30 PM', or 'Sunset Session')."
    )
    participants_count = models.PositiveIntegerField(
        default=1, 
        validators=[MinValueValidator(1)],
        help_text="Number of active participants booked for this experience."
    )
    addons_selected = models.JSONField(
        default=list, 
        blank=True, 
        help_text="Array of selected optional add-ons (e.g., ['Gear Rental', 'Lunch Package'])."
    )

    def __str__(self):
        return f"Go Details ({self.scheduled_date} @ {self.time_slot}) - Leg {self.leg.id}"
from django.db import models

# Create your models here.
import uuid
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator


# ==========================================
# 0. COMMON CHOICES (Dropdown Enums)
# ==========================================
class ServiceStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    PENDING_APPROVAL = "PENDING_APPROVAL", "Pending Approval"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    INACTIVE = "INACTIVE", "Inactive"
    SUSPENDED = "SUSPENDED", "Suspended"

class Currency(models.TextChoices):
    KES = "KES", "Kenyan Shilling (KES)"
    USD = "USD", "US Dollar ($)"
    EUR = "EUR", "Euro (€)"


class RateUnit(models.TextChoices):
    # Ride Services
    PER_HOUR = "PER_HOUR", "Per Hour"
    PER_DAY = "PER_DAY", "Per Day"
    PER_KM = "PER_KM", "Per Kilometer"
    FLAT_RATE = "FLAT_RATE", "Flat Rate (Fixed Distance/Transfer)"

    # Stay Services
    PER_NIGHT = "PER_NIGHT", "Per Night"
    PER_WEEK = "PER_WEEK", "Per Week"
    PER_MONTH = "PER_MONTH", "Per Month"

    # Go Experiences
    PER_PERSON = "PER_PERSON", "Per Person (Ticket)"
    PER_GROUP = "PER_GROUP", "Per Group / Flat Tour Fee"


# ==========================================
# 1. ABSTRACT BASE MODEL
# ==========================================
class BaseService(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    # 🏢 Ownership (Organization / Primary Provider)
    organization = models.ForeignKey(
        "users.ProviderProfile",
        on_delete=models.CASCADE,
        related_name="%(class)s_services",
        help_text="The parent provider/organization offering this service."
    )
    
    # 📝 Universal Core Information
    title = models.CharField(
        max_length=255, 
        help_text="Catchy title (e.g. '4x4 Safari Landcruiser', 'Lakeview Villa', 'Mt. Longonot Day Hike')"
    )
    tagline = models.CharField(max_length=255, blank=True, null=True)
    description = models.TextField(help_text="Full detailed overview of the offering.")
    
    # 📍 Location & Geospatial Data
    physical_address = models.CharField(max_length=255, blank=True, null=True)
    city_county = models.CharField(max_length=100, help_text="e.g. Nairobi, Naivasha, Diani")
    country = models.CharField(max_length=100, default="Kenya")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    
    # 💰 Pricing Structure
    base_price = models.DecimalField(
        max_digits=12, 
        decimal_places=2, 
        validators=[MinValueValidator(0)],
        help_text="Standard rate (Nightly for Stay, Daily/Trip for Ride, Per Person for Go)"
    )
    currency = models.CharField(max_length=10, choices=Currency.choices, default=Currency.KES)
    
    # ⚙️ Platform Status
    status = models.CharField(max_length=20, choices=ServiceStatus.choices, default=ServiceStatus.DRAFT)
    is_featured = models.BooleanField(default=False)
    
    # 🕒 Audit Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    rate_unit = models.CharField(
        max_length=20,
        choices=RateUnit.choices,
        default=RateUnit.PER_DAY,
        help_text="Pricing model/unit for billing calculations."
    )

    class Meta:
        abstract = True


# ==========================================
# 2. STAY SERVICE (Accommodations)
# ==========================================
class StayCategory(models.TextChoices):
    HOTEL = "HOTEL", "Hotel / Resort"
    VILLA = "VILLA", "Villa / Standalone House"
    APARTMENT = "APARTMENT", "Apartment / Serviced Flat"
    GLAMPING = "GLAMPING", "Glamping / Luxury Tent"
    CAMPSITE = "CAMPSITE", "Campsite / Bare Pitch"
    BED_AND_BREAKFAST = "BNB", "Bed & Breakfast / Guest House"


class AccommodationType(models.TextChoices):
    ENTIRE_PLACE = "ENTIRE_PLACE", "Entire Place"
    PRIVATE_ROOM = "PRIVATE_ROOM", "Private Room"
    SHARED_ROOM = "SHARED_ROOM", "Shared Room / Hostel Bed"


class StayService(BaseService):
    category = models.CharField(max_length=30, choices=StayCategory.choices) # 👈 Dropdown
    accommodation_type = models.CharField(
        max_length=30, 
        choices=AccommodationType.choices, 
        default=AccommodationType.ENTIRE_PLACE
    ) # 👈 Dropdown

    # Capacity & Layout
    max_guests = models.PositiveIntegerField(default=1)
    bedrooms = models.PositiveIntegerField(default=1)
    beds = models.PositiveIntegerField(default=1)
    bathrooms = models.DecimalField(max_digits=3, decimal_places=1, default=1.0) # Allows 1.5 baths

    # Operational Timings
    check_in_time = models.TimeField(default="14:00")
    check_out_time = models.TimeField(default="10:00")

    # Key Amenities (Explicit Booleans for fast indexed filtering)
    has_wifi = models.BooleanField(default=False)
    has_swimming_pool = models.BooleanField(default=False)
    has_air_con = models.BooleanField(default=False)
    has_parking = models.BooleanField(default=False)
    has_backup_generator = models.BooleanField(default=False)
    is_pet_friendly = models.BooleanField(default=False)
    has_kitchen = models.BooleanField(default=False)

    # Policies
    house_rules = models.TextField(blank=True, null=True, help_text="No smoking, no loud parties after 10 PM, etc.")
    cancellation_policy = models.TextField(blank=True, null=True)

    class Meta:
        db_table = "stay_services"


# ==========================================
# 3. RIDE SERVICE (Transport & Rentals)
# ==========================================
class RideCategory(models.TextChoices):
    SELF_DRIVE = "SELF_DRIVE", "Self-Drive Rental"
    CHAUFFEUR = "CHAUFFEUR", "Chauffered Drive / Taxi"
    AIRPORT_TRANSFER = "AIRPORT_TRANSFER", "Airport Transfer"
    SAFARI_HIRE = "SAFARI_HIRE", "Safari / Tour Vehicle"
    BOAT_CHARTER = "BOAT_CHARTER", "Boat / Watercraft Charter"


class VehicleType(models.TextChoices):
    SEDAN = "SEDAN", "Sedan / Hatchback"
    SUV = "SUV", "SUV / Crossover"
    FOUR_BY_FOUR = "4X4_LANDCRUISER", "4x4 Safari Land Cruiser / Patrol"
    MINIVAN = "MINIVAN", "Minivan / Tour Van (7-14 Seater)"
    BUS = "BUS", "Coaster / Bus (20+ Seater)"
    MOTORBIKE = "MOTORBIKE", "Motorbike / Scooter"
    BOAT = "BOAT", "Speedboat / Dhow / Yacht"


class TransmissionType(models.TextChoices):
    AUTOMATIC = "AUTOMATIC", "Automatic"
    MANUAL = "MANUAL", "Manual"


class FuelType(models.TextChoices):
    PETROL = "PETROL", "Petrol"
    DIESEL = "DIESEL", "Diesel"
    HYBRID = "HYBRID", "Hybrid"
    ELECTRIC = "ELECTRIC", "Electric"


class RideService(BaseService):
    category = models.CharField(max_length=30, choices=RideCategory.choices) # 👈 Dropdown
    vehicle_type = models.CharField(max_length=30, choices=VehicleType.choices) # 👈 Dropdown
    
    # Vehicle Identity
    vehicle_make = models.CharField(max_length=50, help_text="e.g. Toyota, Nissan, Land Rover")
    vehicle_model = models.CharField(max_length=50, help_text="e.g. Land Cruiser, Prado, Axio")
    registration_number = models.CharField(max_length=20, unique=True, help_text="e.g. KDA 123X")
    registration_year = models.PositiveIntegerField(null=True, blank=True)

    # Technical Specs
    transmission = models.CharField(max_length=20, choices=TransmissionType.choices, default=TransmissionType.AUTOMATIC) # 👈 Dropdown
    fuel_type = models.CharField(max_length=20, choices=FuelType.choices, default=FuelType.DIESEL) # 👈 Dropdown
    passenger_capacity = models.PositiveIntegerField(default=4)
    luggage_capacity = models.PositiveIntegerField(default=2)

    # Off-Road & Comfort Capabilities
    is_4x4 = models.BooleanField(default=False)
    has_pop_up_roof = models.BooleanField(default=False, help_text="Common for safari game drives")
    has_air_con = models.BooleanField(default=True)
    has_roof_rack = models.BooleanField(default=False)

    # Operation Mode & Driver Assignment
    is_driver_included = models.BooleanField(default=False, help_text="True for Chauffeur/Transfer, False for Self-Drive")
    assigned_driver = models.ForeignKey(
        "users.ProviderProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_rides",
        help_text="If chauffeur-driven, select an active driver profile under the organization."
    )

    # Self-Drive Requirements (Only used if is_driver_included = False)
    requires_deposit = models.BooleanField(default=False)
    security_deposit_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    min_driver_age = models.PositiveIntegerField(default=21, null=True, blank=True)

    class Meta:
        db_table = "ride_services"


# ==========================================
# 4. GO SERVICE (Experiences & Destinations)
# ==========================================
class GoCategory(models.TextChoices):
    HIKE_TREK = "HIKE_TREK", "Hike / Trekking"
    CULTURAL_MUSEUM = "CULTURAL_MUSEUM", "Museum, Park & Cultural Entry"
    DAY_TOUR = "DAY_TOUR", "Guided City / Excursion Day Tour"
    WATER_SPORTS = "WATER_SPORTS", "Water Sports & Boat Trips"
    EXTREME_ADVENTURE = "EXTREME_ADVENTURE", "Extreme Sports (Zipline, Rafting, Quad)"
    FOOD_NIGHTLIFE = "FOOD_NIGHTLIFE", "Culinary, Tasting & Nightlife"


class DifficultyLevel(models.TextChoices):
    EASY = "EASY", "Easy (Suitable for all ages & families)"
    MODERATE = "MODERATE", "Moderate (Requires basic fitness)"
    CHALLENGING = "CHALLENGING", "Challenging (Steep terrain, high stamina)"
    EXTREME = "EXTREME", "Extreme (Technical gear / high altitude)"

class GoService(BaseService):
    category = models.CharField(max_length=30, choices=GoCategory.choices)

    # Timing & Group Sizes
    duration_hours = models.DecimalField(
        max_digits=5, 
        decimal_places=1, 
        help_text="Duration in hours (e.g. 4.5 for half day, 8.0 for full day)"
    )
    min_group_size = models.PositiveIntegerField(default=1)
    max_group_size = models.PositiveIntegerField(null=True, blank=True, help_text="Leave blank if unlimited")

    # Hike / Outdoor Specifics (Nullable if museum/entry ticket)
    difficulty = models.CharField(
        max_length=20, 
        choices=DifficultyLevel.choices, 
        default=DifficultyLevel.EASY,
        null=True, blank=True
    )
    distance_km = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, help_text="Trail length in KM")

    # Inclusions & Guide Assignment
    is_guide_included = models.BooleanField(default=True)
    assigned_guide = models.ForeignKey(
        "users.ProviderProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_experiences",
        help_text="If a guide is included, select an active guide/tour member profile under the organization."
    )

    # Inclusions & Age Limits
    includes_gear = models.BooleanField(default=False)
    includes_meals_snacks = models.BooleanField(default=False)
    min_age = models.PositiveIntegerField(default=0, help_text="0 means all ages are welcome")

    # Detailed Checklist Items
    included_items = models.TextField(
        blank=True, 
        null=True, 
        help_text="List items included (e.g. Park entrance fees, Bottled water, First aid)"
    )
    requirements = models.TextField(
        blank=True, 
        null=True, 
        help_text="What guests should bring (e.g. Hiking boots, Rain jacket, Passport)"
    )

    class Meta:
        db_table = "go_services"

import uuid
from django.db import models
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import FileExtensionValidator


class MediaType(models.TextChoices):
    IMAGE = "IMAGE", "Image"
    VIDEO = "VIDEO", "Video"


class ServiceMedia(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Generic relation to target StayService, RideService, or GoService
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField()
    content_object = GenericForeignKey("content_type", "object_id")

    # Media Details
    media_type = models.CharField(max_length=10, choices=MediaType.choices, default=MediaType.IMAGE)
    file = models.FileField(
        upload_to="services/media/%Y/%m/",
        validators=[
            FileExtensionValidator(
                allowed_extensions=["jpg", "jpeg", "png", "webp", "mp4", "mov", "avi"]
            )
        ]
    )
    caption = models.CharField(max_length=255, blank=True, null=True)
    is_cover = models.BooleanField(default=False, help_text="Set to true for the primary thumbnail image.")
    display_order = models.PositiveIntegerField(default=0, help_text="Order in which media appears in gallery.")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "service_media"
        ordering = ["display_order", "-is_cover", "-created_at"]
        indexes = [
            models.Index(fields=["content_type", "object_id"]),
        ]

    def save(self, *args, **kwargs):
        # Auto-detect media type if not set
        if self.file:
            ext = self.file.name.split('.')[-1].lower()
            if ext in ["mp4", "mov", "avi"]:
                self.media_type = MediaType.VIDEO
            else:
                self.media_type = MediaType.IMAGE

        # Ensure only one cover media exists per service instance
        if self.is_cover:
            ServiceMedia.objects.filter(
                content_type=self.content_type,
                object_id=self.object_id,
                is_cover=True
            ).exclude(id=self.id).update(is_cover=False)

        super().save(*args, **kwargs)







import uuid
from django.db import models
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType

class Wishlist(models.Model):
    """A trip collection created by a user to group saved services."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name="wishlists"
    )
    name = models.CharField(max_length=120) # e.g., "Diani December Trip"
    description = models.TextField(blank=True, default="")
    planned_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        # Prevent duplicate collection names for the same user
        unique_together = ("user", "name")

    def __str__(self):
        return f"{self.name} ({self.user.email})"


class WishlistItem(models.Model):
    """A specific service (Stay, Ride, or Go) saved inside a Wishlist."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wishlist = models.ForeignKey(
        Wishlist, 
        on_delete=models.CASCADE, 
        related_name="items"
    )
    
    # Generic relation to StayService, RideService, or GoService
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField() # Assuming your service PKs are UUIDs (change to PositiveIntegerField if int)
    service = GenericForeignKey("content_type", "object_id")
    
    note = models.CharField(max_length=255, blank=True, default="") # e.g., "Check if breakfast is included"
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-added_at"]
        # Prevent adding the exact same service twice to the same collection
        unique_together = ("wishlist", "content_type", "object_id")

    def __str__(self):
        return f"{self.service} in {self.wishlist.name}"
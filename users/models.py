import uuid
from django.db import models
from django.contrib.auth.models import User


import uuid
from django.db import models
from django.contrib.auth.models import User


def profile_picture_upload_path(instance, filename):
    """Generates a clean unique path for uploaded profile avatars."""
    ext = filename.split('.')[-1]
    filename = f"{uuid.uuid4().hex}.{ext}"
    return f"profiles/avatars/{instance.user.username}/{filename}"


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    firebase_uid = models.CharField(max_length=128, unique=True, db_index=True)

    # Push Notifications
    fcm_token = models.CharField(max_length=255, blank=True, null=True)
    
    # Role Capability Flags
    is_client = models.BooleanField(default=True)
    is_provider = models.BooleanField(default=False)
    
    # Personal Identity
    first_name = models.CharField(max_length=50, blank=True)
    last_name = models.CharField(max_length=50, blank=True)
    
    # 🚀 Enforces unique phone numbers across all accounts (null=True allows initial creation before onboarding)
    phone_number = models.CharField(max_length=20, unique=True, blank=True, null=True)
    country = models.CharField(max_length=100, blank=True)
    
    # Profile Picture Handling (File upload + Fallback URL support)
    profile_picture = models.ImageField(upload_to=profile_picture_upload_path, blank=True, null=True)
    profile_picture_url = models.URLField(max_length=500, blank=True, null=True)
    bio = models.TextField(blank=True)
    
    # Onboarding Progress & Audit Timestamps
    is_profile_complete = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def profile_image_url(self) -> str | None:
        """
        Calculated property matching the frontend key 'profile_image_url'.
        Prefers the uploaded image file URL, falling back to external profile_picture_url.
        """
        if self.profile_picture:
            return self.profile_picture.url
        return self.profile_picture_url

    @property
    def is_provider_approved(self) -> bool:
        if hasattr(self, 'provider_profile'):
            return self.provider_profile.status == "ACTIVE"
        return False

    def __str__(self):
        roles = []
        if self.is_client:
            roles.append("Client")
        if self.is_provider:
            roles.append("Provider")
        role_str = "/".join(roles) if roles else "No-Role"
        return f"{self.user.email} [{self.first_name} {self.last_name}] ({role_str})"

# --- PROVIDER DOMAIN MODELS ---

class ProviderStatus(models.TextChoices):
    UNVERIFIED = 'UNVERIFIED', 'Unverified'
    PENDING_REVIEW = 'PENDING_REVIEW', 'Pending Review'
    ACTIVE = 'ACTIVE', 'Active'
    REJECTED = 'REJECTED', 'Rejected'
    SUSPENDED = 'SUSPENDED', 'Suspended'


class ServiceCategory(models.TextChoices):
    TOUR_GUIDE = 'TOUR_GUIDE', 'Tour Guide & Experiences'
    ACCOMMODATION = 'ACCOMMODATION', 'Accommodation & Stays'
    TRANSPORT = 'TRANSPORT', 'Car Rental & Transport'
    EXCURSION = 'EXCURSION', 'Activities & Excursions'
    OTHER = 'OTHER', 'Other Services'


class ProviderProfile(models.Model):
    """
    Public and operational entity for service providers.
    1:1 relationship with UserProfile.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user_profile = models.OneToOneField(
        UserProfile, 
        on_delete=models.CASCADE, 
        related_name='provider_profile'
    )
    
    # Public Branding & Display
    business_name = models.CharField(max_length=150)
    tagline = models.CharField(max_length=255, blank=True)
    bio = models.TextField(blank=True, help_text="Public description of services offered.")
    category = models.CharField(
        max_length=30, 
        choices=ServiceCategory.choices, 
        default=ServiceCategory.TOUR_GUIDE
    )
    
    # Media Resources
    logo_url = models.URLField(max_length=500, blank=True, null=True)
    cover_image_url = models.URLField(max_length=500, blank=True, null=True)
    
    # Operational Contact Information
    official_email = models.EmailField()
    support_phone = models.CharField(max_length=20)
    website_url = models.URLField(blank=True, null=True)
    
    # Physical Location
    physical_address = models.CharField(max_length=255)
    city_county = models.CharField(max_length=100, help_text="e.g. Nairobi, Mombasa, Eldoret")
    country = models.CharField(max_length=100, default='Kenya')
    
    # State Machine & Admin Review
    status = models.CharField(
        max_length=20, 
        choices=ProviderStatus.choices, 
        default=ProviderStatus.UNVERIFIED,
        db_index=True
    )
    admin_rejection_reason = models.TextField(blank=True, null=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Operational & Broadcast States
    is_online = models.BooleanField(
        default=False, 
        db_index=True, 
        help_text="Determines if the driver is active and broadcasting live location."
    )
    is_busy = models.BooleanField(
        default=False, 
        help_text="True if driver is currently on an active trip."
    )
    
    # Last known static coordinates (fallback/audit)
    last_latitude = models.FloatField(null=True, blank=True)
    last_longitude = models.FloatField(null=True, blank=True)
    last_location_update = models.DateTimeField(null=True, blank=True)

    organization = models.ForeignKey(
    'self',
    on_delete=models.SET_NULL,
    null=True,
    blank=True,
    related_name='members',
    help_text="Parent provider/organization this account belongs to."
    )

    def __str__(self):
        return f"{self.business_name} [{self.status}]"


class DocumentType(models.TextChoices):
    NATIONAL_ID_FRONT = 'NATIONAL_ID_FRONT', 'National ID (Front) / Passport'
    NATIONAL_ID_BACK = 'NATIONAL_ID_BACK', 'National ID (Back)'
    KRA_PIN_CERT = 'KRA_PIN_CERT', 'KRA PIN Certificate'
    BUSINESS_PERMIT = 'BUSINESS_PERMIT', 'Business Registration / Permit'
    CERTIFICATE_OF_INCORPORATION = 'CERTIFICATE_OF_INCORPORATION', 'Certificate of Incorporation'

class BusinessType(models.TextChoices):
    INDIVIDUAL = 'INDIVIDUAL', 'Individual / Sole Proprietor'
    REGISTERED_COMPANY = 'REGISTERED_COMPANY', 'Registered Company (LLC / Partnership)'
    INSTITUTION = 'INSTITUTION', 'Institution / NGO / School / Religious'
    
class ProviderKYC(models.Model):
    """
    Confidential KYC and legal details (Restricted access).
    """
    provider = models.OneToOneField(
        ProviderProfile, 
        on_delete=models.CASCADE, 
        related_name='kyc_data'
    )
    business_type = models.CharField(
        max_length=30, 
        choices=BusinessType.choices, 
        default=BusinessType.INDIVIDUAL
    )
    
    id_or_passport_number = models.CharField(max_length=50)
    kra_pin = models.CharField(max_length=30, help_text="Tax identification number")
    
    business_registration_number = models.CharField(
        max_length=50, 
        blank=True, 
        null=True,
        help_text="Required for registered companies"
    )
    institution_registration_number = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        help_text="Required for institutions"
    )
    institution_type = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        help_text="Category/type of institution"
    )
    
    submitted_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"KYC for {self.provider.business_name}"

import uuid
from django.db import models


class KYCDocumentStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class KYCDocument(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kyc = models.ForeignKey(
        ProviderKYC, 
        on_delete=models.CASCADE, 
        related_name='documents'
    )
    document_type = models.CharField(max_length=30, choices=DocumentType.choices)
    file_url = models.URLField(max_length=500, help_text="Firebase Storage direct URL")
    
    # 1. Connected to KYCDocumentStatus
    status = models.CharField(
        max_length=20,
        choices=KYCDocumentStatus.choices,
        default=KYCDocumentStatus.PENDING,
    )
    
    # 2. Text/Char field clean default for Django strings
    rejection_note = models.TextField(blank=True, default="")
    
    # 3. Fixed upload timestamp vs update timestamp
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('kyc', 'document_type')
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.get_document_type_display()} - {self.kyc.provider.business_name}"
        

# ------------------------------------------------------------------
# Models
# ------------------------------------------------------------------
class PayoutType(models.TextChoices):
    MPESA_PHONE = 'MPESA_PHONE', 'M-Pesa Registered Number'
    MPESA_TILL = 'MPESA_TILL', 'M-Pesa Buy Goods Till'
    MPESA_PAYBILL = 'MPESA_PAYBILL', 'M-Pesa Paybill'
    BANK_ACCOUNT = 'BANK_ACCOUNT', 'Bank Account'


class ProviderPayoutMethod(models.Model):
    provider = models.ForeignKey(
        ProviderProfile, 
        on_delete=models.CASCADE, 
        related_name='payout_methods'
    )
    payout_type = models.CharField(max_length=20, choices=PayoutType.choices)
    account_name = models.CharField(max_length=150, help_text="Name registered on M-Pesa or Bank")
    
    phone_or_till_number = models.CharField(max_length=30, blank=True, null=True)
    paybill_account_number = models.CharField(max_length=50, blank=True, null=True)
    
    bank_name = models.CharField(max_length=100, blank=True, null=True)
    bank_branch = models.CharField(max_length=100, blank=True, null=True)
    bank_code = models.CharField(max_length=50, blank=True, null=True, help_text="Paystack bank code or 'MPESA'")
    account_number = models.CharField(max_length=50, blank=True, null=True)
    
    # Paystack Transfer Recipient Code (e.g. RCP_1a2b3c4d5e)
    paystack_recipient_code = models.CharField(max_length=100, blank=True, null=True, unique=True)
    
    is_primary = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.payout_type} ({self.account_name}) - {self.provider.business_name}"





from django.conf import settings

class VerificationDocumentType(models.TextChoices):
    NATIONAL_ID = 'NATIONAL_ID', 'National ID'
    PASSPORT = 'PASSPORT', 'Passport'
    ALIEN_ID = 'ALIEN_ID', 'Alien/Refugee ID'


class VerificationStatus(models.TextChoices):
    NOT_SUBMITTED = 'NOT_SUBMITTED', 'Not Submitted'
    PENDING = 'PENDING', 'Pending Approval'
    APPROVED = 'APPROVED', 'Approved'
    REJECTED = 'REJECTED', 'Rejected'


class UserVerification(models.Model):
    user_profile = models.OneToOneField(
        'UserProfile',
        on_delete=models.CASCADE,
        related_name='verification'
    )
    document_type = models.CharField(
        max_length=20,
        choices=VerificationDocumentType.choices,
        default=VerificationDocumentType.NATIONAL_ID
    )
    id_number = models.CharField(max_length=100)
    
    # Document Upload Files
    id_front = models.ImageField(upload_to='verifications/ids/')
    id_back = models.ImageField(upload_to='verifications/ids/', blank=True, null=True)
    selfie = models.ImageField(upload_to='verifications/selfies/')
    
    # Review & Approval Audit
    status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True
    )
    rejection_reason = models.TextField(blank=True, null=True)
    reviewed_at = models.DateTimeField(blank=True, null=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='reviewed_verifications'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Verification for {self.user_profile.user.email} [{self.status}]"


import uuid
from django.db import models
from django.contrib.auth.models import User


class RelationshipType(models.TextChoices):
    SPOUSE = "SPOUSE", "Spouse / Partner"
    PARENT = "PARENT", "Parent / Guardian"
    CHILD = "CHILD", "Child"
    SIBLING = "SIBLING", "Sibling"
    FRIEND = "FRIEND", "Friend"
    OTHER = "OTHER", "Other"


class EmergencyContact(models.Model):
    """
    Emergency contacts designated by a user to be alerted during safety incidents on trips/stays.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user_profile = models.ForeignKey(
        'users.UserProfile',
        on_delete=models.CASCADE,
        related_name='emergency_contacts'
    )

    full_name = models.CharField(max_length=100)
    relationship = models.CharField(
        max_length=20,
        choices=RelationshipType.choices,
        default=RelationshipType.OTHER
    )
    phone_number = models.CharField(max_length=20)
    email = models.EmailField(blank=True, null=True)
    is_primary = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_primary', '-created_at']

    def save(self, *args, **kwargs):
        # If set as primary, unmark previous primary contacts for this user
        if self.is_primary:
            EmergencyContact.objects.filter(
                user_profile=self.user_profile,
                is_primary=True
            ).exclude(pk=self.pk).update(is_primary=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.full_name} ({self.get_relationship_display()}) - {self.user_profile.user.email}"
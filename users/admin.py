from django.contrib import admin

# Register your models here.
from django.contrib import admin
from django.utils import timezone
from .models import ProviderProfile, ProviderKYC, KYCDocument, ProviderPayoutMethod, ProviderStatus

class KYCDocumentInline(admin.TabularInline):
    model = KYCDocument
    extra = 0
    readonly_fields = ['uploaded_at']

class ProviderPayoutInline(admin.TabularInline):
    model = ProviderPayoutMethod
    extra = 0

class ProviderKYCOnline(admin.StackedInline):
    model = ProviderKYC
    extra = 0

@admin.register(ProviderProfile)
class ProviderProfileAdmin(admin.ModelAdmin):
    list_display = ['business_name', 'category', 'status', 'city_county', 'created_at']
    list_filter = ['status', 'category', 'country']
    search_fields = ['business_name', 'official_email', 'support_phone']
    inlines = [ProviderKYCOnline, ProviderPayoutInline]
    actions = ['approve_providers', 'reject_providers']

    @admin.action(description="Approve selected providers")
    def approve_providers(self, request, queryset):
        count = queryset.update(
            status=ProviderStatus.ACTIVE, 
            verified_at=timezone.now(),
            admin_rejection_reason=None
        )
        # Also sync capability flag on UserProfile
        for provider in queryset:
            provider.user_profile.is_provider_approved = True
            provider.user_profile.save()
            
        self.message_user(request, f"{count} provider(s) were successfully approved and activated.")

    @admin.action(description="Reject selected providers")
    def reject_providers(self, request, queryset):
        queryset.update(status=ProviderStatus.REJECTED)
        for provider in queryset:
            provider.user_profile.is_provider_approved = False
            provider.user_profile.save()
            
        self.message_user(request, f"{count} provider(s) were marked as REJECTED.")







from django.contrib import admin
from django.utils import timezone
from .models import UserVerification, VerificationStatus

@admin.register(UserVerification)
class UserVerificationAdmin(admin.ModelAdmin):
    list_display = ('user_profile', 'document_type', 'id_number', 'status', 'created_at', 'reviewed_at')
    list_filter = ('status', 'document_type')
    search_fields = ('user_profile__user__email', 'id_number', 'user_profile__first_name', 'user_profile__last_name')
    readonly_fields = ('created_at', 'updated_at')
    
    actions = ['approve_verifications', 'reject_verifications']

    @admin.action(description="Approve selected identity verifications")
    def approve_verifications(self, request, queryset):
        updated = queryset.update(
            status=VerificationStatus.APPROVED,
            rejection_reason=None,
            reviewed_at=timezone.now(),
            reviewed_by=request.user
        )
        self.message_user(request, f"{updated} user verifications successfully approved.")

    @admin.action(description="Reject selected identity verifications")
    def reject_verifications(self, request, queryset):
        updated = queryset.update(
            status=VerificationStatus.REJECTED,
            reviewed_at=timezone.now(),
            reviewed_by=request.user
        )
        self.message_user(request, f"{updated} user verifications set to rejected.")
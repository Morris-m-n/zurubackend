from django.urls import path
from .views import (
    UserProfileView,
    CompleteOnboardingView,
    ProviderProfileSetupView,
    SubmitKYCView,
    KYCDocumentUploadView,
    VerificationStatusView,
    SubmitVerificationView,
    EmergencyContactListCreateView,
    EmergencyContactDetailView,
)
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include

urlpatterns = [
    # --- USER AUTH & ONBOARDING ROUTES ---
    # GET /api/users/me/
    path('me/', UserProfileView.as_view(), name='user_profile'),
    
    # POST /api/users/onboarding/
    path('onboarding/', CompleteOnboardingView.as_view(), name='complete_onboarding'),

    # --- PROVIDER SETUP & PROFILE ROUTES ---
    # GET / POST /api/users/profile/  OR  /api/v1/provider/profile/
    path('profile/', ProviderProfileSetupView.as_view(), name='provider_profile'),
    
    # POST /api/users/kyc/  (Saves KYC data via ProviderProfileSetupView POST)
    path('kyc/', ProviderProfileSetupView.as_view(), name='provider_kyc_setup'),

    # POST /api/users/payout-methods/ (Saves payout methods via ProviderProfileSetupView POST)
    path('payout-methods/', ProviderProfileSetupView.as_view(), name='provider_payout_methods'),

    # --- KYC SUBMISSION & UPLOAD ROUTES --- AND FETCH
    # POST /api/users/submit/ (Submit KYC details and trigger PENDING_REVIEW state transition)
    path('kyc/me/', SubmitKYCView.as_view(), name='provider_kyc'),

    # POST /api/users/upload/ OR /api/v1/provider/kyc/upload-document/
    path('upload/', KYCDocumentUploadView.as_view(), name='kyc_upload'),

    path('verification/status/', VerificationStatusView.as_view(), name='verification-status'),
    path('verification/submit/', SubmitVerificationView.as_view(), name='verification-submit'),

    path('emergency-contacts/', EmergencyContactListCreateView.as_view(), name='emergency-contact-list'),
    path('emergency-contacts/<uuid:contact_id>/', EmergencyContactDetailView.as_view(), name='emergency-contact-detail')
]

# 🚀 REQUIRED to serve uploaded media files locally in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
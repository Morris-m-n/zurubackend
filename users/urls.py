from django.urls import path
from .views import (
    UserProfileView,
    CompleteOnboardingView,
    ProviderProfileSetupView,
    SubmitKYCView,
    KYCDocumentUploadView,
)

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

    # --- KYC SUBMISSION & UPLOAD ROUTES ---
    # POST /api/users/submit/ (Submit KYC details and trigger PENDING_REVIEW state transition)
    path('submit/', SubmitKYCView.as_view(), name='kyc_submit'),

    # POST /api/users/upload/ OR /api/v1/provider/kyc/upload-document/
    path('upload/', KYCDocumentUploadView.as_view(), name='kyc_upload'),
]

# # from django.urls import path
# # from .views import UserProfileView, CompleteOnboardingView

# # urlpatterns = [
# #     # GET: Check current user profile & role status
# #     path('me/', UserProfileView.as_view(), name='user_profile'),
    
# #     # POST: Submit onboarding details & set role (CLIENT / PROVIDER)
# #     path('onboarding/', CompleteOnboardingView.as_view(), name='complete_onboarding'),
# # ]


# from django.urls import path
# from .views import (
#     UserProfileView,
#     CompleteOnboardingView,
#     ProviderProfileSetupView,
#     SubmitKYCView,
#     KYCDocumentUploadView
# )

# urlpatterns = [
#     # --- USER ROUTES ---
#     # GET /api/users/me/
#     path('me/', UserProfileView.as_view(), name='user_profile'),
    
#     # POST /api/users/onboarding/
#     path('onboarding/', CompleteOnboardingView.as_view(), name='complete_onboarding'),

#     # --- PROVIDER ROUTES ---
#     # GET & POST /api/providers/profile/
#     path('profile/', ProviderProfileSetupView.as_view(), name='provider_profile_setup'),
    
#     # POST /api/providers/kyc/
#     path('kyc/', ProviderProfileSetupView.as_view(), name='provider_kyc_submit'),
    
#     # POST /api/providers/payout-methods/
#     path('payout-methods/', ProviderProfileSetupView.as_view(), name='provider_payout_add'),

#     path('submit/', SubmitKYCView.as_view(), name='kyc-submit'),
#     path('upload/', KYCDocumentUploadView.as_view(), name='kyc-upload')
# ]
from django.urls import path
from .views import ProviderMeDetailsView, ProviderImageUploadView, SendProviderInviteView, SearchApprovedProvidersView

urlpatterns = [
    path('me/details/', ProviderMeDetailsView.as_view(), name='provider-me-details'),
    path("upload-images/", ProviderImageUploadView.as_view(), name="provider-upload-images"),

    path("search/", SearchApprovedProvidersView.as_view(), name="search-providers"),
    path("invite/", SendProviderInviteView.as_view(), name="invite-provider"),
]
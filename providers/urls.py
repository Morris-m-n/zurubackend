from django.urls import path
from .views import ProviderMeDetailsView, ProviderImageUploadView

urlpatterns = [
    path('me/details/', ProviderMeDetailsView.as_view(), name='provider-me-details'),
    path("upload-images/", ProviderImageUploadView.as_view(), name="provider-upload-images"),
]
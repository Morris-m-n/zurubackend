from django.urls import path
from .views import ProviderMeDetailsView

urlpatterns = [
    path('me/details/', ProviderMeDetailsView.as_view(), name='provider-me-details'),
]
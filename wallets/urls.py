from django.urls import path
from .views import ProviderWalletDashboardView

app_name = 'wallets'

urlpatterns = [
    path('dashboard/', ProviderWalletDashboardView.as_view(), name='provider-wallet-dashboard'),
]
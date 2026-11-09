from django.urls import path
from .views import ProviderWalletDashboardView, PaystackBankListView, RequestWithdrawalView

app_name = 'wallets'

urlpatterns = [
    path('dashboard/', ProviderWalletDashboardView.as_view(), name='provider-wallet-dashboard'),
    path('payouts/banks/', PaystackBankListView.as_view(), name='paystack-bank-list'),
    path('wallet/withdraw/', RequestWithdrawalView.as_view(), name='wallet-withdraw'),
]
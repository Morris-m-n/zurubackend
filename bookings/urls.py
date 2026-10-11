from django.urls import path
from .views import paystack_webhook_view, CreateBookingAndPayView

urlpatterns = [
    path('create/', CreateBookingAndPayView.as_view(), name='booking-create-pay'),
    path('api/v1/payments/paystack/webhook/', paystack_webhook_view, name='paystack-webhook'),
]
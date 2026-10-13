from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from .views import CreateBookingAndPayView, PaystackWebhookView, paystack_callback_redirect, BookingDetailByRefView

urlpatterns = [
    # Full URL: POST /api/bookings/create/
    path('create/', CreateBookingAndPayView.as_view(), name='booking-create-pay'),

    # Full URL: POST /api/bookings/paystack/webhook/
    path('paystack/webhook/', csrf_exempt(PaystackWebhookView.as_view()), name='paystack-webhook'),

    path('paystack_callback_redirect/', paystack_callback_redirect, name='paystack_callback_redirect'),

    path("<str:reference_code>/", BookingDetailByRefView.as_view(), name="booking-detail"),
]
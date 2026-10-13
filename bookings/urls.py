# bookings/urls.py
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from .views import (
    EstimateRideFareView,
    EstimateStayPriceView,
    EstimateGoPriceView,
    CreateBookingAndPayView,
    PaystackWebhookView,
    paystack_callback_redirect,
    BookingDetailByRefView,
    UserBookingsListView,
)

app_name = 'bookings'

urlpatterns = [
    # 1. Estimation Endpoints (Must be exact string matching)
    path('estimate-fare/ride/', EstimateRideFareView.as_view(), name='estimate-ride-fare'),
    path('estimate-price/stay/', EstimateStayPriceView.as_view(), name='estimate-stay-price'),
    path('estimate-price/go/', EstimateGoPriceView.as_view(), name='estimate-go-price'),

    # 2. Transaction & User Bookings List Endpoints
    path('', UserBookingsListView.as_view(), name='user-bookings-list'), # 🌟 GET /api/bookings/
    path('create/', CreateBookingAndPayView.as_view(), name='booking-create-pay'),
    path('paystack/webhook/', csrf_exempt(PaystackWebhookView.as_view()), name='paystack-webhook'),
    path('paystack_callback_redirect/', paystack_callback_redirect, name='paystack_callback_redirect'),

    # 3. Dynamic Detail Endpoint
    path('detail/<str:reference_code>/', BookingDetailByRefView.as_view(), name='booking-detail'),
]
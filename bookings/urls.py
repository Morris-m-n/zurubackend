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
    OrganizationBookingsListView,
    # AcceptBookingLegView,
    StartTripLegView,
    CompleteTripLegView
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

   # 3. Provider & Dispatch Operations Endpoints
    path('provider/', OrganizationBookingsListView.as_view(), name='provider-bookings-list'), # GET /api/bookings/provider/ (or /api/provider/bookings/ depending on main urls.py)
    # path('legs/<uuid:leg_id>/accept/', AcceptBookingLegView.as_view(), name='accept-booking-leg'), # POST /api/bookings/legs/<leg_id>/accept/

    path('provider/legs/<uuid:leg_id>/start/', StartTripLegView.as_view(), name='start-trip-leg'),
    path("provider/legs/<uuid:leg_id>/complete/", CompleteTripLegView.as_view(), name="complete-trip-leg"),

    # 3. Dynamic Detail Endpoint
    path('detail/<str:reference_code>/', BookingDetailByRefView.as_view(), name='booking-detail'),
]
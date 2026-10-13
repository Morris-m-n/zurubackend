import hmac
import hashlib
import json
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.shortcuts import get_object_or_404

from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

from .models import Booking
from services.models import RideService, StayService, GoService
from .serializers import CreateBookingSerializer, BookingDetailSerializer
from .paystack import PaystackPaymentService

# Import Modular Price Calculators
from .services.calculators.ride_calculator import RidePriceCalculator
from .services.calculators.stay_calculator import StayPriceCalculator
from .services.calculators.go_calculator import GoPriceCalculator


# Services must be in this state to be quoted/booked.
APPROVED_STATUS = "APPROVED"


# ==============================================================================
# 1. FARE & PRICE ESTIMATION API VIEWS
# ==============================================================================

from django.shortcuts import get_object_or_404
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

from services.models import RideService
from .services.calculators.ride_calculator import RidePriceCalculator, GoogleRoutingService


class EstimateRideFareView(APIView):
    """
    POST /api/bookings/ride/
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        service_id = request.data.get("service_id")
        if not service_id:
            return Response({"error": "service_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        ride_service = get_object_or_404(RideService, id=service_id, status=APPROVED_STATUS)

        # 1. Extract coordinates if supplied by frontend map picker
        origin_lat = request.data.get("origin_lat")
        origin_lng = request.data.get("origin_lng")
        dest_lat = request.data.get("destination_lat")
        dest_lng = request.data.get("destination_lng")

        distance_km = request.data.get("distance_km")
        duration_minutes = request.data.get("duration_minutes")

        # 🌟 Print coordinates to terminal
        print("\n================ [ROUTE LOCATION LOG] ================")
        print(f"  📍 Pickup (Origin)     : Lat = {origin_lat}, Lng = {origin_lng}")
        print(f"  🏁 Drop-off (Dest)     : Lat = {dest_lat}, Lng = {dest_lng}")
        print(f"  📏 Input Distance      : {distance_km} km")
        print(f"  ⏱️ Input Duration      : {duration_minutes} mins")
        print("=====================================================\n")

        # 2. Server-side resolution via Google Matrix API
        if all(v is not None for v in [origin_lat, origin_lng, dest_lat, dest_lng]):
            try:
                route_data = GoogleRoutingService.get_route_matrix(
                    origin_lat=float(origin_lat),
                    origin_lng=float(origin_lng),
                    dest_lat=float(dest_lat),
                    dest_lng=float(dest_lng)
                )
                distance_km = route_data["distance_km"]
                duration_minutes = route_data["duration_minutes"]
                print(f"[GOOGLE MATRIX SUCCESS] Resolved Distance: {distance_km} km | Duration: {duration_minutes} mins")
            except Exception as exc:
                print(f"[GOOGLE MATRIX ERROR] Falling back to request data: {str(exc)}")

        # 3. Calculate fare
        try:
            calculator = RidePriceCalculator(service=ride_service)
            quote = calculator.calculate_quote(
                distance_km=float(distance_km) if distance_km is not None else None,
                duration_minutes=float(duration_minutes) if duration_minutes is not None else None,
                rental_days=request.data.get("rental_days"),
                rental_hours=request.data.get("rental_hours"),
                surge_multiplier=float(request.data.get("surge_multiplier", 1.0)),
            )
            return Response(quote, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

# class EstimateRideFareView(APIView):
#     """
#     POST /api/bookings/ride/
#     """
#     permission_classes = [permissions.AllowAny]

#     def post(self, request):
#         service_id = request.data.get("service_id")
#         if not service_id:
#             return Response({"error": "service_id is required"}, status=status.HTTP_400_BAD_REQUEST)

#         ride_service = get_object_or_404(RideService, id=service_id, status=APPROVED_STATUS)

#         # 1. Extract coordinates if supplied by frontend map picker
#         origin_lat = request.data.get("origin_lat")
#         origin_lng = request.data.get("origin_lng")
#         dest_lat = request.data.get("destination_lat")
#         dest_lng = request.data.get("destination_lng")

#         distance_km = request.data.get("distance_km")
#         duration_minutes = request.data.get("duration_minutes")

#         # 2. Server-side resolution via Google Matrix API
#         if all(v is not None for v in [origin_lat, origin_lng, dest_lat, dest_lng]):
#             try:
#                 route_data = GoogleRoutingService.get_route_matrix(
#                     origin_lat=float(origin_lat),
#                     origin_lng=float(origin_lng),
#                     dest_lat=float(dest_lat),
#                     dest_lng=float(dest_lng)
#                 )
#                 distance_km = route_data["distance_km"]
#                 duration_minutes = route_data["duration_minutes"]
#             except Exception as exc:
#                 print(f"[GOOGLE MATRIX ERROR] Falling back to request data: {str(exc)}")

#         # 3. Calculate fare
#         try:
#             calculator = RidePriceCalculator(service=ride_service)
#             quote = calculator.calculate_quote(
#                 distance_km=float(distance_km) if distance_km is not None else None,
#                 duration_minutes=float(duration_minutes) if duration_minutes is not None else None,
#                 rental_days=request.data.get("rental_days"),
#                 rental_hours=request.data.get("rental_hours"),
#                 surge_multiplier=float(request.data.get("surge_multiplier", 1.0)),
#             )
#             return Response(quote, status=status.HTTP_200_OK)

#         except Exception as e:
#             return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
            

class EstimateStayPriceView(APIView):
    """
    POST /api/bookings/stay/
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        service_id = request.data.get("service_id")
        if not service_id:
            return Response({"error": "service_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        stay_service = get_object_or_404(StayService, id=service_id, status=APPROVED_STATUS)

        try:
            calculator = StayPriceCalculator(service=stay_service)
            quote = calculator.calculate_quote(
                nights=int(request.data.get("nights", 1)),
                guests=int(request.data.get("guests", 1)),
            )
            return Response(quote, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class EstimateGoPriceView(APIView):
    """
    POST /api/bookings/go/
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        service_id = request.data.get("service_id")
        if not service_id:
            return Response({"error": "service_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        go_service = get_object_or_404(GoService, id=service_id, status=APPROVED_STATUS)

        try:
            calculator = GoPriceCalculator(service=go_service)
            quote = calculator.calculate_quote(
                participants=int(request.data.get("participants", 1)),
            )
            return Response(quote, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ==============================================================================
# 2. BOOKING CREATION & PAYMENT INITIALIZATION ENDPOINT
# ==============================================================================

class CreateBookingAndPayView(APIView):
    """
    API View for creating multi-pillar bookings and initializing Paystack payments.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        serializer = CreateBookingSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        # 1. Persist master Booking & TripLeg records to DB (Status: PENDING)
        booking = serializer.save()
        print(f"[ZURU INFO] Created pending booking {booking.reference_code} for user {request.user.id}")

        try:
            # 2. Call Paystack gateway to initialize transaction
            paystack_data = PaystackPaymentService.initialize_booking_payment(
                booking=booking,
                user_email=request.user.email
            )

            # 3. Update booking record with gateway reference
            booking.paystack_reference = paystack_data['reference']
            booking.save(update_fields=['paystack_reference', 'updated_at'])

            # 4. Respond to client app with checkout URL & session metadata
            return Response({
                "status": "SUCCESS",
                "booking_reference": booking.reference_code,
                "total_amount": booking.total_amount,
                "currency": booking.currency,
                "authorization_url": paystack_data['authorization_url'],
                "access_code": paystack_data['access_code']
            }, status=status.HTTP_201_CREATED)

        except Exception as exc:
            print(f"[ZURU ERROR] Paystack initialization failed for booking {booking.reference_code}: {str(exc)}")
            return Response({
                "status": "ERROR",
                "message": f"Payment initialization failed: {str(exc)}",
                "booking_reference": booking.reference_code
            }, status=status.HTTP_400_BAD_REQUEST)


# ==============================================================================
# 3. PAYSTACK WEBHOOK RECEIVER & ESCROW TRANSITION
# ==============================================================================

@method_decorator(csrf_exempt, name='dispatch')
class PaystackWebhookView(APIView):
    """
    Asynchronous Webhook Receiver for Paystack Payment Event Callbacks.
    Security is strictly enforced via HMAC-SHA512 header verification.
    """
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        paystack_signature = request.headers.get('x-paystack-signature')
        if not paystack_signature:
            print("[ZURU WARNING] Paystack webhook rejection: Missing x-paystack-signature header.")
            return HttpResponseForbidden("Missing signature header")

        secret_key = settings.PAYSTACK_SECRET_KEY.encode('utf-8')
        computed_signature = hmac.new(
            secret_key,
            msg=request.body,
            digestmod=hashlib.sha512
        ).hexdigest()

        if not hmac.compare_digest(computed_signature, paystack_signature):
            print("[ZURU WARNING] Paystack webhook rejection: Invalid HMAC signature detected.")
            return HttpResponseForbidden("Invalid Paystack signature")

        try:
            payload = json.loads(request.body)
        except json.JSONDecodeError:
            print("[ZURU ERROR] Paystack webhook error: Malformed JSON body.")
            return HttpResponseBadRequest("Invalid JSON body")

        event_type = payload.get('event')

        if event_type == 'charge.success':
            data = payload.get('data', {})
            reference = data.get('reference')
            paid_status = data.get('status')
            amount_paid_subunit = data.get('amount') 

            if paid_status == 'success' and reference:
                with transaction.atomic():
                    try:
                        booking = Booking.objects.select_for_update().get(reference_code=reference)

                        if booking.status in [Booking.Status.HELD_IN_ESCROW, Booking.Status.COMPLETED, Booking.Status.RELEASED]:
                            print(f"[ZURU INFO] Webhook idempotency trigger: Booking {reference} already processed.")
                            return HttpResponse(status=200)

                        expected_amount_subunit = int(booking.total_amount * 100)
                        if amount_paid_subunit < expected_amount_subunit:
                            print(f"[ZURU FRAUD ALERT] Underpayment for booking {reference}. Paid: {amount_paid_subunit}, Expected: {expected_amount_subunit}")
                            booking.status = Booking.Status.CANCELLED
                            booking.save(update_fields=['status', 'updated_at'])
                            return HttpResponse(status=200)

                        booking.status = Booking.Status.HELD_IN_ESCROW
                        booking.paid_at = timezone.now()
                        booking.save(update_fields=['status', 'paid_at', 'updated_at'])

                        print(f"[ZURU SUCCESS] Booking {reference} successfully transitioned to HELD_IN_ESCROW.")

                    except Booking.DoesNotExist:
                        print(f"[ZURU ERROR] Webhook processing error: Booking reference {reference} not found in DB.")

        return HttpResponse(status=200)


# ==============================================================================
# 4. REDIRECT & BOOKING DETAIL VIEWS
# ==============================================================================

def paystack_callback_redirect(request):
    """
    Receives Paystack browser redirect, extracts reference, 
    and forces Custom Tab to open zuru:// deep link.
    """
    reference = request.GET.get('trxref') or request.GET.get('reference', '')
    deep_link = f"zuru://checkout/success?reference={reference}"

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1.0" />
        <title>Redirecting to Zuru...</title>
        <meta http-equiv="refresh" content="0;url={deep_link}" />
        <style>
            body {{
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
                display: flex;
                flex-direction: column;
                justify-content: center;
                align-items: center;
                height: 100vh;
                margin: 0;
                background-color: #ffffff;
                color: #111111;
                text-align: center;
            }}
            .card {{
                padding: 24px;
                max-width: 320px;
            }}
            .btn {{
                display: inline-block;
                margin-top: 16px;
                padding: 12px 24px;
                background-color: #000000;
                color: #ffffff;
                text-decoration: none;
                border-radius: 24px;
                font-weight: 600;
                font-size: 14px;
            }}
        </style>
    </head>
    <body>
        <div class="card">
            <h2>Payment Complete</h2>
            <p>Returning to Zuru App...</p>
            <a href="{deep_link}" class="btn">Return to App</a>
        </div>
        <script type="text/javascript">
            window.onload = function() {{
                window.location.href = "{deep_link}";
            }};
        </script>
    </body>
    </html>
    """
    return HttpResponse(html_content)


class BookingDetailByRefView(APIView):
    """
    Retrieves full booking details and polymorphic trip legs by reference_code.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, reference_code, *args, **kwargs):
        booking = get_object_or_404(
            Booking.objects.prefetch_related(
                "legs__content_type",
                "legs__provider",
                "legs__stay_details",
                "legs__ride_details",
                "legs__go_details",
            ),
            reference_code=reference_code,
            customer=request.user,
        )

        serializer = BookingDetailSerializer(booking, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)
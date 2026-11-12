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

import hashlib
import hmac
import json
import traceback
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from services.models import StayService, RideService, GoService

from .models import Booking
from .serializers import CreateBookingSerializer
from .services.calculators.ride_calculator import RidePriceCalculator, GoogleRoutingService
from .services.calculators.stay_calculator import StayPriceCalculator
from .services.calculators.go_calculator import GoPriceCalculator

# ==============================================================================
# 1. PRICE ESTIMATE ENDPOINTS
# ==============================================================================

class EstimateRideFareView(APIView):
    """
    POST /api/bookings/estimate-price/ride/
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

        print("\n================ [ROUTE LOCATION LOG] ================")
        print(f"  Pickup (Origin)  : Lat = {origin_lat}, Lng = {origin_lng}")
        print(f"  Drop-off (Dest)  : Lat = {dest_lat}, Lng = {dest_lng}")
        print(f"  Input Distance   : {distance_km} km")
        print(f"  Input Duration   : {duration_minutes} mins")
        print("=====================================================\n")

        # 2. Server-side resolution via Google Matrix API
        if all(v is not None for v in [origin_lat, origin_lng, dest_lat, dest_lng]):
            try:
                route_data = GoogleRoutingService.get_route_matrix(
                    origin_lat=float(origin_lat),
                    origin_lng=float(origin_lng),
                    dest_lat=float(dest_lat),
                    dest_lng=float(dest_lng),
                )
                distance_km = route_data["distance_km"]
                duration_minutes = route_data["duration_minutes"]
                print(f"[GOOGLE MATRIX SUCCESS] Resolved Distance: {distance_km} km | Duration: {duration_minutes} mins")
            except Exception as exc:
                print(f"[GOOGLE MATRIX ERROR] Falling back to request data: {exc}")

        # 3. Calculate fare
        try:
            calculator = RidePriceCalculator(service=ride_service)
            quote = calculator.calculate_quote(
                distance_km=float(distance_km) if distance_km is not None else None,
                duration_minutes=float(duration_minutes) if duration_minutes is not None else None,
                rental_days=request.data.get("rental_days"),
                rental_hours=request.data.get("rental_hours"),
                # Surge is resolved server-side; matches the booking-creation path.
                surge_multiplier=1.0,
            )
            print(f"[ZURU ESTIMATE] RIDE quote for service {service_id}: {quote}")
            return Response(quote, status=status.HTTP_200_OK)

        except Exception as e:
            print(f"[ZURU ESTIMATE ERROR] RIDE quote failed for service {service_id}: {e}")
            traceback.print_exc()
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class EstimateStayPriceView(APIView):
    """
    POST /api/bookings/estimate-price/stay/
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        service_id = request.data.get("service_id")
        if not service_id:
            return Response({"error": "service_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        stay_service = get_object_or_404(StayService, id=service_id, status=APPROVED_STATUS)

        try:
            nights = int(request.data.get("nights", 1))
            guests = int(request.data.get("guests", 1))
            print(f"[ZURU ESTIMATE] STAY request: service={service_id} nights={nights} guests={guests}")

            calculator = StayPriceCalculator(service=stay_service)
            quote = calculator.calculate_quote(nights=nights, guests=guests)

            print(f"[ZURU ESTIMATE] STAY quote: {quote}")
            return Response(quote, status=status.HTTP_200_OK)

        except Exception as e:
            print(f"[ZURU ESTIMATE ERROR] STAY quote failed for service {service_id}: {e}")
            traceback.print_exc()
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class EstimateGoPriceView(APIView):
    """
    POST /api/bookings/estimate-price/go/
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        service_id = request.data.get("service_id")
        if not service_id:
            return Response({"error": "service_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        go_service = get_object_or_404(GoService, id=service_id, status=APPROVED_STATUS)

        try:
            participants = int(request.data.get("participants", 1))
            print(f"[ZURU ESTIMATE] GO request: service={service_id} participants={participants}")

            calculator = GoPriceCalculator(service=go_service)
            quote = calculator.calculate_quote(participants=participants)

            print(f"[ZURU ESTIMATE] GO quote: {quote}")
            return Response(quote, status=status.HTTP_200_OK)

        except Exception as e:
            print(f"[ZURU ESTIMATE ERROR] GO quote failed for service {service_id}: {e}")
            traceback.print_exc()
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
        print("\n================ [ZURU BOOKING CREATE] ================")
        print(f"[ZURU BOOKING] User: {request.user.id}")
        print(f"[ZURU BOOKING] Incoming payload: {json.dumps(request.data, default=str, indent=2)}")

        serializer = CreateBookingSerializer(data=request.data, context={'request': request})

        # Stage 1: input validation
        if not serializer.is_valid():
            print(f"[ZURU BOOKING] STAGE 1 FAILED (input validation): {serializer.errors}")
            print("=======================================================\n")
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        print("[ZURU BOOKING] STAGE 1 OK: input valid")

        # Stage 2: persist booking and calculate prices
        try:
            booking = serializer.save()
        except Exception as exc:
            # DRF ValidationError carries .detail; anything else is a crash
            detail = getattr(exc, "detail", None)
            if detail is not None:
                print(f"[ZURU BOOKING] STAGE 2 FAILED (pricing/creation): {detail}")
            else:
                print(f"[ZURU BOOKING] STAGE 2 CRASHED: {exc}")
                traceback.print_exc()
            print("=======================================================\n")
            raise

        print(f"[ZURU BOOKING] STAGE 2 OK: {booking.reference_code} total={booking.total_amount} "
              f"commission={booking.platform_commission} payout={booking.provider_payout_total}")
        for leg in booking.legs.all():
            print(f"[ZURU BOOKING]   leg {leg.pillar}: base={leg.unit_base_price} total={leg.leg_total_price}")

        # Stage 3: Paystack initialization
        try:
            paystack_data = PaystackPaymentService.initialize_booking_payment(
                booking=booking,
                user_email=request.user.email,
            )
            print(f"[ZURU BOOKING] STAGE 3 OK: Paystack ref {paystack_data['reference']}")

            booking.paystack_reference = paystack_data['reference']
            booking.save(update_fields=['paystack_reference', 'updated_at'])

            print("=======================================================\n")
            return Response({
                "status": "SUCCESS",
                "booking_reference": booking.reference_code,
                "total_amount": booking.total_amount,
                "currency": booking.currency,
                "authorization_url": paystack_data['authorization_url'],
                "access_code": paystack_data['access_code'],
            }, status=status.HTTP_201_CREATED)

        except Exception as exc:
            print(f"[ZURU BOOKING] STAGE 3 FAILED (Paystack) for {booking.reference_code}: {exc}")
            traceback.print_exc()
            print("=======================================================\n")
            return Response({
                "status": "ERROR",
                "message": f"Payment initialization failed: {str(exc)}",
                "booking_reference": booking.reference_code,
            }, status=status.HTTP_400_BAD_REQUEST)


# ==============================================================================
# 3. PAYSTACK WEBHOOK RECEIVER & ESCROW TRANSITION
# ==============================================================================

import hmac
import hashlib
import json
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseBadRequest
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework import permissions, status
from rest_framework.views import APIView

from .models import Booking
from wallets.models import ProviderWallet, WalletTransaction


import json
import hmac
import hashlib
import logging
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseBadRequest
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from rest_framework import permissions
from rest_framework.views import APIView

from .models import Booking
from wallets.models import (
    ProviderWallet, 
    WalletTransaction, 
    ProviderWithdrawalRequest, 
    PayoutTransactionStatus
)

logger = logging.getLogger(__name__)


@method_decorator(csrf_exempt, name='dispatch')
class PaystackWebhookView(APIView):
    """
    Unified Asynchronous Webhook Receiver for Paystack Events.
    - Handles 'charge.success' -> Credits provider pending escrow.
    - Handles 'transfer.success', 'transfer.failed', 'transfer.reversed' -> Manages payouts and refunds.
    Security enforced via HMAC-SHA512 header verification.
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
            digestmod=hashlib.sha512,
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
        data = payload.get('data', {})
        print(f"[ZURU WEBHOOK] Received event: {event_type}")

        # ====================================================================
        # 1. INBOUND CUSTOMER PAYMENTS (charge.success)
        # ====================================================================
        if event_type == 'charge.success':
            reference = data.get('reference')
            paid_status = data.get('status')
            amount_paid_subunit = data.get('amount')
            currency = data.get('currency')

            print(f"[ZURU WEBHOOK] Charge ref={reference} status={paid_status} amount={amount_paid_subunit} currency={currency}")

            if paid_status == 'success' and reference:
                with transaction.atomic():
                    try:
                        # Lock the booking row for update
                        booking = Booking.objects.select_for_update().get(reference_code=reference)

                        # Check idempotency
                        if booking.status in [
                            Booking.Status.HELD_IN_ESCROW,
                            Booking.Status.COMPLETED,
                            Booking.Status.RELEASED,
                        ]:
                            print(f"[ZURU INFO] Webhook idempotency trigger: Booking {reference} already processed.")
                            return HttpResponse(status=200)

                        expected_amount_subunit = int((booking.total_amount * 100).to_integral_value())
                        expected_currency = getattr(booking, 'currency', 'KES')

                        # Verify currency and null checks
                        if amount_paid_subunit is None or currency != expected_currency:
                            print(f"[ZURU FRAUD ALERT] Bad amount/currency for booking {reference}. "
                                  f"Paid: {amount_paid_subunit} {currency}, Expected: {expected_amount_subunit} {expected_currency}")
                            booking.status = Booking.Status.CANCELLED
                            booking.save(update_fields=['status', 'updated_at'])
                            return HttpResponse(status=200)

                        # Verify underpayment
                        if amount_paid_subunit < expected_amount_subunit:
                            print(f"[ZURU FRAUD ALERT] Underpayment for booking {reference}. "
                                  f"Paid: {amount_paid_subunit}, Expected: {expected_amount_subunit}")
                            booking.status = Booking.Status.CANCELLED
                            booking.save(update_fields=['status', 'updated_at'])
                            return HttpResponse(status=200)

                        # Update Booking Status to Escrow
                        booking.status = Booking.Status.HELD_IN_ESCROW
                        booking.paid_at = timezone.now()
                        booking.save(update_fields=['status', 'paid_at', 'updated_at'])

                        # Process Multi-Pillar Provider Escrow Balances
                        for leg in booking.legs.select_related('provider').all():
                            provider = leg.provider
                            if not provider:
                                print(f"[ZURU WARNING] Leg {leg.id} on booking {reference} has no assigned provider.")
                                continue

                            wallet, _ = ProviderWallet.objects.select_for_update().get_or_create(
                                provider=provider,
                                defaults={'currency': booking.currency}
                            )

                            leg_gross = leg.leg_total_price
                            leg_fee = getattr(leg, 'platform_commission', Decimal('0.00'))
                            leg_net_payout = getattr(leg, 'provider_payout', leg_gross - leg_fee)

                            # Create pending escrow ledger record
                            WalletTransaction.objects.create(
                                wallet=wallet,
                                booking_leg=leg,
                                transaction_type=WalletTransaction.TransactionType.ESCROW_CREDIT,
                                status=WalletTransaction.Status.PENDING,
                                gross_amount=leg_gross,
                                platform_fee=leg_fee,
                                amount=leg_net_payout,
                                reference=f"ESC-{booking.reference_code}-{leg.id.hex[:6]}",
                                description=f"Escrow hold for {leg.pillar} leg on booking #{booking.reference_code}"
                            )

                            # Credit pending balance
                            wallet.pending_balance += leg_net_payout
                            wallet.save(update_fields=['pending_balance', 'updated_at'])
                            
                            print(f"[ZURU WALLET] Credited {leg_net_payout} {wallet.currency} to pending balance of {provider}")

                        print(f"[ZURU SUCCESS] Booking {reference} successfully transitioned to HELD_IN_ESCROW and wallets updated.")

                    except Booking.DoesNotExist:
                        print(f"[ZURU ERROR] Webhook processing error: Booking reference {reference} not found in DB.")

        # ====================================================================
        # 2. OUTBOUND PROVIDER PAYOUT TRANSFERS
        # ====================================================================
        elif event_type in ['transfer.success', 'transfer.failed', 'transfer.reversed']:
            reference = data.get('reference')
            print(f"[ZURU PAYOUT WEBHOOK] Event: {event_type} | Ref: {reference}")

            if reference:
                withdrawal = ProviderWithdrawalRequest.objects.filter(transfer_reference=reference).first()
                if not withdrawal:
                    print(f"[ZURU PAYOUT WARNING] No withdrawal request found for reference: {reference}")
                    return HttpResponse(status=200)

                with transaction.atomic():
                    if event_type == 'transfer.success':
                        if withdrawal.status != PayoutTransactionStatus.SUCCESS:
                            withdrawal.status = PayoutTransactionStatus.SUCCESS
                            withdrawal.save(update_fields=['status', 'updated_at'])
                            print(f"[ZURU PAYOUT SUCCESS] Withdrawal {reference} confirmed SUCCESS by Paystack.")

                    elif event_type in ['transfer.failed', 'transfer.reversed']:
                        if withdrawal.status != PayoutTransactionStatus.FAILED:
                            failure_reason = data.get('reason') or f"Paystack transfer marked as {event_type}"
                            withdrawal.status = PayoutTransactionStatus.FAILED
                            withdrawal.failure_reason = failure_reason
                            withdrawal.save(update_fields=['status', 'failure_reason', 'updated_at'])

                            # Refund deducted amount back to available_balance atomically
                            wallet = ProviderWallet.objects.select_for_update().get(id=withdrawal.wallet.id)
                            wallet.available_balance += withdrawal.amount
                            wallet.save(update_fields=['available_balance', 'updated_at'])
                            
                            print(f"[ZURU PAYOUT REFUND] Withdrawal {reference} {event_type}. Refunded {withdrawal.amount} to wallet ID {wallet.id}.")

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



from django.utils import timezone
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

from .models import Booking
from .serializers import BookingDetailSerializer


class UserBookingsListView(APIView):
    """
    GET /api/bookings/
    Query Params:
      - status_filter: 'upcoming' | 'past' | 'all' (default: 'all')
      
    Retrieves all bookings for the authenticated customer with full pre-fetching.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        status_filter = request.query_params.get("status", "all").lower()

        # Pre-fetch all polymorphic relations to prevent N+1 queries
        queryset = Booking.objects.filter(customer=request.user).prefetch_related(
            "legs__content_type",
            "legs__provider",
            "legs__stay_details",
            "legs__ride_details",
            "legs__go_details",
        )

        # Active status choices representing valid/paid or pending bookings
        active_statuses = [
            Booking.Status.PENDING,
            Booking.Status.HELD_IN_ESCROW,
            Booking.Status.COMPLETED,
        ]

        if status_filter == "upcoming":
            # Bookings that are not cancelled/refunded and were created or paid recently/in future
            queryset = queryset.filter(
                status__in=[Booking.Status.PENDING, Booking.Status.HELD_IN_ESCROW]
            )
        elif status_filter == "past":
            # Bookings completed, released, or cancelled
            queryset = queryset.filter(
                status__in=[
                    Booking.Status.COMPLETED,
                    Booking.Status.RELEASED,
                    Booking.Status.CANCELLED,
                    Booking.Status.REFUNDED,
                ]
            )

        # Paginate or serialize directly
        serializer = BookingDetailSerializer(queryset, many=True, context={"request": request})
        
        return Response({
            "count": queryset.count(),
            "filter": status_filter,
            "bookings": serializer.data
        }, status=status.HTTP_200_OK)










import logging
from django.db.models import Q
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

from .models import Booking
from .serializers import ProviderBookingListSerializer

logger = logging.getLogger(__name__)


class OrganizationBookingsListView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def _get_provider_profile(self, user):
        if hasattr(user, "profile") and hasattr(user.profile, "provider_profile"):
            return user.profile.provider_profile
        return None

    def get(self, request, *args, **kwargs):
        provider_profile = self._get_provider_profile(request.user)
        if not provider_profile:
            return Response(
                {"detail": "User is not registered as a service provider."},
                status=status.HTTP_403_FORBIDDEN,
            )

        effective_org = provider_profile.organization or provider_profile
        is_member = provider_profile.organization is not None

        if is_member:
            legs_filter = (
                Q(legs__provider=provider_profile) | 
                Q(legs__provider=effective_org)
            )
        else:
            legs_filter = Q(legs__provider=effective_org)

        queryset = (
            Booking.objects.filter(legs_filter)
            .distinct()
            .prefetch_related(
                "legs__content_type",
                "legs__provider",
                "legs__stay_details",
                "legs__ride_details",
                "legs__go_details",
                "customer__profile",
            )
        )

        status_filter = request.query_params.get("status", "all").lower()
        if status_filter == "upcoming":
            queryset = queryset.filter(
                status__in=[Booking.Status.PENDING, Booking.Status.HELD_IN_ESCROW]
            )
        elif status_filter == "past":
            queryset = queryset.filter(
                status__in=[
                    Booking.Status.COMPLETED,
                    Booking.Status.RELEASED,
                    Booking.Status.CANCELLED,
                    Booking.Status.REFUNDED,
                ]
            )

        serializer = ProviderBookingListSerializer(
            queryset, many=True, context={"request": request}
        )

        response_data = {
            "count": queryset.count(),
            "filter": status_filter,
            "bookings": serializer.data,
        }

        # Log payload for inspection
        logger.info(f"[PROVIDER BOOKINGS FETCH] User: {request.user.email} | Count: {queryset.count()}")
        logger.debug(f"[PROVIDER BOOKINGS PAYLOAD] {response_data}")

        return Response(response_data, status=status.HTTP_200_OK)
        
# import logging
# from django.shortcuts import get_object_or_404
# from rest_framework import status, permissions
# from rest_framework.views import APIView
# from rest_framework.response import Response

# from .models import TripLeg

# logger = logging.getLogger(__name__)


# class AcceptBookingLegView(APIView):
#     """
#     POST /api/provider/legs/{leg_id}/accept/
#     Enforces driver delegation guardrails and sets leg.status to ACCEPTED.
#     """
#     permission_classes = [permissions.IsAuthenticated]

#     def post(self, request, leg_id, *args, **kwargs):
#         user_profile = getattr(request.user, "profile", None)
#         if not user_profile or not hasattr(user_profile, "provider_profile"):
#             return Response(
#                 {"detail": "User is not a registered provider."},
#                 status=status.HTTP_403_FORBIDDEN,
#             )

#         current_provider = user_profile.provider_profile
#         leg = get_object_or_404(
#             TripLeg.objects.select_related("provider", "provider__organization"), 
#             id=leg_id
#         )

#         # 1. Delegated Driver Guardrail check
#         if leg.pillar == TripLeg.Pillar.RIDE and hasattr(leg, "ride_details") and leg.ride_details:
#             service_instance = leg.service
#             assigned_driver = getattr(service_instance, "assigned_driver", None)
            
#             if assigned_driver and assigned_driver.id != current_provider.id:
#                 return Response(
#                     {
#                         "detail": f"Only the delegated driver ({assigned_driver.business_name}) can accept this trip."
#                     },
#                     status=status.HTTP_403_FORBIDDEN,
#                 )

#         # 2. Organizational Ownership check
#         effective_org = current_provider.organization or current_provider
#         if leg.provider_id not in [current_provider.id, effective_org.id]:
#             return Response(
#                 {"detail": "You do not have permission to modify this booking leg."},
#                 status=status.HTTP_403_FORBIDDEN,
#             )

#         # Update operational fulfillment status directly on the model
#         leg.status = TripLeg.Status.ACCEPTED
#         leg.save(update_fields=["status"])

#         return Response(
#             {
#                 "detail": "Booking order successfully accepted.", 
#                 "leg_id": str(leg.id),
#                 "status": leg.status
#             },
#             status=status.HTTP_200_OK,
#         )


import logging
from django.shortcuts import get_object_or_404
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync

from .models import TripLeg
from notifications.utils import send_notification  # Adjust import path to your notification helper

logger = logging.getLogger(__name__)


class StartTripLegView(APIView):
    """
    POST /api/provider/legs/{leg_id}/start/
    Triggers transition from PENDING/ACCEPTED -> IN_PROGRESS.
    Updates provider operational flags (is_busy=True, is_online=True),
    broadcasts live status across both the ride room (`ride_{leg_id}`) and the
    customer's personal channel (`user_{customer_id}`), and dispatches an FCM push backup.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, leg_id, *args, **kwargs):
        user_profile = getattr(request.user, "profile", None)
        if not user_profile or not hasattr(user_profile, "provider_profile"):
            return Response(
                {"detail": "User is not a registered provider."},
                status=status.HTTP_403_FORBIDDEN,
            )

        current_provider = user_profile.provider_profile
        leg = get_object_or_404(
            TripLeg.objects.select_related(
                "provider",
                "provider__organization",
                "booking",
                "booking__customer",
            ),
            id=leg_id,
        )

        # 1. Delegated Driver Guardrail check
        if leg.pillar == TripLeg.Pillar.RIDE and hasattr(leg, "ride_details") and leg.ride_details:
            service_instance = leg.service
            assigned_driver = getattr(service_instance, "assigned_driver", None)

            if assigned_driver and assigned_driver.id != current_provider.id:
                return Response(
                    {
                        "detail": f"Only the delegated driver ({assigned_driver.business_name}) can start this trip."
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

        # 2. Organizational Ownership check
        effective_org = current_provider.organization or current_provider
        if leg.provider_id not in [current_provider.id, effective_org.id]:
            return Response(
                {"detail": "You do not have permission to modify this booking leg."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # 3. State Transition Guardrail
        if leg.status in [TripLeg.Status.COMPLETED, TripLeg.Status.CANCELLED]:
            return Response(
                {"detail": f"Cannot start a leg that is already {leg.status.lower()}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 4. Transition leg status to IN_PROGRESS
        leg.status = TripLeg.Status.IN_PROGRESS
        leg.save(update_fields=["status"])

        # 5. Update Provider Operational Flags
        current_provider.is_busy = True
        current_provider.is_online = True
        current_provider.save(update_fields=["is_busy", "is_online"])

        # 6. Broadcast status update across Channels (both ride room and customer's personal channel)
        channel_layer = get_channel_layer()
        ride_group_name = f"ride_{leg.id}"
        customer_group_name = f"user_{leg.booking.customer_id}"

        status_payload = {
            "type": "leg_status_update",
            "leg_id": str(leg.id),
            "booking_id": str(leg.booking.id),
            "booking_reference": leg.booking.reference_code,
            "provider_id": str(current_provider.id),
            "status": leg.status,
            "pillar": leg.pillar,
            "booking_status": leg.booking.status,
            "message": f"{leg.pillar} leg has started. Live location streaming is now active.",
        }

        try:
            async_to_sync(channel_layer.group_send)(ride_group_name, status_payload)
            async_to_sync(channel_layer.group_send)(customer_group_name, status_payload)
        except Exception as e:
            logger.error(f"Failed to broadcast WebSocket start update for leg {leg.id}: {e}")

        # 7. Dispatch FCM Push Notification to Customer (background / tray backup)
        try:
            driver_name = (
                current_provider.business_name
                or f"{request.user.first_name} {request.user.last_name}".strip()
            )
            title = "Your Ride Has Started! 🚗"
            message = f"{driver_name} is on the way. Tap to track live location."

            send_notification(
                recipient=leg.booking.customer,
                title=title,
                message=message,
                notification_type="RIDE_STARTED",
                metadata={
                    "booking_id": str(leg.booking.id),
                    "leg_id": str(leg.id),
                    "pillar": leg.pillar,
                    "provider_id": str(current_provider.id),
                    "click_action": "OPEN_RIDE_TRACKING",
                },
            )
        except Exception as e:
            logger.error(f"Failed to dispatch FCM start ride notification for leg {leg.id}: {e}")

        return Response(
            {
                "detail": f"{leg.get_pillar_display()} leg successfully started.",
                "leg_id": str(leg.id),
                "status": leg.status,
                "websocket_group": ride_group_name,
            },
            status=status.HTTP_200_OK,
        )


import logging
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from .models import Booking, TripLeg
from wallets.views import release_leg_escrow
from notifications.utils import send_notification  # Adjust import to match your notification module

logger = logging.getLogger(__name__)


class CompleteTripLegView(APIView):
    """
    POST /api/provider/legs/{leg_id}/complete/
    Marks an in-progress trip leg as COMPLETED:
    1. Sets leg.status = COMPLETED, leg.is_completed = True, completed_at = now().
    2. Releases held escrow balance into the provider's wallet available balance.
    3. Resets provider.is_busy = False (re-enables dispatch availability).
    4. Evaluates master booking completion (if all legs are finished).
    5. Broadcasts completion over both `ride_{leg_id}` and `user_{customer_id}` WebSocket groups & sends FCM backup.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, leg_id, *args, **kwargs):
        user_profile = getattr(request.user, "profile", None)
        if not user_profile or not hasattr(user_profile, "provider_profile"):
            return Response(
                {"detail": "User is not a registered provider."},
                status=status.HTTP_403_FORBIDDEN,
            )

        current_provider = user_profile.provider_profile
        leg = get_object_or_404(
            TripLeg.objects.select_related(
                "provider",
                "provider__organization",
                "booking",
                "booking__customer",
            ),
            id=leg_id,
        )

        # 1. Delegated Driver Guardrail check (for RIDE pillar)
        if leg.pillar == TripLeg.Pillar.RIDE and hasattr(leg, "ride_details") and leg.ride_details:
            service_instance = leg.service
            assigned_driver = getattr(service_instance, "assigned_driver", None)

            if assigned_driver and assigned_driver.id != current_provider.id:
                return Response(
                    {
                        "detail": f"Only the delegated driver ({assigned_driver.business_name}) can complete this trip."
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

        # 2. Organizational Ownership check
        effective_org = current_provider.organization or current_provider
        if leg.provider_id not in [current_provider.id, effective_org.id]:
            return Response(
                {"detail": "You do not have permission to modify this booking leg."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # 3. State Guardrail: Must be IN_PROGRESS to complete
        if leg.status != TripLeg.Status.IN_PROGRESS:
            return Response(
                {"detail": f"Cannot complete a trip leg that is currently in '{leg.status}' state."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()

        # Wrap state changes and financial payout transfer in an atomic transaction
        with transaction.atomic():
            # 4. Update Leg State
            leg.status = TripLeg.Status.COMPLETED
            leg.is_completed = True
            leg.completed_at = now
            leg.save(update_fields=["status", "is_completed", "completed_at"])

            # 5. Trigger Escrow Release to Provider Wallet
            escrow_released = release_leg_escrow(leg)
            if not escrow_released:
                logger.warning(f"[ZURU ESCROW] Escrow release was skipped or failed for completed leg {leg.id}")

            # 6. Reset Provider Operational Busy Flag
            current_provider.is_busy = False
            current_provider.save(update_fields=["is_busy"])

            # 7. Evaluate Master Booking Completion State
            booking = leg.booking
            all_legs_completed = not booking.legs.filter(is_completed=False).exists()
            if all_legs_completed:
                booking.status = Booking.Status.COMPLETED
                booking.save(update_fields=["status"])

        # 8. Broadcast completion via WebSocket Channels (both ride room and customer's personal channel)
        channel_layer = get_channel_layer()
        ride_group_name = f"ride_{leg.id}"
        customer_group_name = f"user_{booking.customer_id}"

        status_payload = {
            "type": "leg_status_update",
            "leg_id": str(leg.id),
            "booking_id": str(booking.id),
            "booking_reference": booking.reference_code,
            "provider_id": str(current_provider.id),
            "status": leg.status,
            "pillar": leg.pillar,
            "booking_status": booking.status,
            "message": f"Your {leg.get_pillar_display()} leg has been completed.",
        }

        try:
            async_to_sync(channel_layer.group_send)(ride_group_name, status_payload)
            async_to_sync(channel_layer.group_send)(customer_group_name, status_payload)
        except Exception as e:
            logger.error(f"Failed to broadcast WebSocket completion update for leg {leg.id}: {e}")

        # 9. Dispatch FCM Push Notification to Customer (background / tray backup)
        try:
            driver_name = (
                current_provider.business_name
                or f"{request.user.first_name} {request.user.last_name}".strip()
            )
            title = "Trip Completed! 🎉"
            message = f"You have arrived at your destination with {driver_name}. Thanks for traveling with Zuru!"

            send_notification(
                recipient=booking.customer,
                title=title,
                message=message,
                notification_type="RIDE_COMPLETED",
                metadata={
                    "booking_id": str(booking.id),
                    "leg_id": str(leg.id),
                    "pillar": leg.pillar,
                    "provider_id": str(current_provider.id),
                    "click_action": "OPEN_BOOKING_SUMMARY",
                },
            )
        except Exception as e:
            logger.error(f"Failed to dispatch FCM completion notification for leg {leg.id}: {e}")

        return Response(
            {
                "detail": f"{leg.get_pillar_display()} leg marked as completed.",
                "leg_id": str(leg.id),
                "status": leg.status,
                "is_busy": current_provider.is_busy,
                "master_booking_status": booking.status,
            },
            status=status.HTTP_200_OK,
        )
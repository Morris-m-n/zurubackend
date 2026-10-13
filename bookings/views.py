import hmac
import hashlib
import json
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

from .models import Booking
from .serializers import CreateBookingSerializer
from .paystack import PaystackPaymentService


# ==============================================================================
# 1. BOOKING CREATION & PAYMENT INITIALIZATION ENDPOINT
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
# 2. PAYSTACK WEBHOOK RECEIVER & ESCROW TRANSITION
# ==============================================================================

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

from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

from .models import Booking


# ==============================================================================
# PAYSTACK WEBHOOK RECEIVER & ESCROW TRANSITION
# ==============================================================================

@method_decorator(csrf_exempt, name='dispatch')
class PaystackWebhookView(APIView):
    """
    Asynchronous Webhook Receiver for Paystack Payment Event Callbacks.
    
    Disables CSRF and Session/Token Auth to allow unauthenticated 
    server-to-server POST callbacks from Paystack. Security is strictly 
    enforced via HMAC-SHA512 header verification.
    """
    permission_classes = [permissions.AllowAny]
    authentication_classes = [] # 🌟 Explicitly empty so CSRF middleware ignores this route

    def post(self, request, *args, **kwargs):
        # 1. Extract signature header
        paystack_signature = request.headers.get('x-paystack-signature')
        if not paystack_signature:
            print("[ZURU WARNING] Paystack webhook rejection: Missing x-paystack-signature header.")
            return HttpResponseForbidden("Missing signature header")

        # 2. Compute HMAC-SHA512 hash using PAYSTACK_SECRET_KEY and unparsed raw request body
        secret_key = settings.PAYSTACK_SECRET_KEY.encode('utf-8')
        computed_signature = hmac.new(
            secret_key,
            msg=request.body,
            digestmod=hashlib.sha512
        ).hexdigest()

        # Constant-time comparison to prevent timing attacks
        if not hmac.compare_digest(computed_signature, paystack_signature):
            print("[ZURU WARNING] Paystack webhook rejection: Invalid HMAC signature detected.")
            return HttpResponseForbidden("Invalid Paystack signature")

        # 3. Parse JSON payload
        try:
            payload = json.loads(request.body)
        except json.JSONDecodeError:
            print("[ZURU ERROR] Paystack webhook error: Malformed JSON body.")
            return HttpResponseBadRequest("Invalid JSON body")

        event_type = payload.get('event')

        # 4. Handle charge.success
        if event_type == 'charge.success':
            data = payload.get('data', {})
            reference = data.get('reference')
            paid_status = data.get('status')
            amount_paid_subunit = data.get('amount') 

            if paid_status == 'success' and reference:
                with transaction.atomic():
                    try:
                        # Row-level lock to prevent concurrent updates
                        booking = Booking.objects.select_for_update().get(reference_code=reference)

                        # Idempotency check: ignore if already processed
                        if booking.status in [Booking.Status.HELD_IN_ESCROW, Booking.Status.COMPLETED, Booking.Status.RELEASED]:
                            print(f"[ZURU INFO] Webhook idempotency trigger: Booking {reference} already processed.")
                            return HttpResponse(status=200)

                        # Price Verification: Compare cents with database total
                        expected_amount_subunit = int(booking.total_amount * 100)
                        if amount_paid_subunit < expected_amount_subunit:
                            print(f"[ZURU FRAUD ALERT] Underpayment for booking {reference}. Paid: {amount_paid_subunit}, Expected: {expected_amount_subunit}")
                            booking.status = Booking.Status.CANCELLED
                            booking.save(update_fields=['status', 'updated_at'])
                            return HttpResponse(status=200)

                        # Transition to Escrow Hold
                        booking.status = Booking.Status.HELD_IN_ESCROW
                        booking.paid_at = timezone.now()
                        booking.save(update_fields=['status', 'paid_at', 'updated_at'])

                        print(f"[ZURU SUCCESS] Booking {reference} successfully transitioned to HELD_IN_ESCROW.")

                    except Booking.DoesNotExist:
                        print(f"[ZURU ERROR] Webhook processing error: Booking reference {reference} not found in DB.")

        # Always return 200 OK to acknowledge receipt to Paystack
        return HttpResponse(status=200)



from django.http import HttpResponse

from django.http import HttpResponse

def paystack_callback_redirect(request):
    """
    Receives Paystack browser redirect, extracts reference, 
    and forces Custom Tab to open zuru:// deep link.
    """
    # Paystack sends both trxref and reference in GET params
    reference = request.GET.get('trxref') or request.GET.get('reference', '')
    
    deep_link = f"zuru://checkout/success?reference={reference}"

    # Return pure HTML that triggers the scheme immediately
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1.0" />
        <title>Redirecting to Zuru...</title>
        
        <!-- Meta refresh fallback -->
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
            // Immediately execute redirect when page loads
            window.onload = function() {{
                window.location.href = "{deep_link}";
            }};
        </script>
    </body>
    </html>
    """
    return HttpResponse(html_content)



from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from django.shortcuts import get_object_or_404

from .models import Booking
from .serializers import BookingDetailSerializer


class BookingDetailByRefView(APIView):
    """
    Retrieves full booking details and polymorphic trip legs by reference_code.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, reference_code, *args, **kwargs):
        # Fetch booking ensuring user owns it (or is superuser)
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
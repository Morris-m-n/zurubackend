import hmac
import hashlib
import json
import logging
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

# Set up module logger for audit trails and security monitoring
logger = logging.getLogger(__name__)


# ==============================================================================
# 1. BOOKING CREATION & PAYMENT INITIALIZATION ENDPOINT
# ==============================================================================

class CreateBookingAndPayView(APIView):
    """
    API View for creating multi-pillar bookings and initializing Paystack payments.
    
    Flow:
    1. Validates input JSON payload against CreateBookingSerializer.
    2. Atomically persists Booking, TripLegs, and Pillar details to DB in PENDING status.
    3. Calls Paystack API to initialize a checkout session with subaccount split & commission hold.
    4. Attaches Paystack transaction reference to Booking record.
    5. Returns Paystack authorization URL and checkout metadata to client app.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        """
        Handles POST request for booking creation & payment initialization.
        
        Payload Expects:
        - legs: List of trip legs (STAY, RIDE, GO) with corresponding detail objects.
        
        Returns:
        - 201 CREATED with Paystack checkout authorization URL and booking reference.
        - 400 BAD REQUEST if validation fails or gateway rejects initialization.
        """
        # Validate incoming request data against booking serializer
        serializer = CreateBookingSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        # 1. Persist master Booking & TripLeg records to Database (Status: PENDING)
        booking = serializer.save()
        logger.info("Created pending booking %s for user %s", booking.reference_code, request.user.id)

        try:
            # 2. Call Paystack gateway to initialize transaction & split payment
            paystack_data = PaystackPaymentService.initialize_booking_payment(
                booking=booking,
                user_email=request.user.email
            )

            # 3. Update booking record with gateway reference for webhook correlation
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
            # Audit log gateway failure and leave booking in PENDING state (will expire/cleanup)
            logger.error("Paystack initialization failed for booking %s: %s", booking.reference_code, str(exc))
            return Response({
                "status": "ERROR",
                "message": f"Payment initialization failed: {str(exc)}",
                "booking_reference": booking.reference_code
            }, status=status.HTTP_400_BAD_REQUEST)


# ==============================================================================
# 2. PAYSTACK WEBHOOK RECEIVER & ESCROW TRANSITION
# ==============================================================================

@csrf_exempt
@require_POST
def paystack_webhook_view(request):
    """
    Asynchronous Webhook Receiver for Paystack Payment Event Callbacks.
    
    Security & Reliability Rules:
    1. Signature Verification: Verifies x-paystack-signature header using HMAC-SHA512 
       against unparsed raw body bytes (`request.body`).
    2. Event Routing: Listens for `charge.success` events.
    3. Concurrency Protection: Uses `select_for_update()` to lock the DB row during state updates.
    4. Idempotency Guard: Ignores duplicate deliveries if booking is already held or completed.
    5. Amount Integrity Check: Verifies amount paid matches or exceeds calculated database total.
    6. Escrow Transition: Updates booking status from PENDING -> HELD_IN_ESCROW.
    """
    # --- Step 1: HMAC Signature Verification ---
    paystack_signature = request.headers.get('x-paystack-signature')
    if not paystack_signature:
        logger.warning("Paystack webhook rejection: Missing x-paystack-signature header.")
        return HttpResponseForbidden("Missing signature header")

    # Compute HMAC-SHA512 hash using PAYSTACK_SECRET_KEY and raw request body bytes
    secret_key = settings.PAYSTACK_SECRET_KEY.encode('utf-8')
    computed_signature = hmac.new(
        secret_key,
        msg=request.body,
        digestmod=hashlib.sha512
    ).hexdigest()

    # Perform constant-time string comparison to defend against timing attacks
    if not hmac.compare_digest(computed_signature, paystack_signature):
        logger.warning("Paystack webhook rejection: Invalid HMAC signature detected.")
        return HttpResponseForbidden("Invalid Paystack signature")

    # --- Step 2: Parse Validated Payload ---
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        logger.error("Paystack webhook error: Malformed JSON body.")
        return HttpResponseBadRequest("Invalid JSON body")

    event_type = payload.get('event')

    # --- Step 3: Handle Payment Success Event ---
    if event_type == 'charge.success':
        data = payload.get('data', {})
        reference = data.get('reference')
        paid_status = data.get('status')
        
        # Paystack provides transaction amount in subunits (e.g. cents/kobo/cents equivalent)
        amount_paid_subunit = data.get('amount') 

        if paid_status == 'success' and reference:
            with transaction.atomic():
                try:
                    # Acquire row-level write lock on Booking row to prevent race conditions
                    booking = Booking.objects.select_for_update().get(reference_code=reference)

                    # IDEMPOTENCY GUARD: Exit early if webhook was already processed
                    if booking.status in [Booking.Status.HELD_IN_ESCROW, Booking.Status.COMPLETED, Booking.Status.RELEASED]:
                        logger.info("Webhook idempotency trigger: Booking %s already processed.", reference)
                        return HttpResponse(status=200)

                    # PRICE INTEGRITY CHECK: Compare paid amount with database total (converted to cents)
                    expected_amount_subunit = int(booking.total_amount * 100)
                    if amount_paid_subunit < expected_amount_subunit:
                        logger.error(
                            "Fraud alert: Underpayment for booking %s. Paid: %s, Expected: %s",
                            reference, amount_paid_subunit, expected_amount_subunit
                        )
                        # Flag booking as CANCELLED due to payment discrepancy
                        booking.status = Booking.Status.CANCELLED
                        booking.save(update_fields=['status', 'updated_at'])
                        return HttpResponse(status=200)

                    # --- Step 4: Transition Booking to Escrow Hold ---
                    booking.status = Booking.Status.HELD_IN_ESCROW
                    booking.paid_at = timezone.now()
                    booking.save(update_fields=['status', 'paid_at', 'updated_at'])

                    logger.info("Booking %s successfully transitioned to HELD_IN_ESCROW.", reference)

                    # OPTIONAL: Dispatch background Celery task for notifications/vouchers
                    # notify_traveler_and_providers.delay(booking_id=str(booking.id))

                except Booking.DoesNotExist:
                    logger.error("Webhook processing error: Booking reference %s not found in DB.", reference)

    # Acknowledge receipt to Paystack within <3 seconds window with 200 OK
    return HttpResponse(status=200)
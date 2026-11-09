import logging
from django.db import transaction
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
import uuid
from .models import ProviderWallet, WalletTransaction
from .serializers import ProviderWalletDashboardSerializer

logger = logging.getLogger(__name__)


def release_leg_escrow(trip_leg):
    """
    Releases held escrow funds for a completed TripLeg into the provider's available balance.
    Callable upon trip completion or checkout.
    """
    with transaction.atomic():
        try:
            tx = WalletTransaction.objects.select_for_update().get(
                booking_leg=trip_leg,
                transaction_type=WalletTransaction.TransactionType.ESCROW_CREDIT,
                status=WalletTransaction.Status.PENDING
            )
        except WalletTransaction.DoesNotExist:
            logger.warning(f"[WALLETS] No pending escrow credit transaction found for leg {trip_leg.id}")
            return False

        wallet = ProviderWallet.objects.select_for_update().get(id=tx.wallet_id)

        # Move balance from pending escrow to available revenue
        wallet.pending_balance -= tx.amount
        wallet.available_balance += tx.amount
        wallet.save(update_fields=['pending_balance', 'available_balance', 'updated_at'])

        # Mark original hold transaction as completed
        tx.status = WalletTransaction.Status.COMPLETED
        tx.save(update_fields=['status'])

        # Create explicit release ledger entry
        WalletTransaction.objects.create(
            wallet=wallet,
            booking_leg=trip_leg,
            transaction_type=WalletTransaction.TransactionType.ESCROW_RELEASE,
            status=WalletTransaction.Status.COMPLETED,
            amount=tx.amount,
            gross_amount=tx.gross_amount,
            platform_fee=tx.platform_fee,
            reference=f"REL-{trip_leg.id.hex[:8]}",
            description=f"Earnings released for leg #{trip_leg.id}"
        )

        logger.info(f"[WALLETS] Successfully released {tx.amount} {wallet.currency} for leg {trip_leg.id} to provider {wallet.provider_id}")
        return True


class ProviderWalletDashboardView(APIView):
    """
    API endpoint for retrieving provider wallet balances and recent financial transactions.
    """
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

        # Organization fallback hierarchy matching your booking dispatch logic
        effective_org = provider_profile.organization or provider_profile

        with transaction.atomic():
            wallet, created = ProviderWallet.objects.get_or_create(provider=effective_org)
            if created:
                logger.info(f"[WALLETS] Created new ProviderWallet for profile {effective_org.id}")

        serializer = ProviderWalletDashboardSerializer(wallet, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


import logging
import requests
from django.conf import settings
from django.core.cache import cache
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import PaystackBankSerializer

logger = logging.getLogger(__name__)


class PaystackBankListView(APIView):
    """
    Fetches and caches the list of supported financial institutions / banks
    from Paystack to populate the frontend payout bank options.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        country = request.query_params.get('country', 'kenya').lower()
        cache_key = f"paystack_banks_{country}"
        
        # 1. Return cached response if available
        cached_banks = cache.get(cache_key)
        if cached_banks:
            return Response(cached_banks, status=status.HTTP_200_OK)

        # 2. Fetch directly from Paystack API
        url = f"https://api.paystack.co/bank?country={country}"
        headers = {
            "Authorization": f"Bearer {getattr(settings, 'PAYSTACK_SECRET_KEY', '')}",
            "Content-Type": "application/json",
        }

        try:
            response = requests.get(url, headers=headers, timeout=10)
            data = response.json()

            if response.status_code == 200 and data.get("status"):
                raw_banks = data.get("data", [])
                
                # Format raw records
                formatted_banks = [
                    {
                        "name": bank.get("name"),
                        "code": bank.get("code"),
                        "slug": bank.get("slug", "")
                    }
                    for bank in raw_banks
                ]

                # Validate data via Serializer
                serializer = PaystackBankSerializer(data=formatted_banks, many=True)
                serializer.is_valid(raise_exception=True)

                # Cache validated list for 24 hours (86,400 seconds)
                cache.set(cache_key, serializer.data, 86400)
                return Response(serializer.data, status=status.HTTP_200_OK)
            else:
                logger.error(f"Paystack Bank List error: {data.get('message')}")
                return Response(
                    {"detail": data.get("message", "Unable to fetch bank list from gateway.")},
                    status=status.HTTP_502_BAD_GATEWAY
                )

        except requests.RequestException as e:
            logger.error(f"Paystack network error: {str(e)}")
            return Response(
                {"detail": "Could not connect to payment gateway service."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )



import logging
from decimal import Decimal, InvalidOperation
from django.db import transaction
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ProviderWallet, ProviderWithdrawalRequest, PayoutTransactionStatus
from users.models import ProviderPayoutMethod
from .paystack_utils import initiate_paystack_transfer

logger = logging.getLogger(__name__)

MINIMUM_WITHDRAWAL_AMOUNT = Decimal("100.00")  # Minimum threshold (KES 100)


class RequestWithdrawalView(APIView):
    """
    Secure API endpoint for providers to withdraw available funds to their payout method.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_effective_org(self, user):
        if hasattr(user, "profile") and hasattr(user.profile, "provider_profile"):
            provider_profile = user.profile.provider_profile
            return provider_profile.organization or provider_profile
        return None

    def post(self, request, *args, **kwargs):
        effective_org = self._get_effective_org(request.user)
        if not effective_org:
            return Response(
                {"detail": "User is not registered as a service provider."},
                status=status.HTTP_403_FORBIDDEN
            )

        # 1. Parse & Validate Amount
        raw_amount = request.data.get("amount")
        if not raw_amount:
            return Response({"amount": ["Withdrawal amount is required."]}, status=status.HTTP_400_BAD_REQUEST)

        try:
            withdrawal_amount = Decimal(str(raw_amount))
            if withdrawal_amount < MINIMUM_WITHDRAWAL_AMOUNT:
                return Response(
                    {"amount": [f"Minimum withdrawal amount is KES {MINIMUM_WITHDRAWAL_AMOUNT}."]},
                    status=status.HTTP_400_BAD_REQUEST
                )
        except (ValueError, InvalidOperation):
            return Response({"amount": ["Invalid withdrawal amount specified."]}, status=status.HTTP_400_BAD_REQUEST)

        # 2. Verify Provider Payout Setup
        payout_method = ProviderPayoutMethod.objects.filter(
            provider=effective_org, 
            is_primary=True
        ).first() or ProviderPayoutMethod.objects.filter(provider=effective_org).first()

        if not payout_method or not payout_method.paystack_recipient_code:
            return Response(
                {"detail": "No valid payout method with Paystack recipient code found. Please update payout setup first."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # 3. Transactional Balance Lock & Payout Execution
        with transaction.atomic():
            # Lock wallet row for update to prevent concurrent race condition requests
            wallet = ProviderWallet.objects.select_for_update().filter(provider=effective_org).first()

            if not wallet:
                return Response({"detail": "Provider wallet not found."}, status=status.HTTP_404_NOT_FOUND)

            # Security Guardrail: Check Available Balance
            if wallet.available_balance < withdrawal_amount:
                logger.warning(
                    f"[SECURITY ALERT] Attempted over-withdrawal by User {request.user.username}. "
                    f"Requested: KES {withdrawal_amount} | Available: KES {wallet.available_balance}"
                )
                return Response(
                    {
                        "amount": [
                            f"Insufficient funds. Requested KES {withdrawal_amount}, but available balance is KES {wallet.available_balance}."
                        ]
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Generate unique internal transfer reference
            transfer_ref = f"WD-{wallet.id.hex[:6]}-{uuid.uuid4().hex[:8]}".upper()

            # Record Pending Withdrawal Request
            withdrawal = ProviderWithdrawalRequest.objects.create(
                wallet=wallet,
                payout_method=payout_method,
                amount=withdrawal_amount,
                transfer_reference=transfer_ref,
                status=PayoutTransactionStatus.PENDING
            )

            # Temporarily deduct available balance atomically
            wallet.available_balance -= withdrawal_amount
            wallet.save(update_fields=["available_balance"])

        # 4. Trigger Paystack Transfer API Call (Outside lock block to avoid long DB locks)
        paystack_result = initiate_paystack_transfer(
            recipient_code=payout_method.paystack_recipient_code,
            amount_in_kes=withdrawal_amount,
            transfer_reference=transfer_ref,
            reason=f"Payout for {effective_org.business_name}"
        )

        if paystack_result.get("success"):
            withdrawal.paystack_transfer_code = paystack_result.get("transfer_code")
            
            # If Paystack returned immediate success status
            if paystack_result.get("status") in ["success", "otp"]:
                withdrawal.status = PayoutTransactionStatus.SUCCESS
            withdrawal.save(update_fields=["paystack_transfer_code", "status"])

            return Response({
                "message": "Withdrawal initiated successfully!",
                "withdrawal_id": withdrawal.id,
                "amount": withdrawal.amount,
                "status": withdrawal.status,
                "recipient": payout_method.account_name,
                "reference": transfer_ref
            }, status=status.HTTP_200_OK)

        else:
            # Paystack request failed: Rollback debited balance safely
            with transaction.atomic():
                wallet = ProviderWallet.objects.select_for_update().get(id=wallet.id)
                wallet.available_balance += withdrawal_amount
                wallet.save(update_fields=["available_balance"])

                withdrawal.status = PayoutTransactionStatus.FAILED
                withdrawal.failure_reason = paystack_result.get("error", "Transfer request failed at gateway")
                withdrawal.save(update_fields=["status", "failure_reason"])

            return Response(
                {"detail": f"Withdrawal request failed: {paystack_result.get('error')}"},
                status=status.HTTP_400_BAD_REQUEST
            )



import hmac
import hashlib
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

class PaystackWebhookView(APIView):
    """
    Listens for Paystack webhook events (transfer.success, transfer.failed, transfer.reversed).
    """
    permission_classes = []
    authentication_classes = []

    def post(self, request):
        paystack_signature = request.headers.get("x-paystack-signature")
        secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', '')

        # Verify Signature
        computed_signature = hmac.new(
            secret_key.encode('utf-8'),
            request.body,
            hashlib.sha256
        ).hexdigest()

        if paystack_signature != computed_signature:
            return Response({"detail": "Invalid signature"}, status=status.HTTP_400_BAD_REQUEST)

        event_data = request.data
        event_type = event_data.get("event")
        data_block = event_data.get("data", {})
        reference = data_block.get("reference")

        if not reference:
            return Response(status=status.HTTP_200_OK)

        withdrawal = ProviderWithdrawalRequest.objects.filter(transfer_reference=reference).first()
        if not withdrawal:
            return Response(status=status.HTTP_200_OK)

        with transaction.atomic():
            if event_type == "transfer.success":
                withdrawal.status = PayoutTransactionStatus.SUCCESS
                withdrawal.save(update_fields=["status"])

            elif event_type in ["transfer.failed", "transfer.reversed"]:
                if withdrawal.status != PayoutTransactionStatus.FAILED:
                    withdrawal.status = PayoutTransactionStatus.FAILED
                    withdrawal.failure_reason = data_block.get("reason", "Paystack transfer failed or reversed")
                    withdrawal.save(update_fields=["status", "failure_reason"])

                    # Refund wallet balance
                    wallet = ProviderWallet.objects.select_for_update().get(id=withdrawal.wallet.id)
                    wallet.available_balance += withdrawal.amount
                    wallet.save(update_fields=["available_balance"])

        return Response(status=status.HTTP_200_OK)
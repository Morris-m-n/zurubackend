import logging
from django.db import transaction
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response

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
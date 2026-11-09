import uuid
from decimal import Decimal
from django.db import models
from django.conf import settings
from users.models import ProviderPayoutMethod

class ProviderWallet(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # ProviderProfile lives in the 'users' app
    provider = models.OneToOneField(
        'users.ProviderProfile',
        on_delete=models.CASCADE,
        related_name='wallet'
    )
    currency = models.CharField(max_length=3, default='KES')
    
    # Balances
    pending_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    available_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    total_withdrawn = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Wallet ({self.provider}) - Avail: {self.currency} {self.available_balance}"


class WalletTransaction(models.Model):
    class TransactionType(models.TextChoices):
        ESCROW_CREDIT = 'ESCROW_CREDIT', 'Escrow Hold'
        ESCROW_RELEASE = 'ESCROW_RELEASE', 'Earnings Released'
        WITHDRAWAL = 'WITHDRAWAL', 'Withdrawal Outflow'
        REFUND_DEDUCTION = 'REFUND_DEDUCTION', 'Booking Refunded'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        COMPLETED = 'COMPLETED', 'Completed'
        FAILED = 'FAILED', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wallet = models.ForeignKey(
        ProviderWallet,
        on_delete=models.CASCADE,
        related_name='transactions'
    )
    booking_leg = models.ForeignKey(
        'bookings.TripLeg',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    
    transaction_type = models.CharField(max_length=30, choices=TransactionType.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # Net payout amount
    platform_fee = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    gross_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    
    reference = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']





import uuid
from django.db import models

class PayoutTransactionStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending Processing'
    SUCCESS = 'SUCCESS', 'Transfer Successful'
    FAILED = 'FAILED', 'Transfer Failed'
    REVERSED = 'REVERSED', 'Transfer Reversed'


class ProviderWithdrawalRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wallet = models.ForeignKey('ProviderWallet', on_delete=models.CASCADE, related_name='withdrawals')
    payout_method = models.ForeignKey(ProviderPayoutMethod, on_delete=models.SET_NULL, null=True)

    amount = models.DecimalField(max_digits=12, decimal_places=2)
    transfer_reference = models.CharField(max_length=100, unique=True)
    paystack_transfer_code = models.CharField(max_length=100, blank=True, null=True)
    
    status = models.CharField(
        max_length=20, 
        choices=PayoutTransactionStatus.choices, 
        default=PayoutTransactionStatus.PENDING
    )
    failure_reason = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Withdrawal {self.amount} KES - {self.status} ({self.wallet.provider.business_name})"
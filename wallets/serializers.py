from rest_framework import serializers
from .models import ProviderWallet, WalletTransaction


class WalletTransactionSerializer(serializers.ModelSerializer):
    booking_reference = serializers.SerializerMethodField()

    class Meta:
        model = WalletTransaction
        fields = [
            'id',
            'transaction_type',
            'status',
            'amount',
            'gross_amount',
            'platform_fee',
            'reference',
            'description',
            'booking_reference',
            'created_at',
        ]

    def get_booking_reference(self, obj):
        if obj.booking_leg and hasattr(obj.booking_leg, 'booking'):
            return obj.booking_leg.booking.reference_code
        return None


class ProviderWalletDashboardSerializer(serializers.ModelSerializer):
    balances = serializers.SerializerMethodField()
    recent_transactions = serializers.SerializerMethodField()

    class Meta:
        model = ProviderWallet
        fields = [
            'currency',
            'balances',
            'recent_transactions',
        ]

    def get_balances(self, obj):
        total_earnings = obj.available_balance + obj.total_withdrawn
        return {
            'available_balance': str(obj.available_balance),
            'pending_escrow_balance': str(obj.pending_balance),
            'total_withdrawn': str(obj.total_withdrawn),
            'lifetime_earnings': str(total_earnings),
        }

    def get_recent_transactions(self, obj):
        # Prefetch booking details via booking_leg to keep DB queries optimal
        transactions = obj.transactions.select_related('booking_leg__booking').all()[:50]
        return WalletTransactionSerializer(transactions, many=True).data



from rest_framework import serializers


class PaystackBankSerializer(serializers.Serializer):
    name = serializers.CharField()
    code = serializers.CharField()
    slug = serializers.CharField(required=False, allow_blank=True, allow_null=True)




from decimal import Decimal
from rest_framework import serializers
from users.models import ProviderPayoutMethod
from .models import ProviderWithdrawalRequest

class RequestWithdrawalSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("100.00"),
        help_text="Amount in KES to withdraw (Minimum KES 100.00)"
    )


class ProviderWithdrawalResponseSerializer(serializers.ModelSerializer):
    payout_method_type = serializers.CharField(
        source='payout_method.get_payout_type_display', 
        read_only=True
    )
    recipient_name = serializers.CharField(
        source='payout_method.account_name', 
        read_only=True
    )
    # FIX: Use SerializerMethodField instead of SerializerMethodNestedField
    destination_number = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ProviderWithdrawalRequest
        fields = [
            'id',
            'amount',
            'transfer_reference',
            'paystack_transfer_code',
            'status',
            'failure_reason',
            'payout_method_type',
            'recipient_name',
            'destination_number',
            'created_at',
        ]

    def get_destination_number(self, obj):
        if not obj.payout_method:
            return None
        return obj.payout_method.phone_or_till_number or obj.payout_method.account_number
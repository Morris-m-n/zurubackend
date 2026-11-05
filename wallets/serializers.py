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
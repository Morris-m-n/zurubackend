from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any
from django.core.exceptions import ValidationError
from .base import BasePriceCalculator


class StayPriceCalculator(BasePriceCalculator):
    """
    Dedicated Price Calculator for Accommodations (StayService).
    Computes Nightly Rates, Extra Guest Fees, and Cleaning/Service Charges.
    """

    CLEANING_FEE = Decimal("1000.00")  # KES 1,000 standard cleaning fee
    EXTRA_GUEST_FEE_PER_NIGHT = Decimal("500.00")  # Fee per guest over standard capacity

    def calculate_quote(
        self,
        nights: int = 1,
        guests: int = 1,
        **kwargs,
    ) -> Dict[str, Any]:
        if nights < 1:
            raise ValidationError("Stay duration must be at least 1 night.")

        max_capacity = self.service.max_guests
        if guests > max_capacity:
            raise ValidationError(f"Guest count ({guests}) exceeds maximum capacity ({max_capacity}) for this stay.")

        nightly_rate = Decimal(str(self.service.base_price))
        base_accommodation_cost = nightly_rate * Decimal(nights)

        # Extra guest surcharge (if exceeding standard 2-person baseline)
        extra_guests = max(0, guests - 2)
        extra_guest_cost = extra_guests * self.EXTRA_GUEST_FEE_PER_NIGHT * Decimal(nights)

        subtotal = base_accommodation_cost + extra_guest_cost + self.CLEANING_FEE
        total_fare = subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        breakdown = {
            "pricing_model": "NIGHTLY_ACCOMMODATION",
            "nightly_rate": float(nightly_rate),
            "nights": nights,
            "guests": guests,
            "base_accommodation_cost": float(base_accommodation_cost),
            "extra_guest_cost": float(extra_guest_cost),
            "cleaning_fee": float(self.CLEANING_FEE),
            "total_fare": float(total_fare),
        }
        return self._build_quote_response(breakdown)
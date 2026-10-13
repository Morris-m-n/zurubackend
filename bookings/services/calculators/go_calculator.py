from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any
from django.core.exceptions import ValidationError
from .base import BasePriceCalculator


class GoPriceCalculator(BasePriceCalculator):
    """
    Dedicated Price Calculator for Experiences & Tours (GoService).
    Handles Per-Person Base Rates and Automatic Group Discounts.
    """

    def calculate_quote(
        self,
        participants: int = 1,
        **kwargs,
    ) -> Dict[str, Any]:
        min_group = self.service.min_group_size or 1
        max_group = self.service.max_group_size

        if participants < min_group:
            raise ValidationError(f"Minimum required participants for this experience is {min_group}.")
        if max_group and participants > max_group:
            raise ValidationError(f"Maximum allowed participants for this experience is {max_group}.")

        per_person_rate = Decimal(str(self.service.base_price))
        raw_subtotal = per_person_rate * Decimal(participants)

        # Tiered Group Discount Strategy
        discount_pct = Decimal("0.00")
        if participants >= 10:
            discount_pct = Decimal("0.15")  # 15% discount for groups of 10+
        elif participants >= 5:
            discount_pct = Decimal("0.05")  # 5% discount for groups of 5+

        discount_amount = (raw_subtotal * discount_pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_fare = raw_subtotal - discount_amount

        breakdown = {
            "pricing_model": "PER_PERSON_EXPERIENCE",
            "per_person_rate": float(per_person_rate),
            "participants": participants,
            "raw_subtotal": float(raw_subtotal),
            "discount_percentage": float(discount_pct * 100),
            "discount_amount": float(discount_amount),
            "total_fare": float(total_fare),
        }
        return self._build_quote_response(breakdown)
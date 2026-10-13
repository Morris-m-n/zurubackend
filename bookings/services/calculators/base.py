import uuid
from typing import Dict, Any
from django.core.cache import cache


class BasePriceCalculator:
    """
    Abstract base pricing engine for Zuru service pillars.
    Handles quote generation, caching, and token invalidation.
    """
    QUOTE_TTL_SECONDS = 180  # 3-minute lock window

    def __init__(self, service):
        self.service = service

    def calculate_quote(self, **kwargs) -> Dict[str, Any]:
        raise NotImplementedError("Subclasses must implement calculate_quote()")

    def _build_quote_response(self, breakdown: Dict[str, Any]) -> Dict[str, Any]:
        """
        Generates a signed, lockable Quote Payload cached in Redis/Django cache.
        """
        quote_id = str(uuid.uuid4())
        payload = {
            "quote_id": quote_id,
            "service_id": str(self.service.id),
            "service_title": self.service.title,
            "service_type": self.service.__class__.__name__,
            "currency": getattr(self.service, "currency", "KES"),
            "breakdown": breakdown,
            "expires_in_seconds": self.QUOTE_TTL_SECONDS,
        }

        # Cache quote with TTL to enforce price guarantees during checkout
        cache_key = f"zuru_price_quote_{quote_id}"
        cache.set(cache_key, payload, timeout=self.QUOTE_TTL_SECONDS)

        return payload

    @staticmethod
    def verify_and_claim_quote(quote_id: str) -> Dict[str, Any] | None:
        """
        Retrieves and invalidates a quote when confirming a booking (burn-on-use).
        """
        cache_key = f"zuru_price_quote_{quote_id}"
        quote_data = cache.get(cache_key)
        if quote_data:
            cache.delete(cache_key)
        return quote_data
import math
import requests
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, Optional
from django.conf import settings
from django.core.exceptions import ValidationError
from .base import BasePriceCalculator


class GoogleRoutingService:
    @staticmethod
    def get_route_matrix(origin_lat: float, origin_lng: float, dest_lat: float, dest_lng: float) -> Dict[str, float]:
        """
        Queries Google Distance Matrix API to retrieve true road distance (km)
        and live traffic duration (minutes).
        """
        url = "https://maps.googleapis.com/maps/api/distancematrix/json"
        params = {
            "origins": f"{origin_lat},{origin_lng}",
            "destinations": f"{dest_lat},{dest_lng}",
            "mode": "driving",
            "departure_time": "now",  # Forces live traffic calculation
            "key": getattr(settings, "GOOGLE_MAPS_API_KEY", ""),
        }

        try:
            response = requests.get(url, params=params, timeout=5)
            data = response.json()

            if data.get("status") == "OK":
                element = data["rows"][0]["elements"][0]
                if element.get("status") == "OK":
                    distance_km = element["distance"]["value"] / 1000.0
                    duration_sec = element.get("duration_in_traffic", {}).get("value") or element["duration"]["value"]
                    duration_minutes = duration_sec / 60.0

                    return {
                        "distance_km": round(distance_km, 2),
                        "duration_minutes": round(duration_minutes, 2),
                    }
        except Exception as e:
            print(f"[GOOGLE ROUTING WARNING] Matrix API request failed: {str(e)}")

        raise ValueError("Could not calculate live road distance between coordinates.")


class RidePriceCalculator(BasePriceCalculator):
    """
    Dedicated Price Calculator for Ride Services.
    Supports Metered Point-to-Point, Hourly Charters, and Daily Rentals.
    """

    # Default Tier Configurations
    TIER_CONFIGS = {
        "STANDARD": {
            "BASE_PRICE": Decimal("150.00"),
            "PER_KM_RATE": Decimal("50.00"),
            "PER_MIN_RATE": Decimal("5.00"),
            "MINIMUM_FARE": Decimal("300.00"),
        },
        "LUXURY": {  # Premium E-Class / Executive Chauffeur
            "BASE_PRICE": Decimal("500.00"),
            "PER_KM_RATE": Decimal("120.00"),
            "PER_MIN_RATE": Decimal("20.00"),
            "MINIMUM_FARE": Decimal("2500.00"),
        },
    }

    PLATFORM_FEE_PCT = Decimal("0.10")

    def calculate_quote(
        self,
        distance_km: Optional[float] = None,
        duration_minutes: Optional[float] = None,
        rental_days: Optional[int] = None,
        rental_hours: Optional[float] = None,
        surge_multiplier: float = 1.0,
        **kwargs,
    ) -> Dict[str, Any]:
        category = getattr(self.service, "category", None)
        rate_unit = getattr(self.service, "rate_unit", "PER_KM")

        print("\n================ [RIDE CALCULATOR DEBUG LOG] ================")
        print(f"[SERVICE DATA] ID: {getattr(self.service, 'id', 'N/A')} | Title: {getattr(self.service, 'title', 'N/A')}")
        print(f"[SERVICE CONFIG] Category: {category} | Rate Unit: {rate_unit} | DB Base Price: {getattr(self.service, 'base_price', 'N/A')}")
        print(f"[INPUTS] Distance: {distance_km} km | Duration: {duration_minutes} mins | Surge: {surge_multiplier}x")

        # 1. Explicit Daily Rentals / Safari Hires
        if category in ["SELF_DRIVE", "SAFARI_HIRE"] or rate_unit == "PER_DAY":
            print("[BRANCH SELECTED] -> Daily Rental / Safari Hire")
            if not rental_days or rental_days < 1:
                raise ValidationError("rental_days (minimum 1) is required for daily rentals.")
            return self._calculate_rental_fare(days=rental_days)

        # 2. Explicit Hourly Charters (Only if rental_hours is explicitly specified or rate_unit is PER_HOUR without coordinates/distance)
        elif rate_unit == "PER_HOUR" and rental_hours is not None:
            print("[BRANCH SELECTED] -> Hourly Charter")
            return self._calculate_hourly_fare(hours=rental_hours)

        # 3. Dynamic Metered Transfers (Uber-like Point-to-Point)
        else:
            print("[BRANCH SELECTED] -> Metered Point-to-Point Transfer")
            if distance_km is None or duration_minutes is None:
                raise ValidationError("distance_km and duration_minutes (or coordinates) are required for transfers.")

            return self._calculate_on_demand_fare(
                distance_km=Decimal(str(distance_km)),
                duration_minutes=Decimal(str(duration_minutes)),
                surge_multiplier=Decimal(str(surge_multiplier)),
            )

    def _calculate_on_demand_fare(
        self, distance_km: Decimal, duration_minutes: Decimal, surge_multiplier: Decimal
    ) -> Dict[str, Any]:
        # Determine pricing tier (Luxury if base price in DB >= 300 or service is premium)
        db_price = Decimal(str(self.service.base_price or 0))
        is_luxury = db_price >= Decimal("300.00") or getattr(self.service, "is_luxury", False)
        tier = self.TIER_CONFIGS["LUXURY"] if is_luxury else self.TIER_CONFIGS["STANDARD"]

        base_fare = db_price if db_price > 0 else tier["BASE_PRICE"]
        distance_cost = (distance_km * tier["PER_KM_RATE"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        time_cost = (duration_minutes * tier["PER_MIN_RATE"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        subtotal = base_fare + distance_cost + time_cost
        surged_subtotal = (subtotal * surge_multiplier).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Enforce Minimum Fare Floor
        minimum_fare = tier["MINIMUM_FARE"]
        applied_fare = max(surged_subtotal, minimum_fare)

        platform_fee = (applied_fare * self.PLATFORM_FEE_PCT).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_fare = applied_fare + platform_fee

        print(f"[METERED MATH BREAKDOWN]")
        print(f"  -> Tier: {'LUXURY' if is_luxury else 'STANDARD'}")
        print(f"  -> Base Fare: {base_fare} | Distance Cost ({distance_km}km): {distance_cost} | Time Cost ({duration_minutes}m): {time_cost}")
        print(f"  -> Surged Subtotal (*{surge_multiplier}): {surged_subtotal} | Min Fare Floor: {minimum_fare}")
        print(f"  -> FINAL TOTAL FARE: {total_fare}")
        print("=============================================================\n")

        breakdown = {
            "pricing_model": "DYNAMIC_ON_DEMAND",
            "tier": "LUXURY" if is_luxury else "STANDARD",
            "base_fare": float(base_fare),
            "distance_km": float(distance_km),
            "distance_cost": float(distance_cost),
            "duration_minutes": float(duration_minutes),
            "time_cost": float(time_cost),
            "surge_multiplier": float(surge_multiplier),
            "surge_amount": float(surged_subtotal - subtotal),
            "minimum_fare": float(minimum_fare),
            "platform_fee": float(platform_fee),
            "total_fare": float(total_fare),
        }
        return self._build_quote_response(breakdown)

    def _calculate_rental_fare(self, days: int) -> Dict[str, Any]:
        daily_rate = Decimal(str(self.service.base_price))
        subtotal = daily_rate * Decimal(days)
        security_deposit = Decimal(str(getattr(self.service, "security_deposit_amount", "0.00") or "0.00"))

        breakdown = {
            "pricing_model": "DAILY_RENTAL",
            "daily_rate": float(daily_rate),
            "rental_days": days,
            "subtotal": float(subtotal),
            "platform_fee": 0.0,
            "security_deposit": float(security_deposit),
            "total_fare": float(subtotal),
        }
        return self._build_quote_response(breakdown)

    def _calculate_hourly_fare(self, hours: float) -> Dict[str, Any]:
        hourly_rate = Decimal(str(self.service.base_price))
        billable_hours = Decimal(str(math.ceil(hours)))
        subtotal = hourly_rate * billable_hours

        breakdown = {
            "pricing_model": "HOURLY_CHARTER",
            "hourly_rate": float(hourly_rate),
            "billed_hours": float(billable_hours),
            "subtotal": float(subtotal),
            "platform_fee": 0.0,
            "security_deposit": 0.0,
            "total_fare": float(subtotal),
        }
        return self._build_quote_response(breakdown)
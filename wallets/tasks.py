import logging
from celery import shared_task
from django.db import transaction
from django.utils import timezone

from bookings.models import TripLeg, Booking
from wallets.views import release_leg_escrow

logger = logging.getLogger(__name__)


@shared_task(name="wallets.tasks.process_automated_escrow_releases")
def process_automated_escrow_releases():
    """
    Automated background worker checking for STAY checkouts and GO experience end times.
    Transitions finished legs to COMPLETED and releases held escrow payouts into provider wallets.
    """
    now = timezone.now()
    released_count = 0

    # Query active/pending legs that have not been completed
    eligible_legs = TripLeg.objects.filter(
        is_completed=False,
        status__in=[TripLeg.Status.PENDING, TripLeg.Status.IN_PROGRESS]
    ).select_related("booking")

    for leg in eligible_legs:
        should_release = False

        # 1. STAY Pillar: Check if checkout datetime has passed
        if leg.pillar == TripLeg.Pillar.STAY and hasattr(leg, "stay_details") and leg.stay_details:
            checkout_time = getattr(leg.stay_details, "checkout_date", None)
            if checkout_time and now >= checkout_time:
                should_release = True

        # 2. GO Pillar: Check if experience end datetime has passed
        elif leg.pillar == TripLeg.Pillar.GO and hasattr(leg, "go_details") and leg.go_details:
            experience_end_time = getattr(leg.go_details, "end_time", None)
            if experience_end_time and now >= experience_end_time:
                should_release = True

        # Execute Wallet Transfer
        if should_release:
            with transaction.atomic():
                # Update Leg State
                leg.status = TripLeg.Status.COMPLETED
                leg.is_completed = True
                leg.completed_at = now
                leg.save(update_fields=["status", "is_completed", "completed_at"])

                # Release Wallet Balance
                success = release_leg_escrow(leg)
                if success:
                    released_count += 1
                    logger.info(f"[CELERY ESCROW] Released payout for leg {leg.id} ({leg.pillar})")

                # Evaluate Master Booking Completion State
                booking = leg.booking
                if not booking.legs.filter(is_completed=False).exists():
                    booking.status = Booking.Status.COMPLETED
                    booking.save(update_fields=["status"])

    logger.info(f"[CELERY ESCROW SUMMARY] Processed {released_count} automated payouts at {now}")
    return f"Released {released_count} payouts"
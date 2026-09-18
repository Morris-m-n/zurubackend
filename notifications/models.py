# notifications/models.py
from django.db import models
from django.conf import settings


class NotificationType(models.TextChoices):
    KYC_APPROVED = 'KYC_APPROVED', 'KYC Approved'
    KYC_REJECTED = 'KYC_REJECTED', 'KYC Rejected'
    KYC_PENDING = 'KYC_PENDING', 'KYC Pending Review'
    SYSTEM = 'SYSTEM', 'System Announcement'
    BOOKING = 'BOOKING', 'Booking Update'
    TEAM_INVITATION = 'TEAM_INVITATION', 'Team Invitation'  # 👈 Added

class Notification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    notification_type = models.CharField(
        max_length=50,
        choices=NotificationType.choices,
        default=NotificationType.SYSTEM,
    )
    is_read = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.recipient.email} - {self.title}'
# notifications/utils.py
import firebase_admin
from firebase_admin import messaging
from .models import Notification, NotificationType

def send_notification(recipient, title, message, notification_type=NotificationType.SYSTEM, metadata=None):
    if metadata is None:
        metadata = {}

    # 1. Save to DB
    notification = Notification.objects.create(
        recipient=recipient,
        title=title,
        message=message,
        notification_type=notification_type,
        metadata=metadata
    )

    # 2. Dispatch FCM push
    device_token = getattr(getattr(recipient, 'profile', None), 'fcm_token', None)
    
    if device_token and firebase_admin._apps:
        try:
            fcm_message = messaging.Message(
                notification=messaging.Notification(title=title, body=message),
                data={
                    "notification_id": str(notification.id),
                    "type": str(notification_type),
                    **{k: str(v) for k, v in metadata.items()}
                },
                token=device_token,
            )
            messaging.send(fcm_message)
        except Exception as e:
            print(f"FCM Push failed: {e}")

    return notification
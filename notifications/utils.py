import firebase_admin
from firebase_admin import messaging
from .models import Notification, NotificationType

def send_notification(recipient, title, message, notification_type=NotificationType.SYSTEM, metadata=None):
    if metadata is None:
        metadata = {}

    print("\n--- [FCM DEBUG START] ---")
    print(f"Recipient: {recipient} (ID: {getattr(recipient, 'id', 'N/A')})")

    # 1. Save to DB
    notification = Notification.objects.create(
        recipient=recipient,
        title=title,
        message=message,
        notification_type=notification_type,
        metadata=metadata
    )
    print(f"1. Saved Notification DB ID: {notification.id}")

    # 2. Extract Device Token & Check Firebase Admin
    profile = getattr(recipient, 'profile', None)
    device_token = getattr(profile, 'fcm_token', None) if profile else None
    
    print(f"2. Recipient Profile Found: {profile is not None}")
    print(f"   FCM Token: {device_token}")
    print(f"   Firebase Admin Initialized: {bool(firebase_admin._apps)}")

    # 3. Dispatch FCM Push
    if not device_token:
        print("❌ CRITICAL: FCM push skipped because device_token is None or empty.")
    elif not firebase_admin._apps:
        print("❌ CRITICAL: FCM push skipped because firebase_admin is NOT initialized (_apps is empty).")
    else:
        try:
            print("3. Building FCM Message Payload...")
            fcm_message = messaging.Message(
                data={
                    "title": str(title),
                    "message": str(message),
                    "notification_id": str(notification.id),
                    "type": str(notification_type),
                    **{k: str(v) for k, v in metadata.items()}
                },
                token=device_token,
                android=messaging.AndroidConfig(
                    priority='high'
                )
            )
            response = messaging.send(fcm_message)
            print(f"✅ FCM Message sent successfully! Firebase Response ID: {response}")
        except Exception as e:
            print(f"❌ FCM Push failed with Exception: {type(e).__name__} - {e}")

    print("--- [FCM DEBUG END] ---\n")
    return notification
import os
import logging
import firebase_admin
from firebase_admin import credentials, auth
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework import authentication, exceptions

logger = logging.getLogger(__name__)
User = get_user_model()

# --- Firebase Initialization ---
cred_path = os.path.join(settings.BASE_DIR, 'firebase-key.json')

if not firebase_admin._apps:
    if os.path.exists(cred_path):
        cred = credentials.Certificate(cred_path)
        firebase_admin.initialize_app(cred)
        logger.info(f"Firebase Admin SDK initialized using JSON key at: {cred_path}")
    else:
        firebase_admin.initialize_app()
        logger.info("Firebase Admin SDK initialized using default environment credentials.")


# --- Authentication Class ---
class FirebaseAuthentication(authentication.BaseAuthentication):
    """
    Validates Firebase ID Tokens and attaches current app context (request.app_client).
    Expects headers:
        Authorization: Bearer <FIREBASE_ID_TOKEN>
        X-App-Client: zuru-client | zuru-provider
    """
    def authenticate(self, request):
        auth_header = request.META.get('HTTP_AUTHORIZATION')
        app_client = request.META.get('HTTP_X_APP_CLIENT')  # 'zuru-client' or 'zuru-provider'

        if not auth_header or not auth_header.startswith('Bearer '):
            return None

        if not app_client or app_client not in ['zuru-client', 'zuru-provider']:
            logger.warning("[FirebaseAuth] Request missing or invalid 'X-App-Client' header.")
            raise exceptions.AuthenticationFailed(
                "Missing or invalid 'X-App-Client' header. Expected 'zuru-client' or 'zuru-provider'."
            )

        id_token = auth_header.split('Bearer ')[1].strip()

        try:
            decoded_token = auth.verify_id_token(id_token)
            uid = decoded_token['uid']
            email = decoded_token.get('email', '')

            user, created = User.objects.get_or_create(
                username=uid,
                defaults={'email': email}
            )

            if created:
                logger.info(f"[FirebaseAuth] New Django user created for UID: {uid}")

            # Attach app context to request
            request.app_client = app_client
            return (user, None)

        except (exceptions.PermissionDenied, exceptions.AuthenticationFailed) as e:
            raise e
        except Exception as e:
            logger.error(f"[FirebaseAuth] Token validation error: {str(e)}")
            raise exceptions.AuthenticationFailed(f'Invalid or expired Firebase token: {str(e)}')
from firebase_admin import auth
from rest_framework import authentication, exceptions
from django.contrib.auth.models import User

class FirebaseAuthentication(authentication.BaseAuthentication):
    """
    Custom authentication class for DRF that validates Firebase ID Tokens.
    Expects header: Authorization: Bearer <FIREBASE_ID_TOKEN>
    """
    def authenticate(self, request):
        auth_header = request.META.get('HTTP_AUTHORIZATION')
        
        if not auth_header or not auth_header.startswith('Bearer '):
            return None

        id_token = auth_header.split('Bearer ')[1].strip()

        try:
            # Verify token with Firebase Admin SDK (uses app initialized in apps.py)
            decoded_token = auth.verify_id_token(id_token)
            uid = decoded_token['uid']
            email = decoded_token.get('email', '')

            # Retrieve or automatically create local Django user corresponding to Firebase UID
            user, _ = User.objects.get_or_create(
                username=uid,
                defaults={'email': email}
            )

            return (user, None)

        except Exception as e:
            raise exceptions.AuthenticationFailed(f'Invalid or expired Firebase token: {str(e)}')

            
# import os
# import firebase_admin
# from firebase_admin import auth, credentials
# from rest_framework import authentication, exceptions
# from django.contrib.auth.models import User
# from django.conf import settings

# # Initialize Firebase Admin SDK once when module loads
# cred_path = os.path.join(settings.BASE_DIR, 'firebase-key.json')

# if not firebase_admin._apps:
#     if os.path.exists(cred_path):
#         cred = credentials.Certificate(cred_path)
#         firebase_admin.initialize_app(cred)
#     else:
#         # Fallback for production environments using GOOGLE_APPLICATION_CREDENTIALS env var
#         firebase_admin.initialize_app()


# class FirebaseAuthentication(authentication.BaseAuthentication):
#     """
#     Custom authentication class for DRF that validates Firebase ID Tokens.
#     Expects header: Authorization: Bearer <FIREBASE_ID_TOKEN>
#     """
#     def authenticate(self, request):
#         auth_header = request.META.get('HTTP_AUTHORIZATION')
        
#         if not auth_header or not auth_header.startswith('Bearer '):
#             return None

#         id_token = auth_header.split('Bearer ')[1].strip()

#         try:
#             # Verify token with Firebase Admin SDK
#             decoded_token = auth.verify_id_token(id_token)
#             uid = decoded_token['uid']
#             email = decoded_token.get('email', '')

#             # Retrieve or automatically create local Django user corresponding to Firebase UID
#             user, _ = User.objects.get_or_create(
#                 username=uid,
#                 defaults={'email': email}
#             )

#             return (user, None)

#         except Exception as e:
#             raise exceptions.AuthenticationFailed(f'Invalid or expired Firebase token: {str(e)}')
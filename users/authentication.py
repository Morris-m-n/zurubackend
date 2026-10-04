# import os
# import firebase_admin
# from firebase_admin import auth, credentials

# from django.conf import settings
# from django.contrib.auth.models import User

# from rest_framework import authentication, exceptions, permissions, status
# from rest_framework.response import Response
# from rest_framework.views import APIView

# from .models import UserProfile
# from .serializers import UserProfileSerializer

# # Initialize Firebase Admin SDK once when module loads
# cred_path = os.path.join(settings.BASE_DIR, 'firebase-key.json')

# if not firebase_admin._apps:
#     if os.path.exists(cred_path):
#         cred = credentials.Certificate(cred_path)
#         firebase_admin.initialize_app(cred)
#         print(f"[INFO] Firebase Admin SDK initialized using JSON key at: {cred_path}")
#     else:
#         firebase_admin.initialize_app()
#         print("[INFO] Firebase Admin SDK initialized using default environment credentials.")


# class FirebaseAuthentication(authentication.BaseAuthentication):
#     """
#     Custom DRF authentication class validating Firebase ID Tokens and strict role enforcement.
#     Expects headers:
#         Authorization: Bearer <FIREBASE_ID_TOKEN>
#         X-App-Client: zuru-client | zuru-provider
#     """
#     def authenticate(self, request):
#         auth_header = request.META.get('HTTP_AUTHORIZATION')
#         app_client = request.META.get('HTTP_X_APP_CLIENT')  # 'zuru-client' or 'zuru-provider'

#         print(f"[FirebaseAuth] Request headers received - App-Client: {app_client}")

#         if not auth_header or not auth_header.startswith('Bearer '):
#             print("[FirebaseAuth] Missing or invalid Authorization header scheme.")
#             return None

#         # 1. Require X-App-Client header on every authenticated request
#         if not app_client or app_client not in ['zuru-client', 'zuru-provider']:
#             print("[FirebaseAuth WARNING] Request missing or invalid 'X-App-Client' header.")
#             raise exceptions.AuthenticationFailed(
#                 "Missing or invalid 'X-App-Client' header. Expected 'zuru-client' or 'zuru-provider'."
#             )

#         id_token = auth_header.split('Bearer ')[1].strip()

#         try:
#             # 2. Verify ID token with Firebase Admin
#             decoded_token = auth.verify_id_token(id_token)
#             uid = decoded_token['uid']
#             email = decoded_token.get('email', '')

#             print(f"[FirebaseAuth] Token verified successfully for UID: {uid} (Email: {email})")

#             # 3. Retrieve or create local Django User
#             user, created = User.objects.get_or_create(
#                 username=uid,
#                 defaults={'email': email}
#             )

#             if created:
#                 print(f"[FirebaseAuth] New local Django user created for UID: {uid}")

#             # 4. Enforce role matching if the profile is onboarding-completed
#             if hasattr(user, 'profile') and user.profile.is_profile_complete:
#                 expected_role = 'PROVIDER' if app_client == 'zuru-provider' else 'CLIENT'
#                 actual_role = user.profile.role

#                 print(f"[FirebaseAuth] Role check - App: {app_client} | Expected: {expected_role} | User Has: {actual_role}")

#                 if actual_role != expected_role:
#                     print(
#                         f"[FirebaseAuth WARNING] 403 Forbidden! User {uid} with role '{actual_role}' "
#                         f"attempted to access '{app_client}' app."
#                     )
#                     raise exceptions.PermissionDenied(
#                         f"Access denied: This account is registered as a {user.profile.get_role_display()}."
#                     )

#             return (user, None)

#         except (exceptions.PermissionDenied, exceptions.AuthenticationFailed) as e:
#             raise e
#         except Exception as e:
#             print(f"[FirebaseAuth ERROR] Firebase token validation error: {str(e)}")
#             raise exceptions.AuthenticationFailed(f'Invalid or expired Firebase token: {str(e)}')


# class UserProfileView(APIView):
#     permission_classes = [permissions.IsAuthenticated]

#     def get(self, request):
#         """Returns current profile status and role."""
#         print(f"[UserProfileView] Fetching profile for User: {request.user.username}")

#         try:
#             profile = request.user.profile
#             print(
#                 f"[UserProfileView] Profile found for {request.user.username}. "
#                 f"Role: {profile.role}, IsComplete: {profile.is_profile_complete}"
#             )
#             return Response({
#                 "email": request.user.email,
#                 "firebase_uid": request.user.username,
#                 "role": profile.role,
#                 "is_profile_complete": profile.is_profile_complete,
#                 "full_name": f"{profile.first_name} {profile.last_name}".strip(),
#                 "phone_number": profile.phone_number
#             }, status=status.HTTP_200_OK)

#         except UserProfile.DoesNotExist:
#             print(f"[UserProfileView] Profile missing for User: {request.user.username}. Returning incomplete status.")
#             return Response({
#                 "email": request.user.email,
#                 "firebase_uid": request.user.username,
#                 "is_profile_complete": False,
#                 "role": None
#             }, status=status.HTTP_200_OK)


# class CompleteOnboardingView(APIView):
#     permission_classes = [permissions.IsAuthenticated]

#     def post(self, request):
#         """Creates or updates user profile and binds the requested role."""
#         print(f"[CompleteOnboardingView] Onboarding request received for User: {request.user.username}")
#         print(f"[CompleteOnboardingView] Payload: {request.data}")

#         role_input = request.data.get('role', 'CLIENT').upper()
#         if role_input not in ['CLIENT', 'PROVIDER']:
#             print(f"[CompleteOnboardingView WARNING] Invalid role input attempted: '{role_input}'")
#             return Response({"error": "Invalid role specified."}, status=status.HTTP_400_BAD_REQUEST)

#         profile, created = UserProfile.objects.get_or_create(
#             user=request.user,
#             defaults={
#                 'firebase_uid': request.user.username,
#                 'role': role_input
#             }
#         )

#         if created:
#             print(f"[CompleteOnboardingView] Created new UserProfile with initial role: {role_input}")
#         else:
#             print(f"[CompleteOnboardingView] Updating existing UserProfile for role: {profile.role}")

#         # Update profile details
#         profile.first_name = request.data.get('first_name', profile.first_name)
#         profile.last_name = request.data.get('last_name', profile.last_name)
#         profile.phone_number = request.data.get('phone_number', profile.phone_number)
#         profile.country = request.data.get('country', profile.country)

#         if role_input == 'PROVIDER':
#             profile.business_name = request.data.get('business_name', profile.business_name)

#         profile.is_profile_complete = True
#         profile.save()

#         print(f"[CompleteOnboardingView] Profile successfully saved and completed for UID: {request.user.username}")

#         return Response({
#             "message": "Onboarding completed successfully!",
#             "role": profile.role,
#             "is_profile_complete": True
#         }, status=status.HTTP_200_OK)
from urllib.parse import parse_qs
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
import firebase_admin
from firebase_admin import auth

User = get_user_model()

@database_sync_to_async
def get_user_from_firebase_token(token_key):
    try:
        decoded_token = auth.verify_id_token(token_key)
        uid = decoded_token.get("uid")
        user = User.objects.get(profile__firebase_uid=uid)
        print(f"[AUTH SUCCESS] Firebase UID: {uid} -> User ID: {user.id} ({user.email})")
        return user
    except Exception as e:
        print(f"[AUTH ERROR] Token validation failed: {e}")
        return AnonymousUser()


class JWTAuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        query_string = scope.get("query_string", b"").decode("utf-8")
        query_params = parse_qs(query_string)

        token = query_params.get("token", [None])[0]

        if token:
            print(f"[AUTH HANDSHAKE] Incoming token length: {len(token)}")
            scope["user"] = await get_user_from_firebase_token(token)
        else:
            print("[AUTH WARNING] No token provided in WebSocket query string!")
            scope["user"] = AnonymousUser()

        return await self.app(scope, receive, send)
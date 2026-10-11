# (To stop or uninstall the service later, run .\redis-server.exe --service-stop and .\redis-server.exe --service-uninstall.)



from urllib.parse import parse_qs
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from rest_framework_simplejwt.tokens import AccessToken
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

User = get_user_model()

@database_sync_to_async
def get_user_from_jwt(token_key):
    """
    Validates the SimpleJWT access token and retrieves the associated User instance.
    """
    try:
        # Validate signature and expiration
        access_token = AccessToken(token_key)
        user_id = access_token.get("user_id")
        
        # Retrieve user asynchronously from database
        return User.objects.get(id=user_id)
    except (InvalidToken, TokenError, User.DoesNotExist):
        return AnonymousUser()


class JWTAuthMiddleware:
    """
    Custom ASGI Middleware for Django Channels that extracts a SimpleJWT access token
    from the URL query parameters and populates scope['user'].
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # Extract query string from scope
        query_string = scope.get("query_string", b"").decode("utf-8")
        query_params = parse_qs(query_string)

        # Get token from query parameter: ?token=<JWT_ACCESS_TOKEN>
        token = query_params.get("token", [None])[0]

        if token:
            scope["user"] = await get_user_from_jwt(token)
        else:
            scope["user"] = AnonymousUser()

        return await self.app(scope, receive, send)
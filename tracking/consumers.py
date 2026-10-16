import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from django.utils import timezone
from django.conf import settings
import redis.asyncio as aioredis

import redis.asyncio as aioredis
from django.conf import settings

REDIS_URL = getattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0")

# Standalone Redis client for GEO operations
redis_client = aioredis.from_url(
    REDIS_URL,
    protocol=2,
    decode_responses=True
)

class DriverLocationConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        self.user = self.scope.get("user")
        print(f"[WS CONNECT ATTEMPT] User: {self.user} (Is Authenticated: {not self.user.is_anonymous})")

        if not self.user or self.user.is_anonymous:
            print("[WS REJECTED] Anonymous user attempted connection (Code 4001)")
            await self.close(code=4001)
            return

        self.is_provider = await self.check_provider_status(self.user)
        print(f"[WS PROVIDER CHECK] User ID {self.user.id} is_provider_approved: {self.is_provider}")

        if not self.is_provider:
            print("[WS REJECTED] User is not an active provider (Code 4003)")
            await self.close(code=4003)
            return

        self.ride_id = self.scope['url_route']['kwargs'].get('ride_id', None)
        self.ride_group_name = f'ride_{self.ride_id}' if self.ride_id else None

        if self.ride_group_name:
            await self.channel_layer.group_add(self.ride_group_name, self.channel_name)

        await self.channel_layer.group_add('active_drivers', self.channel_name)
        await self.accept()
        print(f"[WS CONNECTED] Driver {self.user.email} joined active_drivers group.")

    async def disconnect(self, close_code):
        print(f"[WS DISCONNECTED] Close code: {close_code}")
        if hasattr(self, 'ride_group_name') and self.ride_group_name:
            await self.channel_layer.group_discard(self.ride_group_name, self.channel_name)
        await self.channel_layer.group_discard('active_drivers', self.channel_name)

    async def receive(self, text_data):
        print(f"[WS INCOMING FRAME] Raw: {text_data}")
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            print("[WS ERROR] Invalid JSON payload")
            return

        latitude = data.get('latitude')
        longitude = data.get('longitude')
        heading = data.get('heading', 0.0)
        speed = data.get('speed', 0.0)

        if latitude is None or longitude is None:
            print("[WS WARNING] Missing latitude or longitude in payload")
            return

        provider_id = await self.get_provider_id(self.user)
        if not provider_id:
            print(f"[WS ERROR] Could not resolve provider_id for user {self.user.id}")
            return

        try:
            res = await redis_client.geoadd(
                "drivers_locations",
                (float(longitude), float(latitude), str(provider_id))
            )
            print(f"[REDIS GEOADD SUCCESS] Key: 'drivers_locations' | Provider: {provider_id} | Coords: ({longitude}, {latitude}) | Result: {res}")
        except Exception as e:
            print(f"[REDIS GEOADD ERROR] Write failed: {e}")

        payload = {
            'type': 'location_update',
            'provider_id': str(provider_id),
            'latitude': latitude,
            'longitude': longitude,
            'heading': heading,
            'speed': speed,
            'timestamp': timezone.now().isoformat()
        }

        if self.ride_group_name:
            await self.channel_layer.group_send(self.ride_group_name, payload)

        await self.channel_layer.group_send('active_drivers', payload)

    async def location_update(self, event):
        await self.send(text_data=json.dumps({
            'provider_id': event['provider_id'],
            'latitude': event['latitude'],
            'longitude': event['longitude'],
            'heading': event['heading'],
            'speed': event['speed'],
            'timestamp': event['timestamp']
        }))

    @database_sync_to_async
    def check_provider_status(self, user) -> bool:
        if hasattr(user, 'profile') and user.profile.is_provider:
            return user.profile.is_provider_approved
        return False

    @database_sync_to_async
    def get_provider_id(self, user):
        if hasattr(user, 'profile') and hasattr(user.profile, 'provider_profile'):
            return user.profile.provider_profile.id
        return None
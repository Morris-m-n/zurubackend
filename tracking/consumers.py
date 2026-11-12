import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from django.db.models import Q
from django.utils import timezone
from django.conf import settings
import redis.asyncio as aioredis

from bookings.models import TripLeg  # Adjust app name to where TripLeg is defined

REDIS_URL = getattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0")

# Standalone Redis client for GEO operations
redis_client = aioredis.from_url(
    REDIS_URL,
    protocol=2,
    decode_responses=True
)


class DriverLocationConsumer(AsyncWebsocketConsumer):
    """
    Write/Broadcast WebSocket consumer for the Zuru Provider (driver) app.

    Receives live GPS telemetry from active providers, updates Redis GEO spatial
    indexing (`drivers_locations`), and fans out coordinates to:
      1. `active_drivers`: General map discovery for nearby riders.
      2. `ride_{leg.id}`: Dedicated private room for any `IN_PROGRESS` ride leg
         assigned to this driver.
    """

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

        self.provider_id = await self.get_provider_id(self.user)
        self.ride_id = self.scope['url_route']['kwargs'].get('ride_id', None)
        self.ride_group_name = f'ride_{self.ride_id}' if self.ride_id else None

        if self.ride_group_name:
            await self.channel_layer.group_add(self.ride_group_name, self.channel_name)

        await self.channel_layer.group_add('active_drivers', self.channel_name)
        await self.accept()
        print(f"[WS CONNECTED] Driver {self.user.email} (Provider: {self.provider_id}) joined active_drivers group.")

    async def disconnect(self, close_code):
        print(f"[WS DISCONNECTED] Close code: {close_code}")
        if hasattr(self, 'ride_group_name') and self.ride_group_name:
            await self.channel_layer.group_discard(self.ride_group_name, self.channel_name)
        await self.channel_layer.group_discard('active_drivers', self.channel_name)

        # Clean up stale driver coordinates from Redis GEO set when socket closes
        if getattr(self, 'provider_id', None):
            try:
                await redis_client.zrem("drivers_locations", str(self.provider_id))
                print(f"[REDIS ZREM SUCCESS] Removed offline provider {self.provider_id} from 'drivers_locations'")
            except Exception as e:
                print(f"[REDIS ZREM ERROR] Cleanup failed: {e}")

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

        provider_id = getattr(self, 'provider_id', None) or await self.get_provider_id(self.user)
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

        # 1. Broadcast to general nearby drivers map
        await self.channel_layer.group_send('active_drivers', payload)

        # 2. Broadcast to specific active ride room (`ride_{leg.id}`):
        #    Checks URL route `ride_id`, optional JSON `leg_id`/`ride_id`, or active DB `IN_PROGRESS` leg
        active_leg_id = (
            self.ride_id
            or data.get('leg_id')
            or data.get('ride_id')
            or await self.get_active_ride_leg_id(provider_id)
        )

        if active_leg_id:
            ride_room = f'ride_{active_leg_id}'
            await self.channel_layer.group_send(ride_room, payload)
            print(f"[WS RIDE BROADCAST] Sent location to {ride_room}")

    async def location_update(self, event):
        await self.send(text_data=json.dumps({
            'event': 'location_update',
            'provider_id': event['provider_id'],
            'latitude': event['latitude'],
            'longitude': event['longitude'],
            'heading': event['heading'],
            'speed': event['speed'],
            'timestamp': event['timestamp']
        }))

    async def leg_status_update(self, event):
        """
        Handles `leg_status_update` events if the driver socket is also subscribed
        to `ride_{leg.id}` via `ws/tracking/{ride_id}/`.
        """
        await self.send(text_data=json.dumps({
            'event': 'leg_status_update',
            'leg_id': event['leg_id'],
            'status': event['status'],
            'pillar': event.get('pillar'),
            'booking_status': event.get('booking_status'),
            'message': event.get('message', '')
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

    @database_sync_to_async
    def get_active_ride_leg_id(self, provider_id):
        """
        Finds the ID of any currently `IN_PROGRESS` ride `TripLeg` where this
        provider is either the direct leg provider or the delegated assigned driver.
        """
        in_progress_legs = TripLeg.objects.filter(
            pillar=TripLeg.Pillar.RIDE,
            status=TripLeg.Status.IN_PROGRESS,
        )

        for leg in in_progress_legs:
            if leg.provider_id == provider_id:
                return str(leg.id)

            # `leg.service` is a GenericForeignKey, so check `assigned_driver` in Python
            assigned_driver = getattr(leg.service, "assigned_driver", None)
            if assigned_driver and assigned_driver.id == provider_id:
                return str(leg.id)

        return None
import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from bookings.models import TripLeg  # Adjust app name to where TripLeg is defined


class ClientTrackingConsumer(AsyncWebsocketConsumer):
    """
    Read-only WebSocket consumer for the Zuru client (rider) app.

    Every authenticated client socket automatically joins:
      - `user_{user.id}`: Personal lifecycle channel for instant `leg_status_update` events
        (ACCEPTED, IN_PROGRESS, COMPLETED) regardless of which map view is currently active.

    Plus one of:
      - `active_drivers` (`ws/client/tracking/`): General nearby driver locations on the home map.
      - `ride_{leg_id}` (`ws/client/tracking/{ride_id}/`): Dedicated telemetry stream for an active ride.
    """

    async def connect(self):
        self.user = self.scope.get("user")
        if not self.user or self.user.is_anonymous:
            print("[CLIENT WS REJECTED] Anonymous user attempted connection (Code 4001)")
            await self.close(code=4001)
            return

        self.ride_id = self.scope["url_route"]["kwargs"].get("ride_id", None)

        if self.ride_id:
            has_access = await self.verify_customer_leg_access(self.user, self.ride_id)
            if not has_access:
                print(f"[CLIENT WS REJECTED] User {self.user.id} does not own leg {self.ride_id} (Code 4003)")
                await self.close(code=4003)
                return
            self.group_name = f"ride_{self.ride_id}"
        else:
            self.group_name = "active_drivers"

        # Personal user channel so lifecycle events (started/completed) arrive immediately
        self.user_group_name = f"user_{self.user.id}"

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.channel_layer.group_add(self.user_group_name, self.channel_name)
        await self.accept()
        print(
            f"[CLIENT WS CONNECTED] User {self.user.email} subscribed to "
            f"{self.group_name} & {self.user_group_name}"
        )

    async def disconnect(self, close_code):
        print(f"[CLIENT WS DISCONNECTED] Close code: {close_code}")
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
        if hasattr(self, "user_group_name"):
            await self.channel_layer.group_discard(self.user_group_name, self.channel_name)

    async def receive(self, text_data):
        """
        Intentionally a no-op: the client app is strictly a passive listener.
        """
        pass

    async def location_update(self, event):
        """
        Forwards real-time driver GPS telemetry down the WebSocket to the client app.
        """
        await self.send(text_data=json.dumps({
            "event": "location_update",
            "provider_id": event["provider_id"],
            "latitude": event["latitude"],
            "longitude": event["longitude"],
            "heading": event["heading"],
            "speed": event["speed"],
            "timestamp": event["timestamp"],
        }))

    async def leg_status_update(self, event):
        """
        Forwards trip lifecycle transitions (`ACCEPTED`, `IN_PROGRESS`, `COMPLETED`)
        from `user_{user.id}` or `ride_{leg.id}` directly to the client app.
        """
        await self.send(text_data=json.dumps({
            "event": "leg_status_update",
            "leg_id": event["leg_id"],
            "booking_id": event.get("booking_id"),
            "booking_reference": event.get("booking_reference"),
            "provider_id": event.get("provider_id"),
            "status": event["status"],
            "pillar": event.get("pillar"),
            "booking_status": event.get("booking_status"),
            "message": event.get("message", ""),
        }))

    @database_sync_to_async
    def verify_customer_leg_access(self, user, leg_id) -> bool:
        return TripLeg.objects.filter(
            id=leg_id,
            booking__customer=user,
        ).exists()
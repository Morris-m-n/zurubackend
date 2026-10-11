import json
from channels.generic.websocket import AsyncWebsocketConsumer

class RideTrackingConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        # Verify authenticated user from scope
        user = self.scope.get("user")
        
        if not user or user.is_anonymous:
            # Reject connection if token is missing or invalid
            await self.close(code=4001)
            return

        self.ride_id = self.scope['url_route']['kwargs']['ride_id']
        self.room_group_name = f'ride_{self.ride_id}'

        await self.channel_layer.group_add(
            self.room_group_name,
            self.channel_name
        )
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, 'room_group_name'):
            await self.channel_layer.group_discard(
                self.room_group_name,
                self.channel_name
            )

    async def receive(self, text_data):
        data = json.loads(text_data)
        
        latitude = data.get('latitude')
        longitude = data.get('longitude')
        heading = data.get('heading', 0)

        await self.channel_layer.group_send(
            self.room_group_name,
            {
                'type': 'location_update',
                'latitude': latitude,
                'longitude': longitude,
                'heading': heading,
                'sender_id': self.scope['user'].id
            }
        )

    async def location_update(self, event):
        await self.send(text_data=json.dumps({
            'latitude': event['latitude'],
            'longitude': event['longitude'],
            'heading': event['heading'],
            'sender_id': event['sender_id']
        }))
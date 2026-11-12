from django.urls import re_path
from . import consumers
from . import clientTrackingConsumer

websocket_urlpatterns = [
    # General driver location broadcast / listener
    re_path(r'ws/driver/location/$', consumers.DriverLocationConsumer.as_asgi()),
    # Ride-specific tracking route
    re_path(r'ws/tracking/(?P<ride_id>[\w-]+)/$', consumers.DriverLocationConsumer.as_asgi()),

    # Client app ONLY (read-only listener for nearby drivers or an active ride)
    re_path(r"ws/client/tracking/$", clientTrackingConsumer.ClientTrackingConsumer.as_asgi()),
    re_path(r"ws/client/tracking/(?P<ride_id>[\w-]+)/$", clientTrackingConsumer.ClientTrackingConsumer.as_asgi()),
]
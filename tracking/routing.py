from django.urls import re_path
from . import consumers

websocket_urlpatterns = [
    # General driver location broadcast / listener
    re_path(r'ws/driver/location/$', consumers.DriverLocationConsumer.as_asgi()),
    # Ride-specific tracking route
    re_path(r'ws/tracking/(?P<ride_id>[\w-]+)/$', consumers.DriverLocationConsumer.as_asgi()),
]
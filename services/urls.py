import os
import mimetypes
from django.conf import settings
from django.http import Http404
from django.urls import path, re_path, include
from django.views.decorators.csrf import csrf_exempt
from rest_framework.routers import DefaultRouter
from ranged_fileresponse import RangedFileResponse

from search.views import GlobalSearchView, NearbyServicesView
from .views import (
    StayServiceViewSet,
    RideServiceViewSet,
    GoServiceViewSet,
    ServiceMediaViewSet,
    AreaServicesViewSet,
    ProviderServicesSummaryView,
    PublicServiceDetailView,
    ExploreFeedView,
    WishlistViewSet,
)

@csrf_exempt
def media_stream_view(request, path):
    """
    Serves static media files using HTTP Byte-Range requests (HTTP 206 Partial Content).
    Enables ExoPlayer to request small chunks and stream instantly.
    """
    file_path = os.path.join(settings.MEDIA_ROOT, path)
    if not os.path.exists(file_path):
        raise Http404("Media file not found")

    content_type, _ = mimetypes.guess_type(file_path)
    content_type = content_type or "application/octet-stream"

    response = RangedFileResponse(
        request, 
        open(file_path, "rb"), 
        content_type=content_type
    )
    return response

# Set up DRF router for ViewSets
router = DefaultRouter()
router.register(r"stays", StayServiceViewSet, basename="stay-service")
router.register(r"rides", RideServiceViewSet, basename="ride-service")
router.register(r"gos", GoServiceViewSet, basename="go-service")
router.register(r"media", ServiceMediaViewSet, basename="service-media")
router.register(r"area", AreaServicesViewSet, basename="area-services")
router.register(r"wishlists", WishlistViewSet, basename="wishlist")

urlpatterns = [
    # Explore feed endpoint for consumer discovery
    path("explore/", ExploreFeedView.as_view(), name="explore-feed"),  # 👈 Added route

    # Global Homepage Map & Bottom Sheet Search
    path("search/", GlobalSearchView.as_view(), name="global-search"),
    path("nearby/", NearbyServicesView.as_view(), name="nearby-services"),

    # Match ONLY static media file GET requests
    re_path(r"^services/media/(?P<path>.*\..+)$", media_stream_view, name="media-stream"),
    
    # Provider summary endpoint
    path("provider/my-services/", ProviderServicesSummaryView.as_view(), name="my-services-summary"),

    path("detail/<uuid:service_id>/", PublicServiceDetailView.as_view(), name="public-service-detail"),

    # API endpoints handled by DRF Router (must be last)
    path("", include(router.urls)),
]
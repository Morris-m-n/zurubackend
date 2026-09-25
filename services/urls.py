from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import StayServiceViewSet, RideServiceViewSet, GoServiceViewSet, ServiceMediaViewSet, ProviderServicesSummaryView

router = DefaultRouter()
router.register(r'stays', StayServiceViewSet, basename='stay-service')
router.register(r'rides', RideServiceViewSet, basename='ride-service')
router.register(r'gos', GoServiceViewSet, basename='go-service')
router.register(r'media', ServiceMediaViewSet, basename='service-media')

urlpatterns = [
    path('', include(router.urls)),
    path('provider/my-services/', ProviderServicesSummaryView.as_view(), name='my-services-summary'),
]
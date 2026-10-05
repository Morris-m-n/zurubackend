# from django.urls import path, include
# from rest_framework.routers import DefaultRouter
# from services.views import StayServiceViewSet, RideServiceViewSet, GoServiceViewSet
# from search.views import GlobalSearchView

# router = DefaultRouter()
# router.register(r'stays', StayServiceViewSet, basename='stay-service')
# router.register(r'rides', RideServiceViewSet, basename='ride-service')
# router.register(r'go', GoServiceViewSet, basename='go-service')

# urlpatterns = [
#     # Global Homepage Map & Bottom Sheet Search
#     path('search/', GlobalSearchView.as_view(), name='global-search'),
    
#     # Standard CRUD endpoints
#     path('', include(router.urls)),
# ]
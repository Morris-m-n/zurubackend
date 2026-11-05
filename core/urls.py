from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('portal/', include('admin_portal.urls')),

    # 1. SPECIFIC SUB-APP ROUTES MUST COME FIRST:
    path('api/users/', include('users.urls')),
    path('api/notifications/', include(('notifications.urls', 'notifications'), namespace='notifications')),
    path('api/providers/', include('providers.urls')),
    path('api/services/', include('services.urls')),
    path('api/bookings/', include(('bookings.urls', 'bookings'), namespace='bookings')),
    path('api/wallets/', include(('wallets.urls', 'wallets'), namespace='wallets')),

    # 2. CATCH-ALL API ROUTE MUST BE AT THE VERY BOTTOM:
    path('api/', include('api.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
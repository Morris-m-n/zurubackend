# notifications/urls.py
from django.urls import path
from .views import (
    NotificationListView,
    UnreadNotificationCountView,
    MarkNotificationReadView,
)

app_name = 'notifications'

urlpatterns = [
    # GET /api/notifications/
    path(
        '', 
        NotificationListView.as_view(), 
        name='notification-list'
    ),
    
    # GET /api/notifications/unread-count/
    path(
        'unread-count/', 
        UnreadNotificationCountView.as_view(), 
        name='unread-count'
    ),
    
    # POST /api/notifications/read-all/
    path(
        'read-all/', 
        MarkNotificationReadView.as_view(), 
        name='mark-all-read'
    ),
    
    # POST /api/notifications/<id>/read/
    path(
        '<int:notification_id>/read/', 
        MarkNotificationReadView.as_view(), 
        name='mark-single-read'
    ),
]
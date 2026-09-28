from django.shortcuts import render

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import Notification
from .serializers import NotificationSerializer


class NotificationListView(generics.ListAPIView):
    """Fetch paginated notifications for the authenticated user."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = NotificationSerializer

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user)


class UnreadNotificationCountView(APIView):
    """Returns total unread count (useful for badge counters)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        count = Notification.objects.filter(
            recipient=request.user, is_read=False
        ).count()
        return Response({'unread_count': count}, status=status.HTTP_200_OK)


class MarkNotificationReadView(APIView):
    """Mark single or all notifications as read."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, notification_id=None):
        if notification_id:
            updated = Notification.objects.filter(
                id=notification_id, recipient=request.user
            ).update(is_read=True)
            if not updated:
                return Response(
                    {'error': 'Notification not found'},
                    status=status.HTTP_404_NOT_FOUND,
                )
        else:
            # Mark all as read
            Notification.objects.filter(
                recipient=request.user, is_read=False
            ).update(is_read=True)

        return Response({'status': 'success'}, status=status.HTTP_200_OK)

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from users.models import UserProfile  # Adjust import based on your app structure

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def update_fcm_token(request):
    fcm_token = request.data.get('fcm_token')
    
    if not fcm_token:
        return Response({'error': 'fcm_token is required'}, status=status.HTTP_400_BAD_REQUEST)
        
    # Safely fetch or initialize profile to prevent RelatedObjectDoesNotExist crashes
    profile, created = UserProfile.objects.get_or_create(user=request.user)
    profile.fcm_token = fcm_token
    profile.save(update_fields=['fcm_token'])
    
    return Response({'status': 'FCM token updated successfully'}, status=status.HTTP_200_OK)
    

# @api_view(['POST'])
# @permission_classes([IsAuthenticated])
# def update_fcm_token(request):
#     fcm_token = request.data.get('fcm_token')
    
#     if not fcm_token:
#         return Response({'error': 'fcm_token is required'}, status=400)
        
#     profile = request.user.profile
#     profile.fcm_token = fcm_token
#     profile.save(update_fields=['fcm_token'])
    
#     return Response({'status': 'FCM token updated successfully'})
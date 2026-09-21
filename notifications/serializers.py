# notifications/serializers.py
from rest_framework import serializers
from .models import Notification, NotificationType
from providers.models import OrganizationInvitation  # Adjust import path based on your app structure


class NotificationSerializer(serializers.ModelSerializer):
    metadata = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            'id',
            'title',
            'message',
            'notification_type',
            'is_read',
            'metadata',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at']

    def get_metadata(self, obj):
        metadata = obj.metadata or {}

        if (
            obj.notification_type == NotificationType.TEAM_INVITATION
            or 'invitation_id' in metadata
        ):
            invitation_id = metadata.get('invitation_id')
            if invitation_id:
                try:
                    invitation = OrganizationInvitation.objects.get(id=invitation_id)
                    return {**metadata, 'status': invitation.status}
                except (OrganizationInvitation.DoesNotExist, ValueError):
                    return {**metadata, 'status': 'REVOKED'}

        return metadata
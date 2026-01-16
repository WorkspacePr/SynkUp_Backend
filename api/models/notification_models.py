"""
Notification Models
User notification system
"""
from django.db import models


class Notifications(models.Model):
    """Model representing notifications sent to users."""

    notification_id = models.IntegerField(primary_key=True)  # Unique notification identifier
    user = models.ForeignKey('Users', on_delete=models.CASCADE)  # Linked user
    message = models.CharField(max_length=255)  # Notification text
    status = models.CharField(max_length=50, blank=True, null=True)  # Read/unread or similar state
    created_at = models.CharField(max_length=255)  # Creation timestamp (stored as string)

    class Meta:
        db_table = 'notifications'  # Database table name

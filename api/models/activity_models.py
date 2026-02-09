"""
Activity Models
Activity logging and audit trail
"""
from django.db import models


class ActivityLogs(models.Model):
    """Stores user activity logs for audit tracking."""

    log_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)  # User performing the action
    action = models.CharField(max_length=255)  # Description of activity
    log_type = models.CharField(max_length=50, blank=True, null=True)  # Optional category/type
    timestamp = models.CharField(max_length=255)  # When the action occurred
    ip_address = models.CharField(max_length=255, blank=True, null=True)  # Source IP (optional)

    class Meta:
        db_table = 'activity_logs'

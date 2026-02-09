"""
Invitation Models
Organization invitation system
"""
from django.db import models


class Invitations(models.Model):
    """Tracks invitations sent to potential organization members."""

    invite_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)  # Organization sending the invite
    invited_email = models.CharField(max_length=255)  # Recipient email
    invited_by = models.ForeignKey('Users', on_delete=models.CASCADE)  # User who sent the invite
    status = models.CharField(max_length=255)  # e.g., pending, accepted
    created_at = models.CharField(max_length=255)  # Timestamp of invitation

    class Meta:
        db_table = 'invitations'

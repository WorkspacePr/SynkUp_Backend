"""
Support Models
Customer support ticket system
"""
from django.db import models


class SupportTickets(models.Model):
    """Support ticket management"""
    
    ticket_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    subject = models.CharField(max_length=255)
    message = models.TextField()
    status = models.CharField(max_length=50, blank=True, null=True)
    created_at = models.CharField(max_length=255)
    resolved_by = models.ForeignKey('Users', on_delete=models.SET_NULL, null=True, blank=True, related_name='resolved_tickets')
    
    class Meta:
        db_table = 'support_tickets'
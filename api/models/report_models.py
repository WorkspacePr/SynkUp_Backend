"""
Report Models
Report generation and management
"""
from django.db import models


class Reports(models.Model):
    """Generated reports"""
    
    report_id = models.IntegerField(primary_key=True)
    generated_by = models.ForeignKey('Users', on_delete=models.CASCADE)
    report_type = models.CharField(max_length=255, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=255, blank=True, null=True)
    reviewed_by = models.ForeignKey('Users', on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_reports')
    
    class Meta:
        db_table = 'reports'
"""
System Models
System health monitoring and configuration
"""
from django.db import models


class SystemHealth(models.Model):
    """System health monitoring"""
    
    health_id = models.BigAutoField(primary_key=True)
    service_name = models.CharField(max_length=255)
    status = models.CharField(max_length=255)
    last_checked = models.CharField(max_length=255)
    uptime_percentage = models.FloatField(blank=True, null=True)
    
    class Meta:
        db_table = 'system_health'


class SystemConfigurations(models.Model):
    """Global system configuration settings"""
    
    config_id = models.IntegerField(primary_key=True)
    key = models.CharField(max_length=255, unique=True)
    value = models.TextField()
    description = models.TextField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'system_configurations'
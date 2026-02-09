"""
Module Models
System modules and features
"""
from django.db import models


class Modules(models.Model):
    """Represents system modules/features."""

    module_id = models.IntegerField(primary_key=True)  # Unique module identifier
    module_name = models.CharField(max_length=255)  # Module title/name
    description = models.TextField(blank=True, null=True)  # Optional module details
    is_active = models.BooleanField(default=True)  # Indicates if module is enabled
    created_at = models.DateTimeField(auto_now_add=True)  # Auto-timestamp on creation
    updated_at = models.DateTimeField(auto_now=True)  # Auto-timestamp on update

    class Meta:
        db_table = 'modules'

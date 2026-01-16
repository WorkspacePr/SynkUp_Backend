"""
Permission Models
Role-based access control models
"""
from django.db import models


class Roles(models.Model):
    """User roles definition"""
    
    role_id = models.BigAutoField(primary_key=True)
    role_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'roles'


class Permissions(models.Model):
    """Available permissions"""
    
    permission_id = models.BigAutoField(primary_key=True)
    permission_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'permissions'


class RolePermissions(models.Model):
    """Many-to-many relationship between roles and permissions"""
    
    role = models.ForeignKey(Roles, on_delete=models.CASCADE)
    permission = models.ForeignKey(Permissions, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'role_permissions'
        unique_together = ('role', 'permission')
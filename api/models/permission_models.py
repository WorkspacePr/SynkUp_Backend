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


class PlatformRole(models.Model):
    """Platform-level roles for SAFS actors."""

    role_id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        db_table = 'platform_roles'
        ordering = ['name']


class PlatformPermission(models.Model):
    """Platform-level permissions for non-tenant actors."""

    permission_id = models.BigAutoField(primary_key=True)
    code = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        db_table = 'platform_permissions'
        ordering = ['code']


class PlatformRolePermission(models.Model):
    """Permissions granted to a platform role."""

    role = models.ForeignKey(
        PlatformRole,
        on_delete=models.CASCADE,
        related_name='role_permissions'
    )
    permission = models.ForeignKey(
        PlatformPermission,
        on_delete=models.CASCADE,
        related_name='permission_roles'
    )

    class Meta:
        db_table = 'platform_role_permissions'
        unique_together = ('role', 'permission')


class PlatformUserRole(models.Model):
    """Role assignments for platform users who are not tenant-scoped."""

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE,
        related_name='platform_role_assignments'
    )
    role = models.ForeignKey(
        PlatformRole,
        on_delete=models.CASCADE,
        related_name='user_assignments'
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'platform_user_roles'
        unique_together = ('user', 'role')


class OrganizationPermission(models.Model):
    """Tenant-level permissions for ASFS actors."""

    permission_id = models.BigAutoField(primary_key=True)
    code = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        db_table = 'organization_permissions'
        ordering = ['code']

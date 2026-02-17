from rest_framework import permissions
from .models import OrganizationUsers, RolePermissions
from rest_framework.permissions import BasePermission

class IsSystemAdmin(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_superuser

class IsOrganizationMember(permissions.BasePermission):
    """
    Check if user is a member of the organization
    """
    def has_object_permission(self, request, view, obj):
        # Get organization from object
        if hasattr(obj, 'organization'):
            org = obj.organization
        elif hasattr(obj, 'organization_id'):
            org_id = obj.organization_id
            return OrganizationUsers.objects.filter(
                organization_id=org_id,
                user=request.user
            ).exists()
        else:
            return False
        
        return OrganizationUsers.objects.filter(
            organization=org,
            user=request.user
        ).exists()


class IsOrganizationAdmin(permissions.BasePermission):
    """
    Check if user is an admin of the organization
    """
    def has_object_permission(self, request, view, obj):
        if hasattr(obj, 'organization'):
            org = obj.organization
        elif hasattr(obj, 'organization_id'):
            org_id = obj.organization_id
            return OrganizationUsers.objects.filter(
                organization_id=org_id,
                user=request.user,
                role_in_org='admin'
            ).exists()
        else:
            return False
        
        return OrganizationUsers.objects.filter(
            organization=org,
            user=request.user,
            role_in_org='admin'
        ).exists()


class HasRolePermission(permissions.BasePermission):
    """
    Check if user has specific permission based on their role
    """
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        
        if request.user.is_superuser:
            return True
        
        # Get required permission from view
        required_permission = getattr(view, 'required_permission', None)
        if not required_permission:
            return True
        
        # Check if user's role has the required permission
        if request.user.role:
            return RolePermissions.objects.filter(
                role=request.user.role,
                permission__permission_name=required_permission
            ).exists()
        
        return False


class IsOwnerOrReadOnly(permissions.BasePermission):
    """
    Object-level permission to only allow owners to edit
    """
    def has_object_permission(self, request, view, obj):
        # Read permissions are allowed for any request
        if request.method in permissions.SAFE_METHODS:
            return True
        
        # Write permissions only for owner
        return obj.user == request.user


class IsSupportStaff(permissions.BasePermission):
    """
    Check if user is support staff (can resolve tickets)
    """
    def has_permission(self, request, view):
        return request.user.is_staff or request.user.is_superuser
"""
Role and Permission Management Views
Handles roles and permissions
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import Roles, Permissions, RolePermissions
from ..serializers import RoleSerializer, PermissionSerializer, RolePermissionSerializer


class RoleViewSet(viewsets.ModelViewSet):
    queryset = Roles.objects.all()
    serializer_class = RoleSerializer
    permission_classes = [IsAuthenticated]
    
    @action(detail=True, methods=['get'])
    def permissions(self, request, pk=None):
        """Get role permissions"""
        role = self.get_object()
        role_perms = RolePermissions.objects.filter(role=role)
        serializer = RolePermissionSerializer(role_perms, many=True)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def add_permission(self, request, pk=None):
        """Add permission to role"""
        role = self.get_object()
        permission_id = request.data.get('permission_id')
        
        try:
            permission = Permissions.objects.get(permission_id=permission_id)
            RolePermissions.objects.get_or_create(
                role=role,
                permission=permission
            )
            return Response({'message': 'Permission added successfully'})
        except Permissions.DoesNotExist:
            return Response({'error': 'Permission not found'}, 
                          status=status.HTTP_404_NOT_FOUND)


class PermissionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Permissions.objects.all()
    serializer_class = PermissionSerializer
    permission_classes = [IsAuthenticated]
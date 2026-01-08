"""
Organization Management Views
Handles organizations, departments, and teams
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.utils import timezone

from ..models import (
    Organizations, OrganizationUsers, Departments, Teams,
    Users, Modules, OrganizationModules, ActivityLogs
)
from ..serializers import (
    OrganizationSerializer, OrganizationUserSerializer,
    DepartmentSerializer, TeamSerializer, OrganizationModuleSerializer
)


class OrganizationViewSet(viewsets.ModelViewSet):
    queryset = Organizations.objects.all()
    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        # Get organizations user belongs to
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Organizations.objects.filter(organization_id__in=user_orgs)
    
    def perform_create(self, serializer):
        org = serializer.save()
        
        # Add creator as organization admin
        OrganizationUsers.objects.create(
            organization=org,
            user=self.request.user,
            role_in_org='admin'
        )
        
        # Log activity
        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Created organization: {org.name}',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )
    
    @action(detail=True, methods=['get'])
    def members(self, request, pk=None):
        """Get organization members"""
        org = self.get_object()
        members = OrganizationUsers.objects.filter(organization=org)
        serializer = OrganizationUserSerializer(members, many=True)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def add_member(self, request, pk=None):
        """Add member to organization"""
        org = self.get_object()
        user_id = request.data.get('user_id')
        role = request.data.get('role_in_org', 'member')
        
        try:
            user = Users.objects.get(user_id=user_id)
            org_user, created = OrganizationUsers.objects.get_or_create(
                organization=org,
                user=user,
                defaults={'role_in_org': role}
            )
            
            if created:
                return Response({'message': 'Member added successfully'})
            return Response({'message': 'User already a member'}, 
                          status=status.HTTP_400_BAD_REQUEST)
        except Users.DoesNotExist:
            return Response({'error': 'User not found'}, 
                          status=status.HTTP_404_NOT_FOUND)
    
    @action(detail=True, methods=['post'])
    def remove_member(self, request, pk=None):
        """Remove member from organization"""
        org = self.get_object()
        user_id = request.data.get('user_id')
        
        deleted = OrganizationUsers.objects.filter(
            organization=org,
            user_id=user_id
        ).delete()
        
        if deleted[0] > 0:
            return Response({'message': 'Member removed successfully'})
        return Response({'error': 'Member not found'}, 
                      status=status.HTTP_404_NOT_FOUND)
    
    @action(detail=True, methods=['get'])
    def modules(self, request, pk=None):
        """Get organization modules"""
        org = self.get_object()
        modules = OrganizationModules.objects.filter(organization=org)
        serializer = OrganizationModuleSerializer(modules, many=True)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def enable_module(self, request, pk=None):
        """Enable module for organization"""
        org = self.get_object()
        module_id = request.data.get('module_id')
        
        try:
            module = Modules.objects.get(module_id=module_id)
            org_module, created = OrganizationModules.objects.get_or_create(
                organization=org,
                module=module,
                defaults={'is_enabled': True}
            )
            
            if not created:
                org_module.is_enabled = True
                org_module.save()
            
            return Response({'message': 'Module enabled successfully'})
        except Modules.DoesNotExist:
            return Response({'error': 'Module not found'}, 
                          status=status.HTTP_404_NOT_FOUND)


class DepartmentViewSet(viewsets.ModelViewSet):
    queryset = Departments.objects.all()
    serializer_class = DepartmentSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Departments.objects.filter(organization_id__in=user_orgs)


class TeamViewSet(viewsets.ModelViewSet):
    queryset = Teams.objects.all()
    serializer_class = TeamSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Teams.objects.filter(
            department__organization_id__in=user_orgs
        )
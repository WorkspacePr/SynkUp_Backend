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
    Organizations,
    OrganizationUsers,
    OrganizationModules,
    ActivityLogs,
    Modules,
    Users
)
from ..serializers import (
    OrganizationSerializer, OrganizationUserSerializer, OrganizationModuleSerializer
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
        organization = serializer.save(status='trial')

        # Add creator as organization admin
        OrganizationUsers.objects.create(
            organization=organization,
            user=self.request.user,
            is_active=True
        )

        # Log activity
        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Created organization: {organization.name}',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

    # ----------------------------
    # MEMBERS
    # ----------------------------
    @action(detail=True, methods=['get'])
    def members(self, request, pk=None):
        """Get organization members"""
        organization = self.get_object()
        members = OrganizationUsers.objects.filter(
            organization=organization,
            is_active=True
        )
        serializer = OrganizationUserSerializer(members, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def add_member(self, request, pk=None):
        """Add member to organization"""
        organization = self.get_object()
        user_id = request.data.get('user_id')

        try:
            user = Users.objects.get(user_id=user_id)
        except Users.DoesNotExist:
            return Response({'error': 'User not found'}, status=404)

        org_user, created = OrganizationUsers.objects.get_or_create(
            organization=organization,
            user=user,
            defaults={'is_active': True}
        )

        if not created:
            return Response(
                {'error': 'User already belongs to organization'},
                status=status.HTTP_400_BAD_REQUEST
            )

        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Added user {user_id} to organization',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

        return Response({'message': 'Member added successfully'})

    @action(detail=True, methods=['post'])
    def remove_member(self, request, pk=None):
        """Remove member from organization"""
        organization = self.get_object()
        user_id = request.data.get('user_id')

        updated = OrganizationUsers.objects.filter(
            organization=organization,
            user_id=user_id
        ).update(is_active=False)

        if updated == 0:
            return Response({'error': 'Member not found'}, status=404)

        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Removed user {user_id} from organization',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

        return Response({'message': 'Member removed successfully'})

    # ----------------------------
    # MODULES
    # ----------------------------
    @action(detail=True, methods=['post'])
    def modules(self, request, pk=None):
        """Enable module for organization"""
        organization = self.get_object()
        modules = OrganizationModules.objects.filter(organization=organization)
        serializer = OrganizationModuleSerializer(modules, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def enable_module(self, request, pk=None):
        organization = self.get_object()
        module_id = request.data.get('module_id')

        try:
            module = Modules.objects.get(module_id=module_id)
        except Modules.DoesNotExist:
            return Response({'error': 'Module not found'}, status=404)

        org_module, _ = OrganizationModules.objects.get_or_create(
            organization=organization,
            module=module
        )

        org_module.is_enabled = True
        org_module.save()

        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Enabled module {module.name}',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

        return Response({'message': 'Module enabled'})

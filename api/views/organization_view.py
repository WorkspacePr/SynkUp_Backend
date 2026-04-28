"""
Organization Management Views

Handles:
- Organization creation
- Member management
- Module management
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
    OrganizationSerializer,
    SystemAdminOrganizationUpsertSerializer,
    OrganizationUserSerializer,
    OrganizationModuleSerializer
)
from ..services.organization_service import (
    create_organization,
    update_organization,
)


# ============================================================
# ORGANIZATION VIEWSET
# ============================================================

class OrganizationViewSet(viewsets.ModelViewSet):
    """
    Manages organizations for authenticated users.

    Responsibilities:
    - List organizations user belongs to
    - Create organization (trial)
    - Manage members
    - Manage modules
    """

    queryset = Organizations.objects.all()
    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        if self.action in ["create", "update", "partial_update"]:
            return SystemAdminOrganizationUpsertSerializer
        return OrganizationSerializer

    # --------------------------------------------------------
    # FILTER ORGANIZATIONS
    # --------------------------------------------------------

    def get_queryset(self):
        """
        Return only organizations the authenticated
        user belongs to.
        """

        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)

        return Organizations.objects.filter(
            organization_id__in=user_orgs
        )

    # --------------------------------------------------------
    # CREATE ORGANIZATION
    # --------------------------------------------------------

    def create(self, request, *args, **kwargs):
        """
        Creates organization with the same required payload
        expected by the frontend create-organization form.
        """
        serializer = self.get_serializer(
            data=request.data,
            context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        create_organization(
            serializer,
            request.user,
            organization_status="trial"
        )

        return Response(
            {"message": "Organization created successfully"},
            status=status.HTTP_201_CREATED
        )

    def update(self, request, pk=None, *args, **kwargs):
        """
        Updates organization details using the same required
        create/edit payload as the frontend form.
        """
        partial = kwargs.pop("partial", False)
        org = self.get_object()

        serializer = self.get_serializer(
            org,
            data=request.data,
            partial=partial,
            context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        update_organization(serializer, org, request.user)

        return Response({"message": "Organization updated"})

    # ========================================================
    # MEMBER MANAGEMENT
    # ========================================================

    # --------------------------------------------------------
    # LIST MEMBERS
    # --------------------------------------------------------

    @action(detail=True, methods=['get'])
    def members(self, request, pk=None):
        """
        Returns active organization members.
        """

        organization = self.get_object()

        members = OrganizationUsers.objects.filter(
            organization=organization,
            is_active=True
        )

        serializer = OrganizationUserSerializer(
            members,
            many=True
        )

        return Response(serializer.data)

    # --------------------------------------------------------
    # ADD MEMBER
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def add_member(self, request, pk=None):
        """
        Adds a user to the organization.
        """

        organization = self.get_object()
        user_id = request.data.get('user_id')

        try:
            user = Users.objects.get(user_id=user_id)
        except Users.DoesNotExist:
            return Response(
                {'error': 'User not found'},
                status=status.HTTP_404_NOT_FOUND
            )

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

        # Log activity
        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Added user {user_id} to organization',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

        return Response({'message': 'Member added successfully'})

    # --------------------------------------------------------
    # REMOVE MEMBER (SOFT REMOVE)
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def remove_member(self, request, pk=None):
        """
        Soft removes a member by setting is_active=False.
        """

        organization = self.get_object()
        user_id = request.data.get('user_id')

        updated = OrganizationUsers.objects.filter(
            organization=organization,
            user_id=user_id
        ).update(is_active=False)

        if updated == 0:
            return Response(
                {'error': 'Member not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Log activity
        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Removed user {user_id} from organization',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

        return Response({'message': 'Member removed successfully'})

    # ========================================================
    # MODULE MANAGEMENT
    # ========================================================

    # --------------------------------------------------------
    # LIST MODULES
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def modules(self, request, pk=None):
        """
        Returns modules enabled for the organization.
        """

        organization = self.get_object()

        modules = OrganizationModules.objects.filter(
            organization=organization
        )

        serializer = OrganizationModuleSerializer(
            modules,
            many=True
        )

        return Response(serializer.data)

    # --------------------------------------------------------
    # ENABLE MODULE
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def enable_module(self, request, pk=None):
        """
        Enables a module for the organization.
        """

        organization = self.get_object()
        module_id = request.data.get('module_id')

        try:
            module = Modules.objects.get(module_id=module_id)
        except Modules.DoesNotExist:
            return Response(
                {'error': 'Module not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        org_module, _ = OrganizationModules.objects.get_or_create(
            organization=organization,
            module=module
        )

        org_module.is_enabled = True
        org_module.save()

        # Log activity
        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Enabled module {module.name}',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

        return Response({'message': 'Module enabled'})

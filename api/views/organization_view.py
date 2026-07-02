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
from rest_framework.exceptions import PermissionDenied
from django.utils import timezone

from ..models import (
    Organizations,
    OrganizationUsers,
    OrganizationModules,
    OrganizationUserRole,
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
    get_or_create_org_role,
)
from ..permissions import (
    ensure_active_membership,
    user_can_manage_org_members,
    user_can_manage_org_modules,
)
from ..services.audit_service import log_tenant_action
from ..services.plan_enforcement_service import enforce_plan_limit_or_raise
from ..services.tenant_context_service import require_tenant_context
from ..services.onboarding_service import get_onboarding_status
from ..services.registration_verification_service import (
    registration_verification_skip_allowed,
    validate_registration_verification_token,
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
            user=self.request.user,
            membership_status='active',
            is_active=True
        ).values_list('organization_id', flat=True)

        return Organizations.objects.filter(
            organization_id__in=user_orgs
        )

    def _get_tenant_organization(self, request, obj=None):
        organization = require_tenant_context(request)
        if obj is not None and obj.organization_id != organization.organization_id:
            raise PermissionDenied("Resolved tenant context does not match the requested organization.")
        return organization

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

        registration_verification = None
        if not registration_verification_skip_allowed():
            registration_verification, token_errors, _ = validate_registration_verification_token(
                email=serializer.validated_data.get("email"),
                organization_name=serializer.validated_data.get("name"),
                subdomain=serializer.validated_data.get("subdomain"),
                verification_token=serializer.validated_data.get("verification_token"),
            )
            if token_errors:
                return Response(token_errors, status=status.HTTP_400_BAD_REQUEST)

        organization = create_organization(
            serializer,
            request.user,
            organization_status="trial",
            registration_verification=registration_verification,
        )
        onboarding = get_onboarding_status(organization)

        return Response(
            {
                "message": "Organization created successfully",
                "organization": {
                    "organization_id": organization.organization_id,
                    "name": organization.name,
                    "subdomain": organization.subdomain,
                    "status": organization.status,
                },
                "onboarding": {
                    "status": onboarding.status,
                    "current_step": onboarding.current_step,
                },
            },
            status=status.HTTP_201_CREATED
        )

    def update(self, request, pk=None, *args, **kwargs):
        """
        Updates organization details using the same required
        create/edit payload as the frontend form.
        """
        partial = kwargs.pop("partial", False)
        org = self.get_object()
        self._get_tenant_organization(request, org)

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
        self._get_tenant_organization(request, organization)
        if not user_can_manage_org_members(request.user, organization):
            raise PermissionDenied("You do not have permission to view organization members.")

        members = OrganizationUsers.objects.filter(
            organization=organization,
            membership_status='active',
            is_active=True
        ).select_related('user', 'organization', 'unit')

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
        self._get_tenant_organization(request, organization)
        if not user_can_manage_org_members(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied organization member add",
                action_category="organization_member",
                target_entity_type="organization_user",
                target_display=str(request.data.get('user_id')),
                result="denied",
                reason="Insufficient organization member management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to add organization members.")
        user_id = request.data.get('user_id')

        try:
            user = Users.objects.get(user_id=user_id)
        except Users.DoesNotExist:
            return Response(
                {'error': 'User not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        existing_membership = OrganizationUsers.objects.filter(
            organization=organization,
            user=user,
        ).first()
        if existing_membership:
            return Response(
                {'error': 'User already belongs to organization'},
                status=status.HTTP_400_BAD_REQUEST
            )

        enforce_plan_limit_or_raise(
            organization,
            "create_member",
            user=request.user,
            request=request,
            metadata={"target_user_id": user_id},
        )

        org_user, created = OrganizationUsers.objects.get_or_create(
            organization=organization,
            user=user,
            defaults={
                'is_active': True,
                'membership_status': 'active',
                'membership_type': 'member',
                'joined_at': timezone.now(),
                'invited_at': timezone.now(),
                'accepted_at': timezone.now(),
                'invited_by': request.user,
            }
        )
        member_role = get_or_create_org_role(organization, 'Member')
        OrganizationUserRole.objects.get_or_create(
            organization=organization,
            user=user,
            role=member_role
        )
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Added organization member '{user.email}'",
            action_category="organization_member",
            target_entity_type="organization_user",
            target_entity_id=org_user.pk,
            target_display=user.email,
            unit=org_user.unit,
            result="success",
            request=request,
            after_data={"membership_status": org_user.membership_status},
        )
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Assigned role '{member_role.name}' to '{user.email}'",
            action_category="organization_role_assignment",
            target_entity_type="organization_user_role",
            target_display=user.email,
            result="success",
            request=request,
            after_data={"role": member_role.name},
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
        self._get_tenant_organization(request, organization)
        if not user_can_manage_org_members(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied organization member removal",
                action_category="organization_member",
                target_entity_type="organization_user",
                target_display=str(request.data.get('user_id')),
                result="denied",
                reason="Insufficient organization member management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to remove organization members.")
        user_id = request.data.get('user_id')

        membership = OrganizationUsers.objects.filter(
            organization=organization,
            user_id=user_id
        ).first()

        if not membership:
            return Response(
                {'error': 'Member not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        membership.membership_status = 'removed'
        membership.membership_type = membership.membership_type or 'member'
        membership.removed_by = request.user
        membership.removed_at = timezone.now()
        membership.save()
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Removed organization member user_id={user_id}",
            action_category="organization_member",
            target_entity_type="organization_user",
            target_entity_id=membership.pk,
            target_display=str(user_id),
            unit=membership.unit,
            result="success",
            request=request,
            before_data={"membership_status": "active"},
            after_data={"membership_status": membership.membership_status},
        )
        assigned_roles = list(
            OrganizationUserRole.objects.filter(
                organization=organization,
                user_id=user_id
            ).values_list("role__name", flat=True)
        )
        if assigned_roles:
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Removed organization roles from user_id={user_id}",
                action_category="organization_role_assignment",
                target_entity_type="organization_user_role",
                target_display=str(user_id),
                unit=membership.unit,
                result="success",
                request=request,
                before_data={"roles": assigned_roles},
                after_data={"roles": []},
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
        self._get_tenant_organization(request, organization)
        if not ensure_active_membership(request.user, organization):
            raise PermissionDenied("You do not have access to this organization.")
        if not user_can_manage_org_modules(request.user, organization):
            raise PermissionDenied("You do not have permission to view organization modules.")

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
        self._get_tenant_organization(request, organization)
        if not user_can_manage_org_modules(request.user, organization):
            raise PermissionDenied("You do not have permission to enable organization modules.")
        module_id = request.data.get('module_id')

        try:
            module = Modules.objects.get(module_id=module_id)
        except Modules.DoesNotExist:
            return Response(
                {'error': 'Module not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        enforce_plan_limit_or_raise(
            organization,
            "enable_organization_module",
            user=request.user,
            request=request,
            metadata={"module": module},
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
            action=f'Enabled module {module.module_name}',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

        return Response({'message': 'Module enabled'})

"""
System Admin Module Views

Handles:
- Module registry management (list, retrieve, create, update, delete)
- Module activation / deactivation
- Emergency suspension
- Module rollout (all tenants, selected, tier-based)
- Module availability per organization
"""

import logging
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from api.models import Modules, OrganizationModules, Organizations
from api.serializers import ModuleSerializer
from api.permissions import IsSystemAdmin
from api.services.platform_audit_service import log_platform_action

from api.services.module_service import (
    list_modules,
    activate_module,
    deactivate_module,
    emergency_suspend,
    rollout_module,
    get_module_availability,
)

from api.docs.module_docs import (
    list_modules_docs,
    retrieve_module_docs,
    create_module_docs,
    update_module_docs,
    delete_module_docs,
    activate_module_docs,
    deactivate_module_docs,
    emergency_suspend_docs,
    rollout_module_docs,
    availability_docs,
)

logger = logging.getLogger(__name__)


class SystemAdminModuleViewSet(viewsets.ModelViewSet):
    """
    System Admin Module Management

    Responsibilities:
    - List all registered modules
    - Retrieve module details
    - Create / update / delete modules
    - Activate or deactivate modules
    - Emergency suspend a module platform-wide
    - Roll out a module to orgs by strategy
    - Inspect module availability for a specific organization
    """

    queryset = Modules.objects.all().order_by('module_id')
    serializer_class = ModuleSerializer
    permission_classes = [IsSystemAdmin]
    lookup_field = 'module_id'

    # --------------------------------------------------------
    # LIST
    # --------------------------------------------------------

    @list_modules_docs
    def list(self, request):
        queryset = list_modules(request.query_params)
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    # --------------------------------------------------------
    # RETRIEVE
    # --------------------------------------------------------

    @retrieve_module_docs
    def retrieve(self, request, module_id=None):
        module = self.get_object()
        serializer = self.get_serializer(module)
        return Response(serializer.data)

    # --------------------------------------------------------
    # CREATE
    # --------------------------------------------------------

    @create_module_docs
    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        module = serializer.save()

        from api.models import ActivityLogs
        from django.utils import timezone
        ActivityLogs.objects.create(
            user=request.user,
            action=f"Created module '{module.module_name}' (id={module.module_id})",
            log_type="module",
            timestamp=timezone.now().isoformat(),
        )
        log_platform_action(
            actor_user=request.user,
            action="Created module from system admin",
            action_category="module",
            target_entity_type="module",
            target_entity_id=module.module_id,
            target_display=module.module_name,
            result="success",
            request=request,
            after_data={"is_active": module.is_active},
        )

        return Response(serializer.data, status=status.HTTP_201_CREATED)

    # --------------------------------------------------------
    # UPDATE
    # --------------------------------------------------------

    @update_module_docs
    def update(self, request, module_id=None, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        module = self.get_object()
        before_data = {
            "module_name": module.module_name,
            "description": module.description,
            "is_active": module.is_active,
        }
        serializer = self.get_serializer(module, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        from api.models import ActivityLogs
        from django.utils import timezone
        ActivityLogs.objects.create(
            user=request.user,
            action=f"Updated module '{module.module_name}' (id={module.module_id})",
            log_type="module",
            timestamp=timezone.now().isoformat(),
        )
        log_platform_action(
            actor_user=request.user,
            action="Updated module from system admin",
            action_category="module",
            target_entity_type="module",
            target_entity_id=module.module_id,
            target_display=module.module_name,
            result="success",
            request=request,
            before_data=before_data,
            after_data={
                "module_name": module.module_name,
                "description": module.description,
                "is_active": module.is_active,
            },
        )

        return Response(serializer.data)

    # --------------------------------------------------------
    # DELETE
    # --------------------------------------------------------

    @delete_module_docs
    def destroy(self, request, module_id=None, *args, **kwargs):
        module = self.get_object()

        # Block deletion if any org still has this module enabled
        active_org_count = OrganizationModules.objects.filter(
            module=module,
            is_enabled=True
        ).count()

        if active_org_count > 0:
            log_platform_action(
                actor_user=request.user,
                action="Failed to delete module from system admin",
                action_category="module",
                target_entity_type="module",
                target_entity_id=module.module_id,
                target_display=module.module_name,
                result="failed",
                reason="Module is still enabled for organizations",
                request=request,
                before_data={"organizations_affected": active_org_count},
            )
            return Response(
                {
                    "error": (
                        f"Cannot delete module '{module.module_name}'. "
                        f"{active_org_count} organization(s) still have it enabled. "
                        "Deactivate or emergency suspend it first."
                    ),
                    "organizations_affected": active_org_count,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        from api.models import ActivityLogs
        from django.utils import timezone
        ActivityLogs.objects.create(
            user=request.user,
            action=f"Deleted module '{module.module_name}' (id={module.module_id})",
            log_type="module",
            timestamp=timezone.now().isoformat(),
        )
        log_platform_action(
            actor_user=request.user,
            action="Deleted module from system admin",
            action_category="module",
            target_entity_type="module",
            target_entity_id=module.module_id,
            target_display=module.module_name,
            result="success",
            request=request,
            before_data={"is_active": module.is_active},
        )

        module.delete()
        return Response(
            {"message": f"Module '{module.module_name}' deleted successfully"},
            status=status.HTTP_200_OK,
        )

    # --------------------------------------------------------
    # ACTIVATE
    # --------------------------------------------------------

    @activate_module_docs
    @action(detail=True, methods=['post'])
    def activate(self, request, module_id=None):
        """
        Sets module is_active = True.
        Requires a reason in the request body.
        """
        module = self.get_object()
        reason = request.data.get('reason', '').strip()

        if not reason:
            log_platform_action(
                actor_user=request.user,
                action="Failed to activate module from system admin",
                action_category="module",
                target_entity_type="module",
                target_entity_id=module.module_id,
                target_display=module.module_name,
                result="failed",
                reason="Missing reason",
                request=request,
            )
            return Response(
                {"error": "A reason is required for this action"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        before_active = module.is_active
        result, status_code = activate_module(module, reason, request.user)
        log_platform_action(
            actor_user=request.user,
            action=(
                "Activated module from system admin"
                if status_code == status.HTTP_200_OK
                else "Failed to activate module from system admin"
            ),
            action_category="module",
            target_entity_type="module",
            target_entity_id=module.module_id,
            target_display=module.module_name,
            result="success" if status_code == status.HTTP_200_OK else "failed",
            reason=None if status_code == status.HTTP_200_OK else result.get("error"),
            request=request,
            before_data={"is_active": before_active},
            after_data={"is_active": module.is_active} if status_code == status.HTTP_200_OK else {},
            metadata={"reason": reason},
        )
        return Response(result, status=status_code)

    # --------------------------------------------------------
    # DEACTIVATE
    # --------------------------------------------------------

    @deactivate_module_docs
    @action(detail=True, methods=['post'])
    def deactivate(self, request, module_id=None):
        """
        Sets module is_active = False.
        Disables module for all organizations that have it enabled.
        Requires a reason.
        """
        module = self.get_object()
        reason = request.data.get('reason', '').strip()

        if not reason:
            log_platform_action(
                actor_user=request.user,
                action="Failed to deactivate module from system admin",
                action_category="module",
                target_entity_type="module",
                target_entity_id=module.module_id,
                target_display=module.module_name,
                result="failed",
                reason="Missing reason",
                request=request,
            )
            return Response(
                {"error": "A reason is required for this action"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        before_active = module.is_active
        result, status_code = deactivate_module(module, reason, request.user)
        log_platform_action(
            actor_user=request.user,
            action=(
                "Deactivated module from system admin"
                if status_code == status.HTTP_200_OK
                else "Failed to deactivate module from system admin"
            ),
            action_category="module",
            target_entity_type="module",
            target_entity_id=module.module_id,
            target_display=module.module_name,
            result="success" if status_code == status.HTTP_200_OK else "failed",
            reason=None if status_code == status.HTTP_200_OK else result.get("error"),
            request=request,
            before_data={"is_active": before_active},
            after_data={"is_active": module.is_active} if status_code == status.HTTP_200_OK else {},
            metadata={"reason": reason, "organizations_affected": result.get("organizations_affected")},
        )
        return Response(result, status=status_code)

    # --------------------------------------------------------
    # EMERGENCY SUSPEND
    # --------------------------------------------------------

    @emergency_suspend_docs
    @action(detail=True, methods=['post'], url_path='emergency-suspend')
    def emergency_suspend(self, request, module_id=None):
        """
        Immediately disables module platform-wide.
        Use during incidents. Requires a reason.
        """
        module = self.get_object()
        reason = request.data.get('reason', '').strip()

        if not reason:
            log_platform_action(
                actor_user=request.user,
                action="Failed to emergency suspend module from system admin",
                action_category="module",
                target_entity_type="module",
                target_entity_id=module.module_id,
                target_display=module.module_name,
                result="failed",
                reason="Missing reason",
                request=request,
            )
            return Response(
                {"error": "A reason is required for emergency suspension"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        before_active = module.is_active
        result, status_code = emergency_suspend(module, reason, request.user)
        log_platform_action(
            actor_user=request.user,
            action=(
                "Emergency suspended module from system admin"
                if status_code == status.HTTP_200_OK
                else "Failed to emergency suspend module from system admin"
            ),
            action_category="module",
            target_entity_type="module",
            target_entity_id=module.module_id,
            target_display=module.module_name,
            result="success" if status_code == status.HTTP_200_OK else "failed",
            reason=None if status_code == status.HTTP_200_OK else result.get("error"),
            request=request,
            before_data={"is_active": before_active},
            after_data={"is_active": module.is_active} if status_code == status.HTTP_200_OK else {},
            metadata={"reason": reason, "organizations_affected": result.get("organizations_affected")},
        )
        return Response(result, status=status_code)

    # --------------------------------------------------------
    # ROLLOUT
    # --------------------------------------------------------

    @rollout_module_docs
    @action(detail=True, methods=['post'])
    def rollout(self, request, module_id=None):
        """
        Enables a module for organizations based on a rollout strategy.
        Module must be active first.
        """
        module = self.get_object()

        strategy = request.data.get('strategy', '').strip()
        org_ids = request.data.get('org_ids', None)
        plan_names = request.data.get('plan_names', None)
        beta = bool(request.data.get('beta', False))
        reason = request.data.get('reason', '').strip()

        if not strategy:
            log_platform_action(
                actor_user=request.user,
                action="Failed module rollout from system admin",
                action_category="module",
                target_entity_type="module",
                target_entity_id=module.module_id,
                target_display=module.module_name,
                result="failed",
                reason="Missing rollout strategy",
                request=request,
            )
            return Response(
                {"error": "'strategy' is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not reason:
            log_platform_action(
                actor_user=request.user,
                action="Failed module rollout from system admin",
                action_category="module",
                target_entity_type="module",
                target_entity_id=module.module_id,
                target_display=module.module_name,
                result="failed",
                reason="Missing reason",
                request=request,
            )
            return Response(
                {"error": "A reason is required for rollout"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result, status_code = rollout_module(
            module=module,
            strategy=strategy,
            admin_user=request.user,
            org_ids=org_ids,
            plan_names=plan_names,
            beta=beta,
        )
        log_platform_action(
            actor_user=request.user,
            action=(
                "Rolled out module from system admin"
                if status_code == status.HTTP_200_OK
                else "Failed module rollout from system admin"
            ),
            action_category="module",
            target_entity_type="module",
            target_entity_id=module.module_id,
            target_display=module.module_name,
            result="success" if status_code == status.HTTP_200_OK else "failed",
            reason=None if status_code == status.HTTP_200_OK else result.get("error"),
            request=request,
            metadata={
                "reason": reason,
                "strategy": strategy,
                "org_ids": org_ids or [],
                "plan_names": plan_names or [],
                "beta": beta,
                "organizations_enabled": result.get("organizations_enabled"),
            },
        )
        return Response(result, status=status_code)

    # --------------------------------------------------------
    # MODULE AVAILABILITY (PER ORG)
    # --------------------------------------------------------

    @availability_docs
    @action(detail=False, methods=['get'], url_path='availability')
    def availability(self, request):
        """
        Returns availability of all modules for a given organization.
        Pass ?organization_id=<id> as a query param.
        """
        org_id = request.query_params.get('organization_id')

        if not org_id:
            return Response(
                {"error": "'organization_id' query parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            org = Organizations.objects.get(organization_id=org_id)
        except Organizations.DoesNotExist:
            return Response(
                {"error": f"Organization with id '{org_id}' not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        data = get_module_availability(org)
        return Response(data)

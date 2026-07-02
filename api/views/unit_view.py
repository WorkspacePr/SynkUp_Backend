from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..models import Unit
from ..serializers import UnitSerializer
from ..permissions import ensure_active_membership, user_can_manage_unit
from ..services.audit_service import log_tenant_action
from ..services.plan_enforcement_service import enforce_plan_limit_or_raise
from ..services.tenant_context_service import get_request_membership, require_tenant_context


# ============================================================
# UNIT VIEWSET
# ============================================================

class UnitViewSet(viewsets.ModelViewSet):
    """
    Manages organizational units (e.g., Departments, Branches).

    Responsibilities:
    - List active units user has access to
    - Create units within user's organization
    - Archive (soft delete) units
    - Restore archived units
    """

    serializer_class = UnitSerializer
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    # --------------------------------------------------------
    # QUERYSET FILTERING
    # --------------------------------------------------------

    def get_queryset(self):
        """
        Return only active units belonging to organizations
        where the authenticated user is a member.
        """

        organization = getattr(self.request, "organization", None)
        if organization is None:
            return Unit.objects.none()
        return Unit.objects.filter(
            organization=organization,
            status='active'
        ).distinct()

    # --------------------------------------------------------
    # CREATE UNIT
    # --------------------------------------------------------

    def perform_create(self, serializer):
        """
        Automatically assigns organization based on
        the authenticated user's organization context.
        """

        org_user = get_request_membership(self.request)

        if not org_user:
            raise PermissionDenied("Active organization membership is required.")

        if not user_can_manage_unit(
            self.request.user,
            org_user.organization
        ):
            log_tenant_action(
                organization=org_user.organization,
                actor_user=self.request.user,
                action="Denied unit creation",
                action_category="unit",
                target_entity_type="unit",
                result="denied",
                reason="Insufficient unit management permission",
                request=self.request,
            )
            raise PermissionDenied("Only organization Super Admin can create units.")

        enforce_plan_limit_or_raise(
            org_user.organization,
            "create_unit",
            user=self.request.user,
            request=self.request,
        )

        unit = serializer.save(
            organization=self.request.organization
        )
        log_tenant_action(
            organization=org_user.organization,
            actor_user=self.request.user,
            action=f"Created unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=self.request,
            after_data={"name": unit.name, "status": unit.status},
        )

    def perform_update(self, serializer):
        unit = self.get_object()
        before_data = {"name": unit.name, "status": unit.status}
        if not user_can_manage_unit(
            self.request.user,
            unit.organization,
            unit=unit
        ):
            log_tenant_action(
                organization=unit.organization,
                actor_user=self.request.user,
                action=f"Denied unit update for '{unit.name}'",
                action_category="unit",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="denied",
                reason="Insufficient unit management permission",
                request=self.request,
            )
            raise PermissionDenied("You do not have permission to manage this unit.")
        updated_unit = serializer.save()
        log_tenant_action(
            organization=updated_unit.organization,
            actor_user=self.request.user,
            action=f"Updated unit '{updated_unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=updated_unit.unit_id,
            target_display=updated_unit.name,
            unit=updated_unit,
            result="success",
            request=self.request,
            before_data=before_data,
            after_data={"name": updated_unit.name, "status": updated_unit.status},
        )

    def destroy(self, request, *args, **kwargs):
        unit = self.get_object()
        if not user_can_manage_unit(
            request.user,
            unit.organization,
            unit=unit
        ):
            log_tenant_action(
                organization=unit.organization,
                actor_user=request.user,
                action=f"Denied unit deletion for '{unit.name}'",
                action_category="unit",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="denied",
                reason="Insufficient unit management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to delete this unit.")
        log_tenant_action(
            organization=unit.organization,
            actor_user=request.user,
            action=f"Deleted unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            before_data={"name": unit.name, "status": unit.status},
        )
        return super().destroy(request, *args, **kwargs)

    # ========================================================
    # UNIT STATUS MANAGEMENT (SOFT DELETE)
    # ========================================================

    # --------------------------------------------------------
    # ARCHIVE UNIT
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        """
        Archives a unit by setting status to 'archived'.
        """

        unit = self.get_object()
        if not user_can_manage_unit(
            request.user,
            unit.organization,
            unit=unit
        ):
            log_tenant_action(
                organization=unit.organization,
                actor_user=request.user,
                action=f"Denied unit archive for '{unit.name}'",
                action_category="unit",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="denied",
                reason="Insufficient unit management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to archive this unit.")

        before_data = {"status": unit.status}
        unit.status = 'archived'
        unit.save()
        log_tenant_action(
            organization=unit.organization,
            actor_user=request.user,
            action=f"Archived unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            before_data=before_data,
            after_data={"status": unit.status},
        )

        return Response({'message': 'Unit archived successfully'})

    # --------------------------------------------------------
    # RESTORE UNIT
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        """
        Restores an archived unit by setting status to 'active'.
        """

        unit = self.get_object()
        if not user_can_manage_unit(
            request.user,
            unit.organization,
            unit=unit
        ):
            log_tenant_action(
                organization=unit.organization,
                actor_user=request.user,
                action=f"Denied unit restore for '{unit.name}'",
                action_category="unit",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="denied",
                reason="Insufficient unit management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to restore this unit.")

        before_data = {"status": unit.status}
        unit.status = 'active'
        unit.save()
        log_tenant_action(
            organization=unit.organization,
            actor_user=request.user,
            action=f"Restored unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            before_data=before_data,
            after_data={"status": unit.status},
        )

        return Response({'message': 'Unit restored successfully'})

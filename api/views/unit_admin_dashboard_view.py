from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.docs.unit_admin_dashboard_docs import unit_admin_dashboard_docs
from api.models import OrganizationUserRole, Unit
from api.permissions import (
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    user_has_organization_role,
)
from api.services.tenant_context_service import require_tenant_context
from api.services.unit_admin_dashboard_service import build_unit_admin_dashboard


class UnitAdminDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    @unit_admin_dashboard_docs
    def get(self, request):
        organization = require_tenant_context(request)
        is_super_admin = user_has_organization_role(
            request.user, organization, {TENANT_SUPER_ADMIN}
        )
        assigned_unit_ids = set(
            OrganizationUserRole.objects.filter(
                organization=organization,
                user=request.user,
                role__name=TENANT_UNIT_ADMIN,
                unit__isnull=False,
            ).values_list("unit_id", flat=True)
        )
        if not is_super_admin and not assigned_unit_ids:
            raise PermissionDenied("Unit Admin or Super Admin access is required.")

        accessible_units = Unit.objects.filter(organization=organization)
        if not is_super_admin:
            accessible_units = accessible_units.filter(unit_id__in=assigned_unit_ids)
        accessible_units = list(accessible_units.order_by("name", "unit_id"))

        supplied_unit_id = request.query_params.get("unit_id")
        selected_unit = None
        if supplied_unit_id not in (None, ""):
            try:
                parsed_unit_id = int(supplied_unit_id)
                if parsed_unit_id <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise ValidationError({"unit_id": ["Enter a valid unit ID."]})

            tenant_unit = Unit.objects.filter(
                organization=organization,
                unit_id=parsed_unit_id,
            ).first()
            if tenant_unit is None:
                raise NotFound("Unit was not found in the active tenant.")
            if not is_super_admin and parsed_unit_id not in assigned_unit_ids:
                raise PermissionDenied("You do not have access to the requested unit.")
            selected_unit = tenant_unit
            dashboard_units = [tenant_unit]
        else:
            if len(accessible_units) == 1:
                selected_unit = accessible_units[0]
                dashboard_units = [selected_unit]
            else:
                dashboard_units = accessible_units

        data = build_unit_admin_dashboard(
            organization=organization,
            units=dashboard_units,
            selected_unit=selected_unit,
        )
        # Always expose the complete selector list even when one unit is selected.
        data["scope"]["accessible_units"] = [
            {"id": unit.unit_id, "name": unit.name} for unit in accessible_units
        ]
        return Response({
            "success": True,
            "data": data,
            "message": "Unit Admin dashboard retrieved",
            "errors": None,
        })

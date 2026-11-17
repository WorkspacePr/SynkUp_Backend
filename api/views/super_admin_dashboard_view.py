from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.docs.dashboard_docs import super_admin_dashboard_docs
from api.models import Unit
from api.permissions import IsTenantSuperAdmin, TENANT_SUPER_ADMIN, user_has_organization_role
from api.services.super_admin_dashboard_service import build_super_admin_dashboard
from api.services.tenant_context_service import require_tenant_context


class SuperAdminDashboardView(APIView):
    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]

    @super_admin_dashboard_docs
    def get(self, request):
        organization = require_tenant_context(request)
        if not user_has_organization_role(
            request.user,
            organization,
            {TENANT_SUPER_ADMIN},
        ):
            raise PermissionDenied("Super Admin access is required.")
        scope = request.query_params.get("scope", "organization").strip().lower()
        unit_id = request.query_params.get("unit_id")

        if scope not in {"organization", "unit"}:
            raise ValidationError({"scope": "Use organization or unit."})
        if scope == "organization" and unit_id not in (None, ""):
            raise ValidationError({"unit_id": "unit_id is only accepted when scope=unit."})
        if scope == "unit" and unit_id in (None, ""):
            raise ValidationError({"unit_id": "unit_id is required when scope=unit."})

        unit = None
        if scope == "unit":
            try:
                unit = Unit.objects.get(pk=unit_id, organization=organization)
            except (Unit.DoesNotExist, ValueError, TypeError):
                raise ValidationError({"unit_id": "Unit does not belong to the resolved organization."})

        data = build_super_admin_dashboard(organization=organization, unit=unit)
        return Response({
            "success": True,
            "data": data,
            "message": "Super Admin dashboard retrieved",
            "errors": None,
        })

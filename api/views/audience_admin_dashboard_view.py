"""Audience-scoped administrative dashboard."""

from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.docs.audience_admin_dashboard_docs import audience_admin_dashboard_docs
from api.models import OrganizationAudience, OrganizationUsers
from api.services.tenant_context_service import require_tenant_context
from api.services.tenant_scope_service import permitted_audience_ids, resolve_tenant_scope
from api.services.audience_admin_dashboard_service import build_audience_admin_dashboard


class AudienceAdminDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    @audience_admin_dashboard_docs
    def get(self, request):
        if not request.user.is_active or not OrganizationUsers.objects.filter(
            user=request.user, is_active=True,
            membership_status="active", access_status="active",
        ).exists():
            raise PermissionDenied("An active organization membership is required.")
        organization = require_tenant_context(request)
        scope = resolve_tenant_scope(request)
        if not (scope.is_super_admin or scope.is_unit_admin or scope.is_audience_admin):
            raise PermissionDenied("An administrative dashboard role is required.")

        accessible = list(OrganizationAudience.objects.filter(
            organization=organization, audience_id__in=permitted_audience_ids(scope),
            is_archived=False,
        ).select_related("unit").order_by("name", "audience_id"))
        selected = None
        raw = request.query_params.get("audience_id")
        if raw is not None:
            try:
                audience_id = int(raw)
                if not 0 < audience_id <= 9223372036854775807:
                    raise ValueError
            except (TypeError, ValueError):
                raise ValidationError({"audience_id": ["Enter a valid audience ID."]})
            target = OrganizationAudience.objects.filter(
                organization=organization, pk=audience_id, is_archived=False,
            ).first()
            if target is None:
                raise NotFound("Audience was not found in the active tenant.")
            selected = next((a for a in accessible if a.pk == audience_id), None)
            if selected is None:
                raise PermissionDenied("You do not have access to the requested audience.")
        elif len(accessible) == 1:
            selected = accessible[0]

        audiences = [selected] if selected else accessible
        data = build_audience_admin_dashboard(organization=organization, audiences=audiences)
        data["scope"] = {
            "tenant_id": organization.pk,
            "tenant_name": organization.name,
            "audience_id": selected.pk if selected else None,
            "audience_name": selected.name if selected else None,
            "unit_id": selected.unit_id if selected else None,
            "unit_name": selected.unit.name if selected else None,
            "is_aggregate": selected is None,
            "accessible_audiences": [
                {"id": a.pk, "name": a.name, "unit_id": a.unit_id, "unit_name": a.unit.name}
                for a in accessible
            ],
        }
        return Response({"success": True, "data": data,
                         "message": "Audience Admin dashboard retrieved", "errors": None})

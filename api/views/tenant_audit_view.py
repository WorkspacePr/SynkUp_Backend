from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import TenantAuditLog
from api.permissions import (
    PLATFORM_SYSTEM_ADMIN,
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    ensure_active_membership,
    get_user_organization_role_assignments,
    user_has_organization_role,
    user_has_platform_role,
)
from api.serializers import TenantAuditLogSerializer
from api.services.tenant_context_service import require_tenant_context


class TenantAuditLogListView(APIView):
    permission_classes = [IsAuthenticated]
    serializer_class = TenantAuditLogSerializer

    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)

        queryset = TenantAuditLog.objects.filter(organization=organization)

        if not is_platform_admin:
            if user_has_organization_role(request.user, organization, {TENANT_SUPER_ADMIN}):
                pass
            elif user_has_organization_role(request.user, organization, {TENANT_UNIT_ADMIN}):
                unit_ids = list(
                    get_user_organization_role_assignments(request.user, organization)
                    .filter(role__name=TENANT_UNIT_ADMIN, unit__isnull=False)
                    .values_list("unit_id", flat=True)
                )
                queryset = queryset.filter(unit_id__in=unit_ids)
            else:
                return Response({"error": "Access denied"}, status=status.HTTP_403_FORBIDDEN)

        action = request.query_params.get("action")
        action_category = request.query_params.get("action_category")
        result = request.query_params.get("result")
        actor_user = request.query_params.get("actor_user")
        unit = request.query_params.get("unit")
        audience = request.query_params.get("audience")
        target_entity_type = request.query_params.get("target_entity_type")
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        if action:
            queryset = queryset.filter(action__icontains=action)
        if action_category:
            queryset = queryset.filter(action_category=action_category)
        if result:
            queryset = queryset.filter(result=result)
        if actor_user:
            queryset = queryset.filter(actor_user_id=actor_user)
        if unit:
            queryset = queryset.filter(unit_id=unit)
        if audience:
            queryset = queryset.filter(audience_id=audience)
        if target_entity_type:
            queryset = queryset.filter(target_entity_type=target_entity_type)
        if date_from:
            parsed = parse_datetime(date_from)
            if parsed:
                queryset = queryset.filter(created_at__gte=parsed)
        if date_to:
            parsed = parse_datetime(date_to)
            if parsed:
                queryset = queryset.filter(created_at__lte=parsed)

        serializer = TenantAuditLogSerializer(queryset.order_by("-created_at", "-id"), many=True)
        return Response(serializer.data)

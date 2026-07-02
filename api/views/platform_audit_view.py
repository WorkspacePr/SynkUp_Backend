from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import PlatformAuditLog
from api.permissions import CanViewPlatformAuditLogs
from api.serializers import PlatformAuditLogSerializer
from api.services.platform_audit_service import log_platform_action


class PlatformAuditLogListView(APIView):
    permission_classes = [IsAuthenticated, CanViewPlatformAuditLogs]
    serializer_class = PlatformAuditLogSerializer

    def permission_denied(self, request, message=None, code=None):
        if getattr(request.user, "is_authenticated", False):
            log_platform_action(
                actor_user=request.user,
                action="Denied platform audit log access",
                action_category="audit",
                target_entity_type="platform_audit_log",
                result="denied",
                reason=message or "Access denied",
                request=request,
            )
        super().permission_denied(request, message=message, code=code)

    def get(self, request):
        queryset = PlatformAuditLog.objects.all()

        action = request.query_params.get("action")
        action_category = request.query_params.get("action_category")
        result = request.query_params.get("result")
        actor_user = request.query_params.get("actor_user")
        organization = request.query_params.get("organization")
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
        if organization:
            queryset = queryset.filter(organization_id=organization)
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

        serializer = PlatformAuditLogSerializer(
            queryset.order_by("-created_at", "-id"),
            many=True,
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

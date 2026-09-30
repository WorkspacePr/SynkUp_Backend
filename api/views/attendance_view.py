from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..models import AttendanceSession
from ..serializers import AttendanceSessionSerializer
from ..services.plan_enforcement_service import enforce_plan_limit_or_raise
from ..services.tenant_context_service import (
    get_request_membership,
    require_tenant_context,
    validate_audience_in_request,
)


class AttendanceSessionViewSet(viewsets.ModelViewSet):
    serializer_class = AttendanceSessionSerializer
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def get_queryset(self):
        organization = getattr(self.request, "organization", None)
        if organization is None:
            return AttendanceSession.objects.none()
        return AttendanceSession.objects.filter(organization=organization).distinct()

    def perform_create(self, serializer):
        membership = get_request_membership(self.request)
        if not membership:
            raise PermissionDenied("Active organization membership is required.")

        enforce_plan_limit_or_raise(
            membership.organization,
            "create_attendance_session",
            user=self.request.user,
            request=self.request,
        )

        audience = validate_audience_in_request(self.request) or serializer.validated_data["audience"]

        if audience.organization_id != membership.organization_id:
            raise PermissionDenied("Audience does not belong to the resolved organization.")

        if membership.unit_id and audience.unit_id != membership.unit_id:
            raise PermissionDenied("Audience does not belong to the member unit scope.")
        if audience.is_archived or not audience.is_active:
            raise ValidationError({"audience": ["Attendance sessions require an active audience."]})

        serializer.save(
            organization=membership.organization,
            unit=audience.unit,
            created_by=self.request.user,
        )

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        session = self.get_object()
        if session.organization_id != request.organization.organization_id:
            raise PermissionDenied("Session does not belong to the resolved organization.")
        if session.status != "draft":
            return Response({"error": "Invalid state"}, status=400)

        session.status = "active"
        session.save()
        return Response({"message": "Session activated"})

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        session = self.get_object()
        if session.organization_id != request.organization.organization_id:
            raise PermissionDenied("Session does not belong to the resolved organization.")
        if session.status != "active":
            return Response({"error": "Session not active"}, status=400)

        session.status = "closed"
        session.save()
        return Response({"message": "Session closed"})

# Compatibility import for callers of the retired unversioned view. New routing is
# exclusively under /api/v1/sessions/.
from .session_view import SessionViewSet as AttendanceSessionViewSet

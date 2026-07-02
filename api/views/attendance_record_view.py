from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from ..models import (
    AttendanceSession,
    AttendanceRecord,
    OrganizationUsers,
)
from ..services.plan_enforcement_service import enforce_plan_limit_or_raise
from ..services.tenant_context_service import require_tenant_context

class AttendanceRecordViewSet(viewsets.ModelViewSet):

    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def create(self, request):

        session_id = request.data.get('session_id')

        try:
            session = AttendanceSession.objects.get(session_id=session_id)
        except AttendanceSession.DoesNotExist:
            return Response({'error': 'Session not found'}, status=404)

        if session.organization_id != request.organization.organization_id:
            raise PermissionDenied("Session does not belong to the resolved organization.")

        if session.status != 'active':
            return Response({'error': 'Session not active'}, status=400)

        if not OrganizationUsers.objects.filter(
            user=request.user,
            organization=session.organization,
            membership_status='active',
            is_active=True
        ).exists():
            return Response({'error': 'Inactive organization membership'}, status=403)

        # Ensure user belongs to audience
        if not session.audience.members.filter(user=request.user, is_active=True).exists():
            return Response({'error': 'Not part of this audience'}, status=403)

        enforce_plan_limit_or_raise(
            session.organization,
            "create_attendance_record",
            user=request.user,
            request=request,
            metadata={"session_id": session.session_id},
        )

        AttendanceRecord.objects.create(
            session=session,
            user=request.user,
            status='present',
            marked_by=request.user
        )

        return Response({'message': 'Attendance recorded'})

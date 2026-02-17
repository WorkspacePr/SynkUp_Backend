from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from ..models import (
    AttendanceSession,
    AttendanceRecord
)

class AttendanceRecordViewSet(viewsets.ModelViewSet):

    permission_classes = [IsAuthenticated]

    def create(self, request):

        session_id = request.data.get('session_id')

        try:
            session = AttendanceSession.objects.get(session_id=session_id)
        except AttendanceSession.DoesNotExist:
            return Response({'error': 'Session not found'}, status=404)

        if session.status != 'active':
            return Response({'error': 'Session not active'}, status=400)

        # Ensure user belongs to audience
        if not session.audience.members.filter(user=request.user, is_active=True).exists():
            return Response({'error': 'Not part of this audience'}, status=403)

        AttendanceRecord.objects.create(
            session=session,
            user=request.user,
            status='present',
            marked_by=request.user
        )

        return Response({'message': 'Attendance recorded'})

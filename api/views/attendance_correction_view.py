from django.db import transaction
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.generics import GenericAPIView
from api.models import AttendanceRecord, AttendanceSession
from api.session_serializers import AttendanceCorrectionRequestSerializer, AttendanceRecordSerializer
from api.services.session_service import SessionAPIError, actor_scope, audit, emit
from api.services.tenant_context_service import require_tenant_context
from api.views.session_view import ok
from api.docs.session_docs import correct_attendance_docs
from api.permissions import CanAccessAttendance

class AttendanceCorrectionView(GenericAPIView):
    serializer_class=AttendanceCorrectionRequestSerializer; permission_classes=[IsAuthenticated, CanAccessAttendance]
    @correct_attendance_docs
    @transaction.atomic
    def post(self,request,session_id,record_id):
        require_tenant_context(request); scope=actor_scope(request)
        try: session=AttendanceSession.objects.select_for_update().get(pk=session_id,organization=request.organization); record=AttendanceRecord.objects.select_for_update().get(pk=record_id,session=session)
        except (AttendanceSession.DoesNotExist,AttendanceRecord.DoesNotExist,ValueError): raise SessionAPIError('SESSION_PERMISSION_DENIED','This action is not permitted.',403)
        authorized=('correct_attendance' in getattr(request,'organization_permissions',set())) and (scope['super'] or session.unit_id in scope['units'] or session.audience_id in scope['audiences'])
        if not authorized: raise SessionAPIError('SESSION_PERMISSION_DENIED','Explicit attendance-correction permission is required.',403)
        if session.status==session.ARCHIVED: raise SessionAPIError('SESSION_ARCHIVED','Archived attendance cannot be corrected.',409)
        serializer=self.get_serializer(data=request.data); serializer.is_valid(raise_exception=True); new=serializer.validated_data['status']; reason=serializer.validated_data['reason'].strip()
        if not reason: raise SessionAPIError('VALIDATION_ERROR','A correction reason is required.',400)
        before={'corrected_status':record.corrected_status}; record.corrected_status=new; record.correction_reason=reason; record.corrected_by=request.user; record.corrected_at=timezone.now(); record.save()
        emit(session,'attendance.corrected',{'record_id':str(record.record_id),'status':new}); audit(request,session,'attendance.corrected',before,{'corrected_status':new},reason)
        return ok(AttendanceRecordSerializer(record).data,'Attendance corrected successfully')

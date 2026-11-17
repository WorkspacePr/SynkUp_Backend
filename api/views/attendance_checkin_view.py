from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.generics import GenericAPIView
from api.session_serializers import AttendanceCheckInRequestSerializer, AttendanceRecordSerializer
from api.services.attendance_qr_service import check_in, record_rejection
from api.services.session_service import SessionAPIError
from api.services.tenant_context_service import require_tenant_context
from api.docs.session_docs import checkin_docs

class AttendanceCheckInView(GenericAPIView):
    # Member self check-in is an attendance operation, not an admin workspace.
    # QR eligibility and tenant membership are enforced by check_in().
    serializer_class=AttendanceCheckInRequestSerializer; permission_classes=[IsAuthenticated]; throttle_classes=[ScopedRateThrottle]; throttle_scope='attendance_check_in'
    @checkin_docs
    def post(self,request):
        require_tenant_context(request); serializer=self.get_serializer(data=request.data); serializer.is_valid(raise_exception=True); token=serializer.validated_data['qr_token']
        try: record=check_in(request,token)
        except SessionAPIError as exc: record_rejection(request,exc.detail.get('code','QR_INVALID'),token); raise
        return Response({'success':True,'data':AttendanceRecordSerializer(record).data,'message':'Attendance recorded','errors':None},status=201)

from django.db import transaction
from django.db.models import Q
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import NotFound
from api.models import AttendanceRecord, AttendanceSession, AudienceMember
from api.pagination import StandardResultsSetPagination
from api.session_serializers import AttendanceRecordSerializer, SessionSerializer
from api.services.attendance_qr_service import issue_qr
from api.services.session_service import SessionAPIError, audit, emit, ensure_no_overlap, lock_audience, require_audience_operator, require_subscription_write, require_version, scoped_sessions, transition
from api.services.tenant_context_service import require_tenant_context
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise

def ok(data,message='OK',status_code=200): return Response({'success':True,'data':data,'message':message,'errors':None},status=status_code)

class SessionViewSet(viewsets.ModelViewSet):
    queryset=AttendanceSession.objects.none(); serializer_class=SessionSerializer; permission_classes=[IsAuthenticated]; pagination_class=StandardResultsSetPagination; lookup_field='session_id'
    def initial(self,request,*args,**kwargs): super().initial(request,*args,**kwargs); require_tenant_context(request)
    def get_throttles(self):
        if getattr(self,'action',None)=='qr': self.throttle_scope='attendance_qr'
        return super().get_throttles()
    def get_queryset(self):
        if getattr(self,'swagger_fake_view',False): return AttendanceSession.objects.none()
        qs=scoped_sessions(self.request); p=self.request.query_params
        if p.get('audience_id'): qs=qs.filter(audience_id=p['audience_id'])
        if p.get('unit_id'): qs=qs.filter(unit_id=p['unit_id'])
        if p.get('status'): qs=qs.filter(status=p['status'].upper())
        if p.get('date_from'): qs=qs.filter(scheduled_date__gte=p['date_from'])
        if p.get('date_to'): qs=qs.filter(scheduled_date__lte=p['date_to'])
        if p.get('search'): qs=qs.filter(Q(name__icontains=p['search'])|Q(audience__name__icontains=p['search']))
        return qs.order_by('-scheduled_start_at')
    def get_object(self):
        try: candidate=AttendanceSession.objects.select_related('audience','unit','created_by').get(pk=self.kwargs['session_id'],organization=self.request.organization)
        except (AttendanceSession.DoesNotExist,ValueError): raise NotFound({'code':'SESSION_NOT_FOUND','message':'Session not found.'})
        if not scoped_sessions(self.request).filter(pk=candidate.pk).exists(): raise SessionAPIError('SESSION_PERMISSION_DENIED','This action is not permitted for the requested session.',403)
        return candidate
    def list(self,request,*args,**kwargs):
        page=self.paginate_queryset(self.get_queryset()); ser=self.get_serializer(page,many=True); return ok({'results':ser.data,'count':self.paginator.page.paginator.count,'page':self.paginator.page.number,'page_size':self.paginator.get_page_size(request)},'Sessions retrieved')
    def retrieve(self,request,*args,**kwargs): return ok(self.get_serializer(self.get_object()).data,'Session retrieved')
    @transaction.atomic
    def create(self,request,*args,**kwargs):
        enforce_plan_limit_or_raise(request.organization,'create_attendance_session',user=request.user,request=request); require_subscription_write(request.organization,'session creation')
        raw_audience=request.data.get('audience_id',request.data.get('audience'))
        if raw_audience:
            from api.models import OrganizationAudience
            candidate=OrganizationAudience.objects.filter(pk=raw_audience).first()
            if candidate and candidate.organization_id!=request.organization.organization_id: raise SessionAPIError('SESSION_PERMISSION_DENIED','The requested audience is unavailable.',403)
        serializer=self.get_serializer(data=request.data); serializer.is_valid(raise_exception=True); audience=serializer.validated_data['audience']; require_audience_operator(request,audience); lock_audience(audience.audience_id)
        requested=str(request.data.get('status','DRAFT')).upper()
        if requested not in {AttendanceSession.DRAFT,AttendanceSession.SCHEDULED}: raise SessionAPIError('SESSION_INVALID_STATE','Sessions may only be created as DRAFT or SCHEDULED.',409)
        session=serializer.save(organization=request.organization,unit=audience.unit,created_by=request.user,status=requested)
        if requested==AttendanceSession.SCHEDULED: ensure_no_overlap(session)
        audit(request,session,'session.created',after=self.get_serializer(session).data); return ok(self.get_serializer(session).data,'Session created successfully',201)
    @transaction.atomic
    def partial_update(self,request,*args,**kwargs):
        session=AttendanceSession.objects.select_for_update().get(pk=kwargs['session_id'],organization=request.organization); require_audience_operator(request,session.audience); require_version(session,request.data.get('version'))
        if session.status not in {session.DRAFT,session.SCHEDULED}: raise SessionAPIError('SESSION_INVALID_STATE','General edits are unavailable after activation.',409)
        target_status=str(request.data.get('status',session.status)).upper()
        if target_status!=session.status and not (session.status==session.DRAFT and target_status==session.SCHEDULED): raise SessionAPIError('SESSION_INVALID_STATE','The requested state transition is invalid.',409)
        before=self.get_serializer(session).data; serializer=self.get_serializer(session,data=request.data,partial=True); serializer.is_valid(raise_exception=True); updated=serializer.save(version=session.version+1,status=target_status)
        if updated.status==updated.SCHEDULED: lock_audience(updated.audience_id); ensure_no_overlap(updated)
        audit(request,updated,'session.edited',before,self.get_serializer(updated).data); return ok(self.get_serializer(updated).data,'Session updated successfully')
    def _transition(self,request,target,message):
        session=transition(request,self.kwargs['session_id'],target,request.data.get('version'),request.data.get('reason')); data=self.get_serializer(session).data
        if target==session.LIVE: data['qr']=issue_qr(session)
        return ok(data,message)
    @action(detail=True,methods=['post'])
    def start(self,request,session_id=None): return self._transition(request,AttendanceSession.LIVE,'Session started successfully')
    @action(detail=True,methods=['post'])
    def complete(self,request,session_id=None): return self._transition(request,AttendanceSession.COMPLETED,'Session completed successfully')
    @action(detail=True,methods=['post'])
    def lock(self,request,session_id=None): return self._transition(request,AttendanceSession.LOCKED,'Session locked successfully')
    @action(detail=True,methods=['post'])
    def archive(self,request,session_id=None): return self._transition(request,AttendanceSession.ARCHIVED,'Session archived successfully')
    @action(detail=True,methods=['post'])
    def cancel(self,request,session_id=None): return self._transition(request,AttendanceSession.CANCELLED,'Session cancelled successfully')
    @action(detail=True,methods=['post'])
    @transaction.atomic
    def extend(self,request,session_id=None):
        from django.utils.dateparse import parse_datetime
        session=AttendanceSession.objects.select_for_update().get(pk=session_id,organization=request.organization); require_audience_operator(request,session.audience); require_version(session,request.data.get('version'))
        if session.status not in {session.SCHEDULED,session.LIVE}: raise SessionAPIError('SESSION_INVALID_STATE','This session cannot be extended.',409)
        end=parse_datetime(str(request.data.get('scheduled_end_at','')))
        if not end or end<=session.scheduled_end_at: raise SessionAPIError('INVALID_SESSION_TIME','New end time must be later.',400)
        lock_audience(session.audience_id); ensure_no_overlap(session,end=end); old=session.scheduled_end_at; session.scheduled_end_at=end; session.version+=1; session.save(); emit(session,'session.extended',{'scheduled_end_at':end.isoformat(),'version':session.version}); audit(request,session,'session.extended',{'scheduled_end_at':old.isoformat()},{'scheduled_end_at':end.isoformat()}); return ok(self.get_serializer(session).data,'Session extended successfully')
    @action(detail=True,methods=['post'],url_path='late-allowance')
    @transaction.atomic
    def late_allowance(self,request,session_id=None):
        session=AttendanceSession.objects.select_for_update().get(pk=session_id,organization=request.organization); require_audience_operator(request,session.audience); require_version(session,request.data.get('version'))
        if session.status not in {session.SCHEDULED,session.LIVE}: raise SessionAPIError('SESSION_INVALID_STATE','Late allowance cannot be changed now.',409)
        try: value=int(request.data.get('late_allowance_minutes'))
        except (TypeError,ValueError): value=-1
        if not 0<=value<=120: raise SessionAPIError('VALIDATION_ERROR','Late allowance must be between 0 and 120.',400)
        old=session.late_allowance_minutes; session.late_allowance_minutes=value; session.version+=1; session.save(); emit(session,'session.late_allowance_updated',{'late_allowance_minutes':value,'version':session.version}); audit(request,session,'session.late_allowance_updated',{'late_allowance_minutes':old},{'late_allowance_minutes':value}); return ok(self.get_serializer(session).data,'Late allowance updated successfully')
    @action(detail=True,methods=['get'])
    def qr(self,request,session_id=None):
        session=self.get_object(); require_audience_operator(request,session.audience); return ok(issue_qr(session),'QR token retrieved')
    @action(detail=True,methods=['get'],url_path='attendance/summary')
    def attendance_summary(self,request,session_id=None):
        session=self.get_object(); records=session.records.all(); eligible=AudienceMember.objects.filter(audience=session.audience,is_active=True).count(); checked=records.count(); present=records.filter(status='PRESENT',corrected_status__isnull=True).count()+records.filter(corrected_status='PRESENT').count(); late=checked-present
        data={'eligible_count':eligible,'checked_in_count':checked,'present_count':present,'late_count':late,'rejected_scan_count':session.rejection_events.count(),'attendance_percentage':round((checked/eligible*100) if eligible else 0,2),'last_updated_at':records.order_by('-updated_at').values_list('updated_at',flat=True).first() or session.updated_at}; return ok(data,'Attendance summary retrieved')
    @action(detail=True,methods=['get'],url_path='attendance')
    def attendance(self,request,session_id=None):
        session=self.get_object(); qs=session.records.select_related('user','organization').order_by('-recorded_at_server'); p=request.query_params
        if p.get('status'): qs=qs.filter(Q(status=p['status'].upper(),corrected_status__isnull=True)|Q(corrected_status=p['status'].upper()))
        if p.get('recorded_from'): qs=qs.filter(recorded_at_server__gte=p['recorded_from'])
        if p.get('recorded_to'): qs=qs.filter(recorded_at_server__lte=p['recorded_to'])
        if p.get('search'): qs=qs.filter(Q(user__username__icontains=p['search'])|Q(user__first_name__icontains=p['search'])|Q(user__last_name__icontains=p['search']))
        page=self.paginate_queryset(qs); return ok({'results':AttendanceRecordSerializer(page,many=True).data,'count':self.paginator.page.paginator.count},'Attendance retrieved')
    @action(detail=True,methods=['get'],url_path='events')
    def events(self,request,session_id=None):
        session=self.get_object(); cursor=request.query_params.get('cursor',0); qs=session.realtime_events.filter(id__gt=cursor).order_by('id')[:200]; events=[{'cursor':e.id,'type':e.event_type,'payload':e.payload,'created_at':e.created_at} for e in qs]; return ok({'snapshot':self.get_serializer(session).data,'events':events,'next_cursor':events[-1]['cursor'] if events else int(cursor)},'Live event feed retrieved')

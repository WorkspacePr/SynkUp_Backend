import csv

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema_view
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, ValidationError
from api.models import AttendanceRecord, AttendanceSession, AudienceMember, OrganizationUserIdentifier
from api.pagination import StandardResultsSetPagination
from api.permissions import CanAccessSession
from api.session_serializers import SessionSerializer
from api.services.attendance_qr_service import issue_qr
from api.services.session_service import SessionAPIError, close_elapsed_sessions, audit, emit, ensure_no_overlap, lock_audience, require_audience_operator, require_subscription_write, require_version, scoped_sessions, transition
from api.services.tenant_context_service import require_tenant_context
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise
from api.docs.session_docs import (
    attendance_roster_docs, attendance_summary_docs, create_session_docs,
    delete_session_docs, events_session_docs, export_attendance_docs,
    extend_session_docs, late_allowance_docs, list_sessions_docs,
    overview_attendance_docs, qr_session_docs, retrieve_session_docs,
    schedule_session_docs, session_action_docs, update_session_docs,
)

def ok(data,message='OK',status_code=200): return Response({'success':True,'data':data,'message':message,'errors':None},status=status_code)

@extend_schema_view(
    list=list_sessions_docs,
    retrieve=retrieve_session_docs,
    create=create_session_docs,
    update=update_session_docs,
    partial_update=update_session_docs,
    destroy=delete_session_docs,
)
class SessionViewSet(viewsets.ModelViewSet):
    queryset=AttendanceSession.objects.none(); serializer_class=SessionSerializer; permission_classes=[IsAuthenticated, CanAccessSession]; pagination_class=StandardResultsSetPagination; lookup_field='session_id'
    def initial(self,request,*args,**kwargs):
        super().initial(request,*args,**kwargs)
        require_tenant_context(request)
        close_elapsed_sessions(scoped_sessions(request).select_related(None))
    def get_throttles(self):
        if getattr(self,'action',None)=='qr': self.throttle_scope='attendance_qr'
        return super().get_throttles()
    def get_queryset(self):
        if getattr(self,'swagger_fake_view',False): return AttendanceSession.objects.none()
        qs=scoped_sessions(self.request); p=self.request.query_params
        audience_id=p.get('audience_id'); unit_id=p.get('unit_id')
        if audience_id: qs=qs.filter(audience_id=audience_id)
        if unit_id: qs=qs.filter(unit_id=unit_id)
        if p.get('audience'):
            value=p['audience'].strip()
            qs=qs.filter(Q(audience_id=value) if value.isdigit() else Q(audience__name__icontains=value))
        if p.get('unit'):
            value=p['unit'].strip()
            qs=qs.filter(Q(unit_id=value) if value.isdigit() else Q(unit__name__icontains=value))
        if p.get('name'): qs=qs.filter(name__icontains=p['name'])
        if p.get('status'):
            status_value=p['status'].strip().upper()
            status_aliases={'ACTIVE':'LIVE','COMPLETED':'COMPLETED','LOCKED':'LOCKED','ARCHIVED':'ARCHIVED'}
            status_value=status_aliases.get(status_value,status_value)
            valid_statuses={choice[0] for choice in AttendanceSession.STATUS_CHOICES}
            if status_value not in valid_statuses: raise ValidationError({'status':'Unsupported session status.'})
            qs=qs.filter(status=status_value)
        if p.get('date_from'): qs=qs.filter(scheduled_date__gte=p['date_from'])
        if p.get('date_to'): qs=qs.filter(scheduled_date__lte=p['date_to'])
        if p.get('search'): qs=qs.filter(Q(name__icontains=p['search'])|Q(unit__name__icontains=p['search'])|Q(audience__name__icontains=p['search']))
        flag_state=p.get('flag_state','all').strip().lower()
        if flag_state not in {'all','flagged','clear'}: raise ValidationError({'flag_state':'Use all, flagged, or clear.'})
        flagged_session_ids=AttendanceRecord.objects.filter(correction_reason__isnull=False).exclude(correction_reason='').values('session_id')
        if flag_state=='flagged': qs=qs.filter(session_id__in=flagged_session_ids)
        elif flag_state=='clear': qs=qs.exclude(session_id__in=flagged_session_ids)
        return qs.order_by('-scheduled_start_at')
    def get_object(self):
        try: candidate=AttendanceSession.objects.select_related('audience','unit','created_by').get(pk=self.kwargs['session_id'],organization=self.request.organization)
        except (AttendanceSession.DoesNotExist,ValueError): raise NotFound({'code':'SESSION_NOT_FOUND','message':'Session not found.'})
        if not scoped_sessions(self.request).filter(pk=candidate.pk).exists(): raise SessionAPIError('SESSION_PERMISSION_DENIED','This action is not permitted for the requested session.',403)
        return candidate
    def list(self,request,*args,**kwargs):
        page=self.paginate_queryset(self.get_queryset()); ser=self.get_serializer(page,many=True)
        results=[]
        for session,payload in zip(page,ser.data):
            eligible=AudienceMember.objects.filter(audience_id=session.audience_id,is_active=True).count()
            attended=session.records.filter(status__in=[AttendanceRecord.PRESENT,AttendanceRecord.LATE]).count()
            flagged=session.records.filter(correction_reason__isnull=False).exclude(correction_reason='').count()
            status_map={'LIVE':'active','COMPLETED':'completed','LOCKED':'locked','ARCHIVED':'archived'}
            payload.update({'status':status_map.get(session.status,session.status.lower()),'present':attended,'eligible':eligible,'flags':flagged})
            results.append(payload)
        return ok({'results':results,'count':self.paginator.page.paginator.count,'page':self.paginator.page.number,'page_size':self.paginator.get_page_size(request),'next':self.paginator.get_next_link(),'previous':self.paginator.get_previous_link()},'Sessions retrieved')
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
    @session_action_docs
    @action(detail=True,methods=['post'])
    def start(self,request,session_id=None): return self._transition(request,AttendanceSession.LIVE,'Session started successfully')
    @schedule_session_docs
    @action(detail=True,methods=['post'])
    def schedule(self,request,session_id=None): return self._transition(request,AttendanceSession.SCHEDULED,'Session scheduled successfully')
    @session_action_docs
    @action(detail=True,methods=['post'])
    def complete(self,request,session_id=None): return self._transition(request,AttendanceSession.COMPLETED,'Session completed successfully')
    @session_action_docs
    @action(detail=True,methods=['post'])
    def lock(self,request,session_id=None): return self._transition(request,AttendanceSession.LOCKED,'Session locked successfully')
    @session_action_docs
    @action(detail=True,methods=['post'])
    def archive(self,request,session_id=None): return self._transition(request,AttendanceSession.ARCHIVED,'Session archived successfully')
    @session_action_docs
    @action(detail=True,methods=['post'])
    def cancel(self,request,session_id=None): return self._transition(request,AttendanceSession.CANCELLED,'Session cancelled successfully')
    @extend_session_docs
    @action(detail=True,methods=['post'])
    @transaction.atomic
    def extend(self,request,session_id=None):
        from django.utils.dateparse import parse_datetime
        session=AttendanceSession.objects.select_for_update().get(pk=session_id,organization=request.organization); require_audience_operator(request,session.audience); require_version(session,request.data.get('version'))
        if session.status not in {session.SCHEDULED,session.LIVE}: raise SessionAPIError('SESSION_INVALID_STATE','This session cannot be extended.',409)
        end=parse_datetime(str(request.data.get('scheduled_end_at','')))
        if not end or end<=session.scheduled_end_at: raise SessionAPIError('INVALID_SESSION_TIME','New end time must be later.',400)
        lock_audience(session.audience_id); ensure_no_overlap(session,end=end); old=session.scheduled_end_at; session.scheduled_end_at=end; session.version+=1; session.save(); emit(session,'session.extended',{'scheduled_end_at':end.isoformat(),'version':session.version}); audit(request,session,'session.extended',{'scheduled_end_at':old.isoformat()},{'scheduled_end_at':end.isoformat()}); return ok(self.get_serializer(session).data,'Session extended successfully')
    @late_allowance_docs
    @action(detail=True,methods=['post'],url_path='late-allowance')
    @transaction.atomic
    def late_allowance(self,request,session_id=None):
        session=AttendanceSession.objects.select_for_update().get(pk=session_id,organization=request.organization); require_audience_operator(request,session.audience); require_version(session,request.data.get('version'))
        if session.status not in {session.SCHEDULED,session.LIVE}: raise SessionAPIError('SESSION_INVALID_STATE','Late allowance cannot be changed now.',409)
        try: value=int(request.data.get('late_allowance_minutes'))
        except (TypeError,ValueError): value=-1
        if not 0<=value<=120: raise SessionAPIError('VALIDATION_ERROR','Late allowance must be between 0 and 120.',400)
        old=session.late_allowance_minutes; session.late_allowance_minutes=value; session.version+=1; session.save(); emit(session,'session.late_allowance_updated',{'late_allowance_minutes':value,'version':session.version}); audit(request,session,'session.late_allowance_updated',{'late_allowance_minutes':old},{'late_allowance_minutes':value}); return ok(self.get_serializer(session).data,'Late allowance updated successfully')
    @qr_session_docs
    @action(detail=True,methods=['get'])
    def qr(self,request,session_id=None):
        session=self.get_object(); require_audience_operator(request,session.audience); return ok(issue_qr(session),'QR token retrieved')
    @attendance_summary_docs
    @action(detail=True,methods=['get'],url_path='attendance/summary')
    def attendance_summary(self,request,session_id=None):
        session=self.get_object(); records=session.records.all(); eligible=AudienceMember.objects.filter(audience=session.audience,is_active=True).count()
        present=records.filter(Q(corrected_status='PRESENT')|Q(corrected_status__isnull=True,status='PRESENT')).count()
        late=records.filter(Q(corrected_status='LATE')|Q(corrected_status__isnull=True,status='LATE')).count()
        flagged=records.filter(correction_reason__isnull=False).exclude(correction_reason='').count(); checked=present+late
        data={'eligible_count':eligible,'checked_in_count':checked,'present_count':present,'late_count':late,'flagged_count':flagged,'rejected_scan_count':session.rejection_events.count(),'attendance_percentage':round((checked/eligible*100) if eligible else 0,2),'last_updated_at':records.order_by('-updated_at').values_list('updated_at',flat=True).first() or session.updated_at}; return ok(data,'Attendance summary retrieved')
    @attendance_roster_docs
    @action(detail=True,methods=['get'],url_path='attendance')
    def attendance(self,request,session_id=None):
        session=self.get_object(); p=request.query_params
        members=list(AudienceMember.objects.filter(audience=session.audience,is_active=True).select_related('user').order_by('user__last_name','user__first_name','user__username'))
        user_ids=[member.user_id for member in members]
        records={record.user_id:record for record in session.records.filter(user_id__in=user_ids).select_related('user')}
        memberships={membership.user_id:membership for membership in session.organization.memberships.filter(user_id__in=user_ids)}
        identifiers=dict(OrganizationUserIdentifier.objects.filter(organization=session.organization,user_id__in=user_ids,is_active=True,is_primary=True).values_list('user_id','identifier_value'))
        rows=[]
        for member in members:
            user=member.user; record=records.get(user.pk); membership=memberships.get(user.pk)
            display_name=(getattr(membership,'display_name',None) or ' '.join(filter(None,[user.first_name,user.last_name])) or user.username).strip()
            reason=(record.correction_reason or '').strip() if record else ''
            if reason: status_label='Flagged'
            elif not record: status_label='Absent'
            else: status_label={'PRESENT':'Present','LATE':'Late'}.get(record.corrected_status or record.status,(record.corrected_status or record.status).title())
            row={'id':str(record.record_id) if record else None,'user_name':display_name,'member_id':identifiers.get(user.pk),'check_in_time':record.recorded_at_server.isoformat() if record and record.recorded_at_server else None,'status':status_label,'method':record.creation_source if record else None,'notes':reason or None}
            rows.append(row)
        if p.get('search'):
            search=p['search'].strip().casefold(); rows=[row for row in rows if search in (row['user_name'] or '').casefold() or search in (row['member_id'] or '').casefold()]
        status_filter=p.get('status','').strip().lower()
        if status_filter:
            allowed={'present':'Present','late':'Late','flagged':'Flagged','absent':'Absent'}
            if status_filter not in allowed: raise ValidationError({'status':'Use present, late, flagged, or absent.'})
            rows=[row for row in rows if row['status']==allowed[status_filter]]
        page=self.paginate_queryset(rows)
        return ok({'results':page,'count':self.paginator.page.paginator.count,'page':self.paginator.page.number,'page_size':self.paginator.get_page_size(request),'next':self.paginator.get_next_link(),'previous':self.paginator.get_previous_link(),'eligible_count':len(members)},'Attendance retrieved')

    @overview_attendance_docs
    @action(detail=False,methods=['get'],url_path='overview')
    def overview(self,request):
        sessions=list(self.get_queryset())
        session_ids=[session.session_id for session in sessions]
        flagged_count=AttendanceRecord.objects.filter(session_id__in=session_ids,correction_reason__isnull=False).exclude(correction_reason='').count()
        rates=[]
        for session in sessions:
            if session.status not in {session.COMPLETED,session.LOCKED,session.ARCHIVED}: continue
            eligible=AudienceMember.objects.filter(audience_id=session.audience_id,is_active=True).count()
            if eligible:
                checked=session.records.filter(status__in=[AttendanceRecord.PRESENT,AttendanceRecord.LATE]).count()
                rates.append(checked/eligible*100)
        data={'total_sessions':len(sessions),'active_sessions':sum(session.status==session.LIVE for session in sessions),'flagged_attendance_records':flagged_count,'validation_mode':'Strict','validation_description':'Online · QR validation enforced','average_attendance_rate':round(sum(rates)/len(rates),2) if rates else 0.0}
        return ok(data,'Attendance overview retrieved')

    @export_attendance_docs
    @action(detail=True,methods=['get'],url_path='attendance/export')
    def attendance_export(self,request,session_id=None):
        session=self.get_object()
        # Reuse the complete, unpaginated eligible roster so absent members are included.
        members=AudienceMember.objects.filter(audience=session.audience,is_active=True).select_related('user').order_by('user__last_name','user__first_name','user__username')
        user_ids=list(members.values_list('user_id',flat=True))
        records={record.user_id:record for record in session.records.filter(user_id__in=user_ids).select_related('user')}
        memberships={membership.user_id:membership for membership in session.organization.memberships.filter(user_id__in=user_ids)}
        identifiers=dict(OrganizationUserIdentifier.objects.filter(organization=session.organization,user_id__in=user_ids,is_active=True,is_primary=True).values_list('user_id','identifier_value'))
        response=HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition']=f'attachment; filename="attendance-{session.session_id}.csv"'
        writer=csv.writer(response); writer.writerow(['user_name','id','time','status','method','notes'])
        for member in members:
            user=member.user; record=records.get(user.pk); membership=memberships.get(user.pk)
            display_name=(getattr(membership,'display_name',None) or ' '.join(filter(None,[user.first_name,user.last_name])) or user.username).strip()
            reason=(record.correction_reason or '').strip() if record else ''
            label='Flagged' if reason else 'Absent' if not record else {'PRESENT':'Present','LATE':'Late'}.get(record.corrected_status or record.status,(record.corrected_status or record.status).title())
            writer.writerow([display_name,identifiers.get(user.pk,''),record.recorded_at_server.isoformat() if record and record.recorded_at_server else '',label,record.creation_source if record else '',reason])
        return response
    @events_session_docs
    @action(detail=True,methods=['get'],url_path='events')
    def events(self,request,session_id=None):
        session=self.get_object(); cursor=request.query_params.get('cursor',0); qs=session.realtime_events.filter(id__gt=cursor).order_by('id')[:200]; events=[{'cursor':e.id,'type':e.event_type,'payload':e.payload,'created_at':e.created_at} for e in qs]; return ok({'snapshot':self.get_serializer(session).data,'events':events,'next_cursor':events[-1]['cursor'] if events else int(cursor)},'Live event feed retrieved')

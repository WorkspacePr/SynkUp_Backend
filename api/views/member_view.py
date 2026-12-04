import re
from datetime import timedelta

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import GenericAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.authentication import JWTAuthentication

from api.member_serializers import (MemberPreferenceSerializer, MemberQuerySerializer,
    MemberScanSerializer, MemberHistoryQuerySerializer, MemberSessionsQuerySerializer)
from api.docs.member_docs import (
    member_scan_docs,
    member_attendance_list_docs,
    member_attendance_detail_docs,
    member_sessions_list_docs,
    member_session_detail_docs,
    member_dashboard_docs,
    member_organisation_docs,
    member_preferences_get_docs,
    member_preferences_update_docs,
)
from api.models import AudienceMember
from api.models.member_models import MemberPreference
from api.permissions import IsActiveMobileTenantUser
from api.services import member_service as service




class MemberBaseView(GenericAPIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated, IsActiveMobileTenantUser]
    serializer_class = MemberQuerySerializer
    query_serializer_class = MemberQuerySerializer

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        request.organization = request.member_membership.organization
        if request.organization.status not in {'active', 'trial'}:
            raise PermissionDenied('Organisation access is restricted.')

    def query(self):
        serializer = self.query_serializer_class(data=self.request.query_params)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def page(self, qs, project, *, server_time=None):
        params = self.query()
        paginator = PageNumberPagination()
        paginator.page_size = params['page_size']
        values = paginator.paginate_queryset(qs, self.request, view=self)
        response = paginator.get_paginated_response([project(value) for value in values])
        if server_time:
            response.data['server_time'] = service.iso(server_time)
        return response


class MemberScanView(MemberBaseView):
    serializer_class = MemberScanSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'attendance_check_in'

    @member_scan_docs
    def post(self, request):
        key = request.headers.get('Idempotency-Key', '')
        if not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', key):
            raise ValidationError({'code': 'invalid_idempotency_key', 'message': 'Provide an Idempotency-Key of 1–128 letters, digits, dots, underscores, colons or hyphens.'})
        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            return Response(dict(status='invalid_qr', code='invalid_qr', message='Provide only a signed QR payload, at most 8192 characters.'), status=400)
        from django.db import OperationalError
        try:
            data, status_code = service.scan(request, serializer.validated_data['payload'], key)
        except OperationalError:
            data, status_code = service.failure('server_error', 'Attendance verification is temporarily unavailable. Please retry.', 503)
        return Response(data, status=status_code)




class MemberAttendanceView(MemberBaseView):
    query_serializer_class = MemberHistoryQuerySerializer

    @member_attendance_list_docs
    def get(self, request):
        params = self.query()
        service.finalize_personal(request)
        qs = service.personal_records(request)
        if params.get('status'):
            qs = qs.filter(member_status=params['status'].upper())
        if params.get('search'):
            qs = qs.filter(Q(session__name__icontains=params['search']) | Q(audience__name__icontains=params['search']))
        qs = service.date_filter(qs, request.query_params, request.organization, 'session__scheduled_start_at')
        return self.page(qs.order_by('-session__scheduled_start_at', '-pk'), service.record_dto)


class MemberAttendanceDetailView(MemberBaseView):
    @member_attendance_detail_docs
    def get(self, request, pk):
        return Response(service.record_dto(get_object_or_404(service.personal_records(request), pk=pk)))


def session_records(request, sessions):
    return dict(service.personal_records(request).filter(session_id__in=[s.pk for s in sessions]).values_list('session_id', 'pk'))


class MemberSessionsView(MemberBaseView):
    query_serializer_class = MemberSessionsQuerySerializer

    @member_sessions_list_docs
    def get(self, request):
        params = self.query()
        now = timezone.now()
        qs = service.date_filter(service.assigned_sessions(request), request.query_params, request.organization, 'scheduled_start_at')
        # State is expressed as database predicates so filtering and pagination stay server-side.
        ended = Q(actual_ended_at__isnull=False) | Q(status__in=['COMPLETED', 'LOCKED', 'ARCHIVED']) | Q(scheduled_end_at__lte=now)
        current = params.get('state')
        if current == 'cancelled':
            qs = qs.filter(status='CANCELLED')
        elif current == 'ended':
            qs = qs.exclude(status='CANCELLED').filter(ended)
        elif current == 'active':
            qs = qs.filter(status='LIVE', scheduled_start_at__lte=now).exclude(ended)
        elif current == 'upcoming':
            qs = qs.exclude(status='CANCELLED').exclude(ended).exclude(status='LIVE', scheduled_start_at__lte=now)
        paginator = PageNumberPagination()
        paginator.page_size = params['page_size']
        sessions = list(paginator.paginate_queryset(qs.order_by('scheduled_start_at', 'pk'), request, view=self))
        records = session_records(request, sessions)
        response = paginator.get_paginated_response([service.session_dto(s, now, records) for s in sessions])
        response.data['server_time'] = service.iso(now)
        return response


class MemberSessionDetailView(MemberBaseView):
    @member_session_detail_docs
    def get(self, request, pk):
        session = get_object_or_404(service.assigned_sessions(request), pk=pk)
        now = timezone.now()
        return Response({'session': service.session_dto(session, now, session_records(request, [session])), 'server_time': service.iso(now)})


class MemberDashboardView(MemberBaseView):
    @member_dashboard_docs
    def get(self, request):
        service.finalize_personal(request)
        now = timezone.now()
        qs = service.assigned_sessions(request)
        active = list(qs.filter(status='LIVE', actual_ended_at__isnull=True, scheduled_start_at__lte=now, scheduled_end_at__gt=now).order_by('scheduled_start_at', 'pk'))
        upcoming = list(qs.filter(status__in=['SCHEDULED', 'LIVE'], actual_ended_at__isnull=True, scheduled_end_at__gt=now).exclude(status='LIVE', scheduled_start_at__lte=now).order_by('scheduled_start_at', 'pk')[:3])
        ended = qs.exclude(status='CANCELLED').filter(Q(actual_ended_at__gte=now-timedelta(hours=2), actual_ended_at__lte=now) | Q(actual_ended_at__isnull=True, scheduled_end_at__gte=now-timedelta(hours=2), scheduled_end_at__lte=now))
        from django.db.models.functions import Coalesce
        recent = ended.annotate(effective_end=Coalesce('actual_ended_at', 'scheduled_end_at')).order_by('-effective_end', '-pk').first()
        records = session_records(request, active + upcoming + ([recent] if recent else []))
        counts = dict(service.personal_records(request).values('member_status').annotate(n=Count('pk')).values_list('member_status', 'n'))
        summary = {key: counts.get(key.upper(), 0) for key in ('present', 'late', 'absent')}
        summary['total'] = sum(summary.values())
        # Python round uses banker's rounding, matching the documented formula.
        summary['attendance_rate'] = round((summary['present'] + summary['late']) / summary['total'] * 100) if summary['total'] else 0
        latest = service.personal_records(request).order_by('-session__scheduled_start_at', '-pk').first()
        return Response(dict(server_time=service.iso(now), summary=summary,
            active_sessions=[service.session_dto(s, now, records) for s in active],
            upcoming_sessions=[service.session_dto(s, now, records) for s in upcoming],
            recently_ended_session=service.session_dto(recent, now, records) if recent else None,
            latest_record=service.record_dto(latest) if latest else None))


class MemberOrganisationView(MemberBaseView):
    @member_organisation_docs
    def get(self, request):
        org = request.organization
        membership = request.member_membership
        audiences = list(AudienceMember.objects.filter(
            user=request.user, is_active=True,
            audience__organization=org, audience__is_active=True,
            audience__is_archived=False, audience__unit__is_active=True,
            audience__unit__is_archived=False,
        ).select_related('audience__unit').order_by('audience__name', 'audience_id'))
        # A member may belong to multiple audiences and even multiple units.
        # The explicit membership unit takes precedence when present.
        unit = membership.unit if membership.unit_id and membership.unit.organization_id == org.pk and membership.unit.is_active and not membership.unit.is_archived else None
        if unit is None and audiences:
            unit = audiences[0].audience.unit
        return Response(dict(id=str(org.pk), name=org.name, subdomain=org.subdomain,
            code=org.subdomain.upper(), logo=request.build_absolute_uri(org.logo.url) if org.logo else None,
            supportEmail=org.official_email or None, timezone=str(service.org_timezone(org)),
            unit={'id': str(unit.pk), 'name': unit.name} if unit else None,
            audiences=[{'id': str(item.audience_id), 'name': item.audience.name,
                        'unitId': str(item.audience.unit_id), 'unitName': item.audience.unit.name}
                       for item in audiences]))


class MemberPreferencesView(MemberBaseView):
    serializer_class = MemberPreferenceSerializer

    @member_preferences_get_docs
    def get(self, request):
        preference, _ = MemberPreference.objects.get_or_create(membership=request.member_membership)
        return Response(MemberPreferenceSerializer(preference).data)

    @member_preferences_update_docs
    def patch(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        preference, _ = MemberPreference.objects.update_or_create(membership=request.member_membership, defaults=serializer.validated_data)
        return Response(MemberPreferenceSerializer(preference).data)

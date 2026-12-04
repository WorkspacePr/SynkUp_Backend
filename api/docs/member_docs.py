"""Mobile member API documentation for drf-spectacular."""

from drf_spectacular.utils import extend_schema as _extend_schema, OpenApiParameter, OpenApiResponse, inline_serializer
from rest_framework import serializers

from api.member_serializers import (
    MemberPreferenceSerializer, MemberRecordSerializer, MemberScanSerializer,
    MemberSessionSerializer, MemberHistoryQuerySerializer, MemberSessionsQuerySerializer,
)


def extend_schema(**kwargs):
    responses = kwargs.pop('responses', None)
    defaults = {400: OpenApiResponse(description='Invalid request or filter.'),
        401: OpenApiResponse(description='Missing, expired or revoked Bearer JWT.'),
        403: OpenApiResponse(description='ACCESS_DENIED for restricted membership/organisation or missing member token context. Existing subscription/plan restriction codes also apply to attendance writes.'),
        404: OpenApiResponse(description='Resource unavailable in own tenant/member scope, or page out of range.'),
        429: OpenApiResponse(description='Request throttled. Honour Retry-After.')}
    defaults.update(responses if isinstance(responses, dict) else {200: responses})
    return _extend_schema(responses=defaults, **kwargs)

def paginated_schema(name, item, timed=False):
    fields = dict(count=serializers.IntegerField(), next=serializers.URLField(allow_null=True),
                  previous=serializers.URLField(allow_null=True), results=item(many=True))
    if timed:
        fields['server_time'] = serializers.DateTimeField()
    return inline_serializer(name, fields=fields)

member_scan_docs = extend_schema(summary='Mark own attendance using a signed QR code', tags=['Member attendance'], parameters=[OpenApiParameter('Idempotency-Key', str, OpenApiParameter.HEADER, required=True)],
        request=MemberScanSerializer, responses={201: inline_serializer('MemberScanSuccess', fields={
            'status': serializers.CharField(), 'record': MemberRecordSerializer(), 'server_time': serializers.DateTimeField()}),
            **{code: inline_serializer('MemberScanError' + str(code), fields={'status': serializers.CharField(), 'code': serializers.CharField(),
                'message': serializers.CharField(), 'existingRecordId': serializers.CharField(required=False)}) for code in (400, 403, 409, 503)}},
        description='Self attendance using the dashboard signed QR. Domain codes: invalid_qr, expired, not_started, closed, wrong_org, ineligible, duplicate, idempotency_conflict, server_error. 401 authentication; 403 membership/account restrictions; 429 scan throttling. Temporary 503 responses are retryable with the same key.')

member_attendance_list_docs = extend_schema(summary='List own attendance records', operation_id='member_attendance_list', tags=['Member attendance'], parameters=[MemberHistoryQuerySerializer], responses=paginated_schema('MemberAttendancePage', MemberRecordSerializer),
        description='Own attendance only. Dates are inclusive session-start dates in the organisation timezone (UTC fallback). Newest start, then descending real ID. Invalid filters: 400; out-of-range page: 404. Finalises eligible ended sessions only.')

member_attendance_detail_docs = extend_schema(summary='Retrieve own attendance record', tags=['Member attendance'], responses=MemberRecordSerializer, description='Own record in the authenticated organisation; other-member/cross-tenant/unknown IDs return 404.')

member_sessions_list_docs = extend_schema(summary='List assigned sessions', operation_id='member_sessions_list', tags=['Member sessions'], parameters=[MemberSessionsQuerySerializer], responses=paginated_schema('MemberSessionPage', MemberSessionSerializer, True),
        description='Assigned audience sessions and retained own attendance history. Dates use organisation timezone (UTC fallback). Lifecycle state is authoritative; administrative roles confer no eligibility.')

member_session_detail_docs = extend_schema(summary='Retrieve an assigned session', tags=['Member sessions'], responses=inline_serializer('MemberSessionDetail', fields={
        'session': MemberSessionSerializer(), 'server_time': serializers.DateTimeField()}), description='Assigned session only; cross-tenant/ineligible IDs return 404. No QR credentials.')

member_dashboard_docs = extend_schema(summary='Get personal attendance dashboard', tags=['Member dashboard'], responses=inline_serializer('MemberDashboard', fields={
        'server_time': serializers.DateTimeField(), 'summary': inline_serializer('MemberSummary', fields={k: serializers.IntegerField() for k in ('present', 'late', 'absent', 'total', 'attendance_rate')}),
        'active_sessions': MemberSessionSerializer(many=True), 'upcoming_sessions': MemberSessionSerializer(many=True),
        'recently_ended_session': MemberSessionSerializer(allow_null=True), 'latest_record': MemberRecordSerializer(allow_null=True)}))

member_organisation_docs = extend_schema(summary='Get own organisation details', tags=['Member organisation'], responses=inline_serializer('MemberOrganisation', fields={
        **{k: serializers.CharField(allow_null=k in {'logo', 'supportEmail'}) for k in ('id', 'name', 'subdomain', 'code', 'logo', 'supportEmail', 'timezone')},
        'unit': inline_serializer('MemberOrganisationUnit', fields={'id': serializers.CharField(), 'name': serializers.CharField()}, allow_null=True),
        'audiences': inline_serializer('MemberOrganisationAudience', fields={
            'id': serializers.CharField(), 'name': serializers.CharField(),
            'unitId': serializers.CharField(), 'unitName': serializers.CharField()}, many=True)}),
        description='Unit and active audience assignments for the authenticated member in this organisation. Unit is null when unassigned; audiences is an empty list when unassigned.')

member_preferences_get_docs = extend_schema(summary='Get personal notification preferences', tags=['Member preferences'], responses=MemberPreferenceSerializer)

member_preferences_update_docs = extend_schema(summary='Update personal notification preferences', tags=['Member preferences'], request=MemberPreferenceSerializer, responses=MemberPreferenceSerializer,
                   description='In-app alerts only. Requires an actual JSON boolean. Unknown fields and empty bodies return 400.')


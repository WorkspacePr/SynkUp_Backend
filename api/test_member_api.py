from datetime import timedelta
from unittest.mock import patch
import jwt

from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import AttendanceRecord, AttendanceSession, AudienceMember, OrganizationUsers
from api.models.member_models import MemberScanRequest
from api.services.attendance_qr_service import issue_qr
from api.services.auth_service import build_tenant_token_pair
from api.services.member_service import finalize_session
from api import test_session_attendance as session_fixtures


@override_settings(QR_SIGNING_KEY='member-tests-signing-key-with-at-least-32-bytes')
class MemberAPITests(APITestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        session_fixtures.SessionAttendanceAPITests.setUp(self)
        OrganizationUsers.objects.filter(organization=self.org, user=self.admin).update(is_primary_admin=True)
        self.membership = OrganizationUsers.objects.get(organization=self.org, user=self.member)
        self.tokens = build_tenant_token_pair(self.member, self.org, self.membership)
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.tokens['access'])
        self.start = timezone.now() - timedelta(minutes=5)
        AudienceMember.objects.filter(user=self.member).update(joined_at=self.start-timedelta(days=1))
        self.session = AttendanceSession.objects.create(organization=self.org, unit=self.unit, audience=self.audience,
            created_by=self.admin, name='Engineering', scheduled_start_at=self.start,
            scheduled_end_at=self.start+timedelta(hours=1), status='LIVE', late_allowance_minutes=10)
        self.payload = issue_qr(self.session)['token']

    def scan(self, key='request-1', payload=None, **extra):
        return self.client.post('/api/member/attendance/scan/', {'payload': payload or self.payload, **extra},
            format='json', HTTP_IDEMPOTENCY_KEY=key)

    def resign(self, **values):
        claims = jwt.decode(self.payload, settings.QR_SIGNING_KEY, algorithms=['HS256'], audience='synkup-attendance')
        claims.update(values)
        return jwt.encode(claims, settings.QR_SIGNING_KEY, algorithm='HS256')

    def test_organisation_shows_only_current_member_assignments(self):
        response = self.client.get('/api/member/organisation/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['unit'], {'id': str(self.unit.pk), 'name': self.unit.name})
        self.assertEqual(response.data['audiences'], [{
            'id': str(self.audience.pk), 'name': self.audience.name,
            'unitId': str(self.unit.pk), 'unitName': self.unit.name,
        }])
        AudienceMember.objects.filter(user=self.member, audience=self.audience).update(is_active=False)
        response = self.client.get('/api/member/organisation/')
        self.assertIsNone(response.data['unit'])
        self.assertEqual(response.data['audiences'], [])

    def test_real_dashboard_qr_scan_and_shared_record(self):
        admin_client = APIClient()
        admin_client.force_authenticate(self.admin)
        generated = admin_client.get(f'/api/v1/sessions/{self.session.pk}/qr/')
        self.assertEqual(generated.status_code, 200, generated.data)
        self.payload = generated.data['data']['token']
        response = self.scan()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['record']['status'], 'Present')
        record = AttendanceRecord.objects.get(pk=response.data['record']['id'])
        self.assertEqual(record.user, self.member)
        self.assertEqual(record.session, self.session)
        self.assertIsNotNone(response.data['record']['confirmedAt'])

    def test_idempotency_replays_exact_response_and_new_key_duplicates(self):
        first = self.scan()
        self.assertEqual(first.status_code, 201, first.data)
        retry = self.scan()
        self.assertEqual(first.data, retry.data)
        self.assertEqual(retry.status_code, 201)
        duplicate = self.scan('request-2')
        self.assertEqual(duplicate.status_code, 409, duplicate.data)
        self.assertEqual(duplicate.data['existingRecordId'], first.data['record']['id'])
        self.assertEqual(AttendanceRecord.objects.count(), 1)
        self.assertEqual(MemberScanRequest.objects.count(), 2)

    def test_idempotency_payload_conflict(self):
        self.scan()
        response = self.scan(payload=self.resign(generation=999))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'idempotency_conflict')

    def test_invalid_key_and_body(self):
        for key in ('', 'bad key', 'x'*129):
            self.assertEqual(self.scan(key).status_code, 400)
        for body in ({'payload': 123}, {'payload': 'x'*8193}, {'payload': 'hello present'}, {'payload': self.payload, 'user_id': self.admin.pk}):
            response = self.client.post('/api/member/attendance/scan/', body, format='json', HTTP_IDEMPOTENCY_KEY='body')
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.data['code'], 'invalid_qr')

    def test_invalid_expired_future_and_malformed_claims(self):
        now = int(timezone.now().timestamp())
        for index, (payload, expected) in enumerate([
            (self.payload[:-8]+'invalid!', 'invalid_qr'),
            (self.resign(iat=now-100, exp=now-30), 'expired'),
            (self.resign(iat=now+100, exp=now+200), 'invalid_qr'),
            (self.resign(session_id='invalid'), 'invalid_qr'),
            (self.resign(jti='invalid'), 'invalid_qr'),
            (self.resign(unit_id='999999'), 'invalid_qr'),
            (self.resign(generation=999), 'invalid_qr'),
        ]):
            response = self.scan(str(index), payload)
            self.assertEqual(response.status_code, 400, response.data)
            self.assertEqual(response.data['code'], expected)

    def test_wrong_organisation_is_generic(self):
        response = self.scan(payload=self.resign(tenant_id=str(self.org.pk+100)))
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(response.data['code'], 'wrong_org')
        self.assertNotIn(str(self.session.pk), str(response.data))

    def test_temporary_configuration_failure_is_retryable(self):
        with override_settings(QR_SIGNING_KEY='short'):
            response = self.scan()
        self.assertEqual(response.status_code, 503)
        self.assertFalse(MemberScanRequest.objects.exists())
        self.assertEqual(self.scan().status_code, 201)

    def test_lifecycle_not_started_early_closed_cancelled_ended(self):
        for index, changes, expected in (
            (0, {'status': 'SCHEDULED'}, 'not_started'),
            (1, {'status': 'LIVE', 'actual_ended_at': timezone.now()}, 'closed'),
            (2, {'status': 'CANCELLED', 'actual_ended_at': None}, 'closed'),
            (3, {'status': 'LIVE', 'scheduled_end_at': timezone.now()-timedelta(seconds=1)}, 'closed')):
            AttendanceSession.objects.filter(pk=self.session.pk).update(**changes)
            response = self.scan(str(index))
            self.assertEqual(response.status_code, 409, response.data)
            self.assertEqual(response.data['code'], expected)

    def test_future_live_session_is_not_started(self):
        AttendanceSession.objects.filter(pk=self.session.pk).update(scheduled_start_at=timezone.now()+timedelta(minutes=1))
        self.assertEqual(self.scan().data['code'], 'not_started')

    def test_late_classification(self):
        AttendanceSession.objects.filter(pk=self.session.pk).update(late_allowance_minutes=0)
        response = self.scan()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['record']['status'], 'Late')

    def test_admin_role_does_not_grant_eligibility(self):
        admin_membership = OrganizationUsers.objects.get(user=self.admin, organization=self.org)
        tokens = build_tenant_token_pair(self.admin, self.org, admin_membership)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer '+tokens['access'])
        response = self.scan()
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(response.data['code'], 'ineligible')
        self.assertEqual(self.client.get('/api/member/sessions/').data['count'], 0)
        self.assertEqual(self.client.get(f'/api/member/sessions/{self.session.pk}/').status_code, 404)

    def test_unauthenticated_expired_and_restricted_membership(self):
        self.client.credentials()
        self.assertEqual(self.client.get('/api/member/dashboard/').status_code, 401)
        from rest_framework_simplejwt.tokens import AccessToken
        expired = AccessToken(self.tokens['access'])
        expired.set_exp(lifetime=timedelta(seconds=-5))
        self.client.credentials(HTTP_AUTHORIZATION='Bearer '+str(expired))
        self.assertEqual(self.client.get('/api/member/dashboard/').status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer '+self.tokens['access'])
        for field, value in [('membership_status', 'suspended'), ('access_status', 'suspended'), ('is_active', False)]:
            original = getattr(self.membership, field)
            OrganizationUsers.objects.filter(pk=self.membership.pk).update(**{field: value})
            self.assertEqual(self.client.get('/api/member/dashboard/').status_code, 403)
            OrganizationUsers.objects.filter(pk=self.membership.pk).update(**{field: original})
        self.org.status = 'suspended'
        self.org.save()
        self.assertEqual(self.client.get('/api/member/dashboard/').status_code, 403)

    def test_ownership_and_tenant_isolation(self):
        record = self.scan().data['record']
        self.assertEqual(self.client.get('/api/member/attendance/'+record['id']+'/').status_code, 200)
        AttendanceRecord.objects.filter(pk=record['id']).update(user=self.admin)
        self.assertEqual(self.client.get('/api/member/attendance/'+record['id']+'/').status_code, 404)
        self.assertEqual(self.client.get('/api/member/attendance/').data['count'], 0)
        from api.models import Organizations
        other = Organizations.objects.create(name='Other', slug='other', subdomain='other', status='active')
        # No client tenant selector may change the organisation authority.
        response = self.client.get('/api/member/organisation/', {'organization_id': other.pk})
        self.assertEqual(response.data['id'], str(self.org.pk))
        AttendanceSession.objects.filter(pk=self.session.pk).update(organization=other)
        self.assertEqual(self.client.get(f'/api/member/sessions/{self.session.pk}/').status_code, 404)

    def test_history_filters_validation_and_pagination(self):
        self.scan()
        response = self.client.get('/api/member/attendance/', {'search': 'engineer', 'status': 'Present', 'page_size': 1})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(self.client.get('/api/member/attendance/', {'search': 'unknown'}).data['results'], [])
        for params in ({'status': 'pending'}, {'date_from': '2026-02-30'}, {'date_from': '2026-02-02', 'date_to': '2026-01-01'}, {'page': 0}, {'page_size': 101}, {'page_size': 'bad'}):
            self.assertEqual(self.client.get('/api/member/attendance/', params).status_code, 400, params)
        self.assertEqual(self.client.get('/api/member/attendance/', {'page': 2}).status_code, 404)

    def test_org_timezone_date_boundaries(self):
        self.scan()
        self.org.timezone = 'Africa/Lagos'
        self.org.save()
        from datetime import datetime, timezone as dt_timezone
        start = datetime(2026, 11, 17, 23, 30, tzinfo=dt_timezone.utc)
        AttendanceSession.objects.filter(pk=self.session.pk).update(scheduled_start_at=start, scheduled_end_at=start+timedelta(hours=1))
        response = self.client.get('/api/member/attendance/', {'date_from': '2026-11-18', 'date_to': '2026-11-18'})
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(self.client.get('/api/member/attendance/', {'date_to': '2026-11-17'}).data['count'], 0)

    def test_absence_finalisation_summary_and_nullable_confirmation(self):
        self.assertEqual(self.client.get('/api/member/dashboard/').data['summary']['absent'], 0)
        AttendanceSession.objects.filter(pk=self.session.pk).update(status='COMPLETED', actual_ended_at=timezone.now())
        dashboard = self.client.get('/api/member/dashboard/')
        self.assertEqual(dashboard.status_code, 200, dashboard.data)
        self.assertEqual(dashboard.data['summary'], dict(present=0, late=0, absent=1, total=1, attendance_rate=0))
        history = self.client.get('/api/member/attendance/')
        self.assertEqual(history.data['count'], 1)
        self.assertIsNone(history.data['results'][0]['confirmedAt'])
        self.assertEqual(history.data['results'][0]['status'], 'Absent')
        self.assertEqual(AttendanceRecord.objects.count(), 1)

    def test_no_absence_for_cancelled_or_prejoin_sessions(self):
        AttendanceSession.objects.filter(pk=self.session.pk).update(status='CANCELLED')
        finalize_session(self.session.pk)
        self.assertFalse(AttendanceRecord.objects.exists())
        AttendanceSession.objects.filter(pk=self.session.pk).update(status='COMPLETED')
        AudienceMember.objects.filter(user=self.member).update(joined_at=timezone.now())
        finalize_session(self.session.pk)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_dashboard_active_upcoming_recent_and_consistent_summary(self):
        self.scan()
        dashboard = self.client.get('/api/member/dashboard/').data
        self.assertEqual(len(dashboard['active_sessions']), 1)
        self.assertFalse(dashboard['active_sessions'][0]['canMarkAttendance'])
        self.assertEqual(dashboard['summary']['attendance_rate'], 100)
        self.assertEqual(dashboard['summary']['total'], self.client.get('/api/member/attendance/').data['count'])
        AttendanceSession.objects.filter(pk=self.session.pk).update(status='COMPLETED', actual_ended_at=timezone.now())
        dashboard = self.client.get('/api/member/dashboard/').data
        self.assertEqual(dashboard['active_sessions'], [])
        self.assertEqual(dashboard['recently_ended_session']['state'], 'ended')

    def test_session_state_filter_and_no_qr_secrets(self):
        response = self.client.get('/api/member/sessions/', {'state': 'active'})
        self.assertEqual(response.data['count'], 1)
        self.assertTrue(response.data['results'][0]['canMarkAttendance'])
        self.assertNotIn('token', str(response.data))
        self.assertEqual(self.client.get('/api/member/sessions/', {'state': 'ended'}).data['count'], 0)
        detail = self.client.get(f'/api/member/sessions/{self.session.pk}/')
        self.assertIn('server_time', detail.data)
        self.assertEqual(detail.data['session']['state'], 'active')

    def test_preferences_default_strict_validation_and_persistence(self):
        url = '/api/member/preferences/'
        self.assertEqual(self.client.get(url).data, {'session_alerts_enabled': True})
        for data in ({}, {'unknown': True}, {'session_alerts_enabled': 'false'}, {'session_alerts_enabled': 1}, {'session_alerts_enabled': None}):
            self.assertEqual(self.client.patch(url, data, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'session_alerts_enabled': False}, format='json').status_code, 200)
        self.assertEqual(self.client.get(url).data, {'session_alerts_enabled': False})

    def test_database_uniqueness_remains_enforced(self):
        self.scan()
        record = AttendanceRecord.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            AttendanceRecord.objects.bulk_create([AttendanceRecord(organization=self.org, unit=self.unit, audience=self.audience,
                session=self.session, user=self.member, status='PRESENT', original_status='PRESENT', recorded_at_server=record.recorded_at_server)])

    def test_logout_requires_bound_refresh_and_revokes_refresh(self):
        self.assertEqual(self.client.post('/api/member/auth/logout/', {}, format='json').status_code, 400)
        admin_tokens = build_tenant_token_pair(self.admin, self.org, OrganizationUsers.objects.get(user=self.admin, organization=self.org))
        self.assertEqual(self.client.post('/api/member/auth/logout/', {'refresh': admin_tokens['refresh']}, format='json').status_code, 400)
        response = self.client.post('/api/member/auth/logout/', {'refresh': self.tokens['refresh']}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.client.post('/api/member/auth/refresh/', {'refresh': self.tokens['refresh']}, format='json').status_code, 401)

    def test_scan_uses_existing_throttle_convention(self):
        with patch('rest_framework.throttling.ScopedRateThrottle.THROTTLE_RATES', {'attendance_check_in': '1/min'}):
            self.assertEqual(self.scan().status_code, 201)
            response = self.scan('another-key')
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.data['code'], 'THROTTLED')

    def test_me_does_not_issue_tokens_and_password_change_revokes_access(self):
        response = self.client.get('/api/member/auth/me/')
        self.assertNotIn('tokens', response.data)
        for key in ('user', 'organization', 'membership', 'access', 'onboarding', 'redirect_target'):
            self.assertIn(key, response.data)
        self.member.set_password('ChangedPassword123!')
        self.member.save()
        self.assertEqual(self.client.get('/api/member/dashboard/').status_code, 401)

    def test_rotation_revokes_previous_qr_and_checks_database_binding(self):
        from api.models import AttendanceQRToken
        current = AttendanceQRToken.objects.get(session=self.session)
        AttendanceQRToken.objects.create(organization=self.org, unit=self.unit, audience=self.audience,
            session=self.session, generation=current.generation+1, issued_at=timezone.now(),
            expires_at=timezone.now()+timedelta(seconds=30))
        response = self.scan()
        self.assertEqual(response.data['code'], 'invalid_qr')

    def test_corrected_outcome_matches_history_filter_and_dashboard(self):
        self.scan()
        AttendanceRecord.objects.update(corrected_status='LATE')
        self.assertEqual(self.client.get('/api/member/attendance/', {'status': 'Late'}).data['count'], 1)
        self.assertEqual(self.client.get('/api/member/dashboard/').data['summary']['late'], 1)
        self.assertEqual(self.client.get('/api/member/attendance/').data['results'][0]['status'], 'Late')

    def test_retains_own_history_after_audience_removal(self):
        self.scan()
        AudienceMember.objects.filter(user=self.member).update(is_active=False)
        self.assertEqual(self.client.get('/api/member/attendance/').data['count'], 1)
        self.assertEqual(self.client.get(f'/api/member/sessions/{self.session.pk}/').status_code, 200)
        self.assertFalse(self.client.get(f'/api/member/sessions/{self.session.pk}/').data['session']['canMarkAttendance'])

    def test_list_query_count_does_not_grow_per_session(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        with CaptureQueriesContext(connection) as first:
            self.client.get('/api/member/sessions/')
        for index in range(4):
            AttendanceSession.objects.create(organization=self.org, unit=self.unit, audience=self.audience,
                created_by=self.admin, name='Extra '+str(index), scheduled_start_at=self.start,
                scheduled_end_at=self.start+timedelta(hours=1), status='LIVE')
        with CaptureQueriesContext(connection) as many:
            self.client.get('/api/member/sessions/')
        self.assertEqual(len(first), len(many))

    def test_mobile_reset_organisation_binding_single_use_and_enumeration(self):
        from django.core import signing
        from base64 import urlsafe_b64encode
        from django.utils.encoding import force_bytes
        from api.services.auth_service import token_generator
        uid = urlsafe_b64encode(force_bytes(self.member.pk)).decode('utf-8')
        raw_token = token_generator.make_token(self.member)
        wrapped = signing.dumps({'token': raw_token, 'subdomain': self.org.subdomain, 'uid': uid}, salt='member-password-reset')
        body = {'organization_hint': {'subdomain': self.org.subdomain}, 'uid': uid,
                'token': wrapped, 'new_password': 'NewSecurePassword456!'}
        wrong = dict(body, organization_hint={'subdomain': 'other-tenant'})
        self.assertEqual(self.client.post('/api/member/auth/reset-password/', wrong, format='json').status_code, 400)
        self.assertEqual(self.client.post('/api/member/auth/reset-password/', body, format='json').status_code, 200)
        self.assertEqual(self.client.post('/api/member/auth/reset-password/', body, format='json').status_code, 400)
        self.client.credentials()
        with patch('api.services.auth_service.send_html_email') as sender:
            exists = self.client.post('/api/member/auth/forgot-password/', {'email': self.member.email,
                'organization_hint': {'subdomain': self.org.subdomain}}, format='json')
            self.assertTrue(sender.called)
            text = sender.call_args.args[3]
            from urllib.parse import urlparse, parse_qs
            link = next(line for line in text.splitlines() if line.startswith('http'))
            token = parse_qs(urlparse(link).query)['token'][0]
            self.assertEqual(signing.loads(token, salt='member-password-reset')['subdomain'], self.org.subdomain)
            from django.urls import reverse
            web_body = dict(body, token=token, new_password="AnotherSecurePassword789!")
            self.assertEqual(self.client.post(reverse("tenant-password-reset-confirm"), web_body, format="json").status_code, 200)
            unknown = self.client.post('/api/member/auth/forgot-password/', {'email': 'unknown@example.test',
                'organization_hint': {'subdomain': self.org.subdomain}}, format='json')
            self.assertEqual(exists.data, unknown.data)

    def test_registration_requires_unused_bound_invitation(self):
        from api.models import Invitations
        self.client.credentials()
        self.assertEqual(self.client.post('/api/member/auth/register/', {'password': 'NewSecurePassword456!'}, format='json').status_code, 400)
        invitation = Invitations.objects.create(organization=self.org, invited_by=self.admin,
            invited_email=self.member.email, token='used-mobile-invitation', purpose=Invitations.PURPOSE_USER_ACCESS,
            provisioned_membership=self.membership, status=Invitations.STATUS_ACCEPTED,
            expires_at=timezone.now()+timedelta(days=1))
        response = self.client.post('/api/member/auth/register/', {'token': invitation.token,
            'password': 'NewSecurePassword456!', 'password_confirm': 'NewSecurePassword456!'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)

    def test_fresh_registration_uses_invitation_service_once(self):
        from api.models import Invitations, OrganizationRole
        self.client.credentials()
        self.member.set_unusable_password()
        self.member.save()
        OrganizationUsers.objects.filter(pk=self.membership.pk).update(access_status='invited')
        role = OrganizationRole.objects.create(organization=self.org, name='Member')
        invitation = Invitations.objects.create(organization=self.org, invited_by=self.admin,
            invited_email=self.member.email, token='fresh-mobile-invitation', purpose=Invitations.PURPOSE_USER_ACCESS,
            provisioned_membership=self.membership, invited_role=role,
            expires_at=timezone.now()+timedelta(days=1))
        body = {'token': invitation.token, 'password': 'NewSecurePassword456!', 'password_confirm': 'NewSecurePassword456!'}
        response = self.client.post('/api/member/auth/register/', body, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(body['password']))
        self.assertEqual(self.client.post('/api/member/auth/register/', body, format='json').status_code, 400)

    def test_auth_login_refresh_and_identity_preserve_mobile_fields(self):
        self.client.credentials()
        response = self.client.post('/api/member/auth/login/', {'organization_identifier': self.org.subdomain,
            'login_identifier': self.member.email, 'password': 'pass', 'remember': False}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        for key in ('user', 'organization', 'membership', 'access', 'onboarding', 'redirect_target', 'tokens'):
            self.assertIn(key, response.data)
        refreshed = self.client.post('/api/member/auth/refresh/', {'refresh': response.data['tokens']['refresh']}, format='json')
        self.assertEqual(refreshed.status_code, 200, refreshed.data)
        self.assertEqual(set(refreshed.data), {'access', 'refresh'})


from rest_framework.test import APIClient, APITransactionTestCase
from django.db import close_old_connections
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


@override_settings(QR_SIGNING_KEY='member-tests-signing-key-with-at-least-32-bytes')
class MemberScanConcurrencyTests(APITransactionTestCase):
    def setUp(self):
        from django.core.management import call_command
        from io import StringIO
        call_command('seed_reference_data', stdout=StringIO())
        MemberAPITests.setUp(self)

    def run_scans(self, same_key):
        barrier = Barrier(2)
        def worker(index):
            close_old_connections()
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION='Bearer '+self.tokens['access'])
            barrier.wait(timeout=10)
            try:
                return client.post('/api/member/attendance/scan/', {'payload': self.payload}, format='json',
                    HTTP_IDEMPOTENCY_KEY='parallel' if same_key else 'parallel-'+str(index))
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(worker, range(2)))
        # SQLite has database-level write locks rather than row locks. A lock
        # failure must be retryable; PostgreSQL serialises on the membership row.
        for index, response in enumerate(responses):
            self.assertIn(response.status_code, (201, 409, 503), getattr(response, 'data', None))
            if response.status_code == 503:
                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION='Bearer '+self.tokens['access'])
                responses[index] = client.post('/api/member/attendance/scan/', {'payload': self.payload}, format='json',
                    HTTP_IDEMPOTENCY_KEY='parallel' if same_key else 'parallel-'+str(index))
        self.assertEqual(AttendanceRecord.objects.count(), 1)
        if same_key:
            self.assertEqual([r.status_code for r in responses], [201, 201])
            self.assertEqual(responses[0].data, responses[1].data)
        else:
            self.assertEqual(sorted(r.status_code for r in responses), [201, 409])

    def test_concurrent_same_key_returns_one_completed_result(self):
        self.run_scans(True)

    def test_concurrent_new_keys_create_one_record(self):
        self.run_scans(False)

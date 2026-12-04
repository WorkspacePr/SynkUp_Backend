from datetime import timedelta
import csv
from io import StringIO
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (AttendanceRecord, AttendanceSession, AudienceMember, OrganizationAudience,
    OrganizationModules, OrganizationRole, OrganizationSubscription, OrganizationUserIdentifier, OrganizationUserRole, OrganizationUsers, Organizations, Plan, Modules, Unit, Users)


@override_settings(QR_SIGNING_KEY='test-qr-signing-key-with-more-than-32-bytes')
class SessionAttendanceAPITests(APITestCase):
    def setUp(self):
        self.org=Organizations.objects.create(name='Tenant',slug='tenant-session-tests',subdomain='tenant-session-tests',official_email='owner@tenant.test',status='active')
        module=Modules.objects.create(module_id=991,module_name='Attendance',description='Attendance',is_active=True); plan=Plan.objects.create(plan='session-test-plan',amount_monthly='1.00',amount_yearly='10.00',is_active=True); plan.modules.add(module); OrganizationSubscription.objects.create(organization=self.org,status='active',plan=plan); OrganizationModules.objects.create(organization=self.org,module=module,is_enabled=True)
        self.unit=Unit.objects.create(organization=self.org,name='Unit',status='active')
        self.audience=OrganizationAudience.objects.create(organization=self.org,unit=self.unit,name='Audience',audience_type='team')
        self.admin=Users.objects.create_user(email='admin@tenant.test',username='session-admin',password='pass')
        self.member=Users.objects.create_user(email='member@tenant.test',username='session-member',password='pass')
        for user,kind in ((self.admin,'admin'),(self.member,'member')): OrganizationUsers.objects.create(organization=self.org,user=user,membership_type=kind,membership_status='active',access_status='active')
        role=OrganizationRole.objects.create(organization=self.org,name='Audience Admin'); OrganizationUserRole.objects.create(organization=self.org,user=self.admin,role=role,unit=self.unit,audience=self.audience)
        AudienceMember.objects.create(audience=self.audience,user=self.member)
        self.client.force_authenticate(self.admin)

    def payload(self,**changes):
        start=timezone.now()-timedelta(seconds=1); data={'audience_id':self.audience.pk,'name':'MVP Session','scheduled_date':start.date().isoformat(),'scheduled_start_at':start.isoformat(),'scheduled_end_at':(start+timedelta(hours=1)).isoformat(),'late_allowance_minutes':10,'eligibility_rule':{'type':'audience_members'},'qr_refresh_interval_seconds':30,'status':'SCHEDULED'}; data.update(changes); return data

    def create_session(self):
        response=self.client.post('/api/v1/sessions/',self.payload(),format='json'); self.assertEqual(response.status_code,201,response.data); return response.data['data']

    def create_draft_session(self, **changes):
        payload=self.payload(status='DRAFT', **changes)
        response=self.client.post('/api/v1/sessions/',payload,format='json')
        self.assertEqual(response.status_code,201,response.data)
        return response.data['data']

    def make_session(self, *, organization=None, unit=None, audience=None, name='Screen Session', status=AttendanceSession.COMPLETED, created_by=None):
        organization=organization or self.org; unit=unit or self.unit; audience=audience or self.audience
        start=timezone.now()+timedelta(days=2)
        return AttendanceSession.objects.create(
            organization=organization, unit=unit, audience=audience,
            created_by=created_by or self.admin, name=name,
            scheduled_date=start.date(), scheduled_start_at=start,
            scheduled_end_at=start+timedelta(hours=1),
            late_allowance_minutes=10, eligibility_rule={'type':'audience_members'},
            qr_refresh_interval_seconds=30, status=status,
        )

    def test_start_and_close_at_schedule_boundaries(self):
        session = self.make_session(status=AttendanceSession.SCHEDULED)
        url = f"/api/v1/sessions/{session.pk}/"
        def start():
            return self.client.post(url + 'start/', {'version': 1}, format='json')
        self.assertFalse(self.client.get(url).data['data']['actions']['start'])
        self.assertEqual(start().status_code, 409)
        with patch('django.utils.timezone.now', return_value=session.scheduled_start_at):
            self.assertEqual(self.client.get(url).data['data']['display_status'], 'ready_to_start')
            self.assertEqual(start().status_code, 200)
        never_started = self.make_session(status=AttendanceSession.SCHEDULED)
        with patch('django.utils.timezone.now', return_value=never_started.scheduled_end_at):
            self.assertEqual(self.client.get(url).data['data']['status'], 'COMPLETED')
            self.assertEqual(self.client.get(url + 'qr/').status_code, 409)
            never_url = f"/api/v1/sessions/{never_started.pk}/"
            self.assertEqual(self.client.get(never_url).data['data']['status'], 'EXPIRED')
            self.assertEqual(self.client.post(never_url + 'start/', {'version': 2}, format='json').status_code, 409)
        session.refresh_from_db()
        self.assertEqual(session.actual_ended_at, session.scheduled_end_at)
        self.assertFalse(never_started.records.exists())

    def test_assigned_audience_admin_can_create_start_and_get_signed_qr(self):
        created=self.create_session(); response=self.client.post(f"/api/v1/sessions/{created['id']}/start/",{'version':created['version']},format='json'); self.assertEqual(response.status_code,200,response.data); self.assertEqual(response.data['data']['status'],'LIVE'); self.assertEqual(response.data['data']['qr']['token'].count('.'),2)

    def test_draft_schedule_then_start_lifecycle_and_actions(self):
        draft=self.create_draft_session()
        self.assertEqual(draft['status'],'DRAFT')
        self.assertTrue(draft['actions']['schedule'])
        self.assertFalse(draft['actions']['start'])

        scheduled=self.client.post(
            f"/api/v1/sessions/{draft['id']}/schedule/",
            {'version':draft['version']},format='json',
        )
        self.assertEqual(scheduled.status_code,200,scheduled.data)
        scheduled_data=scheduled.data['data']
        self.assertEqual(scheduled_data['status'],'SCHEDULED')
        self.assertEqual(scheduled_data['version'],draft['version']+1)
        self.assertFalse(scheduled_data['actions']['schedule'])
        self.assertTrue(scheduled_data['actions']['start'])

        started=self.client.post(
            f"/api/v1/sessions/{draft['id']}/start/",
            {'version':scheduled_data['version']},format='json',
        )
        self.assertEqual(started.status_code,200,started.data)
        live=started.data['data']
        self.assertEqual(live['status'],'LIVE')
        self.assertEqual(live['version'],scheduled_data['version']+1)
        self.assertFalse(live['actions']['schedule'])
        self.assertFalse(live['actions']['start'])

    def test_draft_cannot_start_and_stale_or_repeated_schedule_is_controlled(self):
        draft=self.create_draft_session()
        direct_start=self.client.post(
            f"/api/v1/sessions/{draft['id']}/start/",
            {'version':draft['version']},format='json',
        )
        self.assertEqual(direct_start.status_code,409,direct_start.data)

        stale=self.client.post(
            f"/api/v1/sessions/{draft['id']}/schedule/",
            {'version':999},format='json',
        )
        self.assertEqual(stale.status_code,409,stale.data)
        self.assertEqual(int(stale.data['current_version']),draft['version'])

        scheduled=self.client.post(
            f"/api/v1/sessions/{draft['id']}/schedule/",
            {'version':draft['version']},format='json',
        ).data['data']
        repeated=self.client.post(
            f"/api/v1/sessions/{draft['id']}/schedule/",
            {'version':scheduled['version']},format='json',
        )
        self.assertEqual(repeated.status_code,409,repeated.data)
        self.assertEqual(repeated.data['current_session']['status'],'SCHEDULED')
        self.assertEqual(int(repeated.data['current_session']['version']),scheduled['version'])

    def test_qr_is_unavailable_before_live_and_includes_refresh_interval_when_live(self):
        draft=self.create_draft_session()
        draft_qr=self.client.get(f"/api/v1/sessions/{draft['id']}/qr/")
        self.assertEqual(draft_qr.status_code,409,draft_qr.data)
        scheduled=self.client.post(
            f"/api/v1/sessions/{draft['id']}/schedule/",
            {'version':draft['version']},format='json',
        ).data['data']
        scheduled_qr=self.client.get(f"/api/v1/sessions/{draft['id']}/qr/")
        self.assertEqual(scheduled_qr.status_code,409,scheduled_qr.data)
        live=self.client.post(
            f"/api/v1/sessions/{draft['id']}/start/",
            {'version':scheduled['version']},format='json',
        ).data['data']
        qr=self.client.get(f"/api/v1/sessions/{draft['id']}/qr/")
        self.assertEqual(qr.status_code,200,qr.data)
        self.assertEqual(qr.data['data']['qr_refresh_interval_seconds'],30)
        self.assertEqual(qr.data['data']['session_code'],draft['id'])
        self.assertEqual(live['qr']['qr_refresh_interval_seconds'],30)

    def test_schedule_rejects_unassigned_audience_scope(self):
        other_audience=OrganizationAudience.objects.create(
            organization=self.org,unit=self.unit,name='Unassigned schedule audience',audience_type='team'
        )
        session=self.make_session(audience=other_audience,status=AttendanceSession.DRAFT)
        response=self.client.post(
            f'/api/v1/sessions/{session.pk}/schedule/',{'version':session.version},format='json'
        )
        self.assertEqual(response.status_code,403,response.data)

    def test_unit_admin_cannot_schedule_session_in_an_unassigned_unit(self):
        other_unit=Unit.objects.create(organization=self.org,name='Unassigned schedule unit',status='active')
        other_audience=OrganizationAudience.objects.create(
            organization=self.org,unit=other_unit,name='Other unit schedule audience',audience_type='team'
        )
        session=self.make_session(unit=other_unit,audience=other_audience,status=AttendanceSession.DRAFT)
        unit_admin=Users.objects.create_user(
            email='schedule-unit@tenant.test',username='schedule-unit-admin',password='pass'
        )
        OrganizationUsers.objects.create(
            organization=self.org,user=unit_admin,membership_type='admin',
            membership_status='active',access_status='active'
        )
        role=OrganizationRole.objects.create(organization=self.org,name='Unit Admin')
        OrganizationUserRole.objects.create(
            organization=self.org,user=unit_admin,role=role,unit=self.unit
        )
        self.client.force_authenticate(unit_admin)
        response=self.client.post(
            f'/api/v1/sessions/{session.pk}/schedule/',{'version':session.version},format='json'
        )
        self.assertEqual(response.status_code,403,response.data)

    def test_unit_admin_can_create_in_assigned_unit(self):
        unit_admin=Users.objects.create_user(email='unit@tenant.test',username='unit-admin',password='pass'); OrganizationUsers.objects.create(organization=self.org,user=unit_admin,membership_type='admin',membership_status='active',access_status='active'); role=OrganizationRole.objects.create(organization=self.org,name='Unit Admin'); OrganizationUserRole.objects.create(organization=self.org,user=unit_admin,role=role,unit=self.unit); self.client.force_authenticate(unit_admin)
        response=self.client.post('/api/v1/sessions/',self.payload(),format='json'); self.assertEqual(response.status_code,201)

    def test_overlap_and_version_conflict(self):
        created=self.create_session(); response=self.client.post('/api/v1/sessions/',self.payload(name='Overlap'),format='json'); self.assertEqual(response.status_code,409); response=self.client.patch(f"/api/v1/sessions/{created['id']}/",{'version':999,'name':'No'},format='json'); self.assertEqual(response.status_code,409)

    def test_check_in_present_and_duplicate_rejected(self):
        created=self.create_session(); started=self.client.post(f"/api/v1/sessions/{created['id']}/start/",{'version':created['version']},format='json').data['data']; token=started['qr']['token']; self.client.force_authenticate(self.member)
        first=self.client.post('/api/v1/attendance/check-in/',{'qr_token':token},format='json'); self.assertEqual(first.status_code,201,first.data); self.assertEqual(first.data['data']['status'],'PRESENT'); duplicate=self.client.post('/api/v1/attendance/check-in/',{'qr_token':token},format='json'); self.assertEqual(duplicate.status_code,409)

    def test_completed_session_rejects_qr(self):
        created=self.create_session(); started=self.client.post(f"/api/v1/sessions/{created['id']}/start/",{'version':created['version']},format='json').data['data']; self.client.post(f"/api/v1/sessions/{created['id']}/complete/",{'version':started['version']},format='json'); self.client.force_authenticate(self.member); response=self.client.post('/api/v1/attendance/check-in/',{'qr_token':started['qr']['token']},format='json'); self.assertEqual(response.status_code,409)

    def test_database_duplicate_constraint(self):
        session=AttendanceSession.objects.create(organization=self.org,unit=self.unit,audience=self.audience,created_by=self.admin,name='Constraint',scheduled_date=timezone.localdate(),scheduled_start_at=timezone.now(),scheduled_end_at=timezone.now()+timedelta(hours=1),late_allowance_minutes=10,eligibility_rule={'type':'audience_members'},qr_refresh_interval_seconds=30,status='LIVE')
        kwargs=dict(organization=self.org,unit=self.unit,audience=self.audience,session=session,user=self.member,recorded_at_server=timezone.now(),status='PRESENT',original_status='PRESENT'); AttendanceRecord.objects.create(**kwargs)
        with self.assertRaises(IntegrityError):
            with transaction.atomic(): AttendanceRecord.objects.create(**kwargs)

    def test_subscription_grace_blocks_creation(self):
        subscription=OrganizationSubscription.objects.get(organization=self.org); subscription.status='grace'; subscription.save(update_fields=['status']); response=self.client.post('/api/v1/sessions/',self.payload(),format='json'); self.assertEqual(response.status_code,403)

    def test_attendance_overview_summary_roster_and_csv_contract(self):
        session=self.make_session(name='Finished session')
        absent=Users.objects.create_user(email='absent@tenant.test',username='absent-member',password='pass')
        OrganizationUsers.objects.create(organization=self.org,user=absent,membership_type='member',membership_status='active',access_status='active',display_name='Absent Member')
        AudienceMember.objects.create(audience=self.audience,user=absent)
        OrganizationUserIdentifier.objects.create(organization=self.org,user=self.member,identifier_type='student_id',identifier_value='STU-001',is_primary=True)
        AttendanceRecord.objects.create(
            organization=self.org,unit=self.unit,audience=self.audience,session=session,user=self.member,
            recorded_at_server=timezone.now(),status='LATE',original_status='LATE',
            correction_reason='Manual review required',
        )

        overview=self.client.get('/api/v1/sessions/overview/')
        self.assertEqual(overview.status_code,200,overview.data)
        self.assertEqual(overview.data['data']['total_sessions'],1)
        self.assertEqual(overview.data['data']['flagged_attendance_records'],1)
        self.assertEqual(overview.data['data']['average_attendance_rate'],50.0)
        self.assertEqual(overview.data['data']['validation_mode'],'Strict')

        summary=self.client.get(f'/api/v1/sessions/{session.pk}/attendance/summary/')
        self.assertEqual(summary.status_code,200,summary.data)
        self.assertEqual(summary.data['data']['eligible_count'],2)
        self.assertEqual(summary.data['data']['checked_in_count'],1)
        self.assertEqual(summary.data['data']['flagged_count'],1)

        roster=self.client.get(f'/api/v1/sessions/{session.pk}/attendance/?page_size=1')
        self.assertEqual(roster.status_code,200,roster.data)
        self.assertEqual(roster.data['data']['count'],2)
        self.assertEqual(roster.data['data']['eligible_count'],2)
        self.assertEqual(roster.data['data']['page_size'],1)
        full_roster=self.client.get(f'/api/v1/sessions/{session.pk}/attendance/?page_size=10')
        rows=full_roster.data['data']['results']
        self.assertEqual({row['status'] for row in rows},{'Flagged','Absent'})
        self.assertEqual(next(row for row in rows if row['status']=='Flagged')['member_id'],'STU-001')

        export=self.client.get(f'/api/v1/sessions/{session.pk}/attendance/export/')
        self.assertEqual(export.status_code,200)
        self.assertIn('text/csv',export['Content-Type'])
        csv_rows=list(csv.DictReader(StringIO(export.content.decode('utf-8'))))
        self.assertEqual(len(csv_rows),2)
        self.assertEqual({row['status'] for row in csv_rows},{'Flagged','Absent'})

    def test_sessions_and_overview_do_not_leak_other_tenant_data(self):
        own=self.make_session(name='Own tenant session')
        other=Organizations.objects.create(name='Other Tenant',slug='other-session-tenant',subdomain='other-session-tenant',official_email='owner@other.test',status='active')
        other_unit=Unit.objects.create(organization=other,name='Other Unit',status='active')
        other_audience=OrganizationAudience.objects.create(organization=other,unit=other_unit,name='Other Audience',audience_type='team')
        foreign=self.make_session(organization=other,unit=other_unit,audience=other_audience,name='Foreign session')

        listing=self.client.get('/api/v1/sessions/')
        self.assertEqual(listing.status_code,200,listing.data)
        listed_ids={row['id'] for row in listing.data['data']['results']}
        self.assertIn(str(own.pk),listed_ids)
        self.assertNotIn(str(foreign.pk),listed_ids)
        self.assertEqual(listing.data['data']['count'],1)
        self.assertEqual(self.client.get(f'/api/v1/sessions/{foreign.pk}/attendance/').status_code,404)
        overview=self.client.get('/api/v1/sessions/overview/')
        self.assertEqual(overview.data['data']['total_sessions'],1)

    def test_audience_admin_is_limited_to_assigned_audience(self):
        self.make_session(name='Assigned audience session')
        other_audience=OrganizationAudience.objects.create(organization=self.org,unit=self.unit,name='Other Audience',audience_type='team')
        self.make_session(audience=other_audience,name='Unassigned audience session')

        listing=self.client.get('/api/v1/sessions/')
        self.assertEqual(listing.status_code,200,listing.data)
        self.assertEqual(listing.data['data']['count'],1)
        overview=self.client.get('/api/v1/sessions/overview/')
        self.assertEqual(overview.data['data']['total_sessions'],1)
        self.assertEqual(listing.data['data']['results'][0]['audience']['name'],'Audience')

    def test_super_admin_can_see_all_sessions_in_own_organization_scope(self):
        self.make_session(name='Current unit session')
        other_unit=Unit.objects.create(organization=self.org,name='Other Unit',status='active')
        other_audience=OrganizationAudience.objects.create(organization=self.org,unit=other_unit,name='Other Unit Audience',audience_type='team')
        self.make_session(unit=other_unit,audience=other_audience,name='Other unit session')
        super_admin=Users.objects.create_user(email='super@tenant.test',username='screen-super-admin',password='pass')
        OrganizationUsers.objects.create(organization=self.org,user=super_admin,membership_type='admin',membership_status='active',access_status='active')
        role=OrganizationRole.objects.create(organization=self.org,name='Super Admin')
        OrganizationUserRole.objects.create(organization=self.org,user=super_admin,role=role)
        self.client.force_authenticate(super_admin)

        listing=self.client.get('/api/v1/sessions/')
        self.assertEqual(listing.status_code,200,listing.data)
        self.assertEqual(listing.data['data']['count'],2)
        overview=self.client.get('/api/v1/sessions/overview/')
        self.assertEqual(overview.data['data']['total_sessions'],2)

    def test_unit_admin_is_limited_to_assigned_unit(self):
        unit_admin=Users.objects.create_user(email='unit@tenant.test',username='screen-unit-admin',password='pass')
        OrganizationUsers.objects.create(organization=self.org,user=unit_admin,membership_type='admin',membership_status='active',access_status='active')
        role=OrganizationRole.objects.create(organization=self.org,name='Unit Admin')
        OrganizationUserRole.objects.create(organization=self.org,user=unit_admin,role=role,unit=self.unit)
        self.make_session(name='Assigned unit session')
        other_unit=Unit.objects.create(organization=self.org,name='Other Unit',status='active')
        other_audience=OrganizationAudience.objects.create(organization=self.org,unit=other_unit,name='Other Unit Audience',audience_type='team')
        self.make_session(unit=other_unit,audience=other_audience,name='Unassigned unit session')
        self.client.force_authenticate(unit_admin)

        listing=self.client.get('/api/v1/sessions/')
        self.assertEqual(listing.status_code,200,listing.data)
        self.assertEqual(listing.data['data']['count'],1)
        self.assertEqual(listing.data['data']['results'][0]['unit']['name'],'Unit')

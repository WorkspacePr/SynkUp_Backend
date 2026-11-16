from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (AttendanceRecord, AttendanceSession, AudienceMember, OrganizationAudience,
    OrganizationModules, OrganizationRole, OrganizationSubscription, OrganizationUserRole, OrganizationUsers, Organizations, Plan, Modules, Unit, Users)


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

    def test_assigned_audience_admin_can_create_start_and_get_signed_qr(self):
        created=self.create_session(); response=self.client.post(f"/api/v1/sessions/{created['id']}/start/",{'version':created['version']},format='json'); self.assertEqual(response.status_code,200,response.data); self.assertEqual(response.data['data']['status'],'LIVE'); self.assertEqual(response.data['data']['qr']['token'].count('.'),2)

    def test_unit_admin_cannot_create(self):
        unit_admin=Users.objects.create_user(email='unit@tenant.test',username='unit-admin',password='pass'); OrganizationUsers.objects.create(organization=self.org,user=unit_admin,membership_type='admin',membership_status='active',access_status='active'); role=OrganizationRole.objects.create(organization=self.org,name='Unit Admin'); OrganizationUserRole.objects.create(organization=self.org,user=unit_admin,role=role,unit=self.unit); self.client.force_authenticate(unit_admin)
        response=self.client.post('/api/v1/sessions/',self.payload(),format='json'); self.assertEqual(response.status_code,403)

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

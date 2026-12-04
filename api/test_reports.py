import tempfile
import io
from unittest.mock import patch
from datetime import timedelta
from urllib.parse import urlparse

from django.core.files.base import ContentFile
from django.test import override_settings
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from api.models import (OrganizationAudience, OrganizationRole, OrganizationUserRole,
                        OrganizationUsers, OrganizationSubscription, Plan, Organizations, ReportGenerationJob, Reports,
                        Unit, Users)
from api.services.report_service import generate_report
from api.services.report_storage import get_report_storage


class TenantReportApiTests(APITestCase):
    def setUp(self):
        self.org = Organizations.objects.create(name='Reports A', slug='reports-a', subdomain='reports-a', official_email='a@example.com', organization_type='Business', status='active')
        self.other_org = Organizations.objects.create(name='Reports B', slug='reports-b', subdomain='reports-b', official_email='b@example.com', organization_type='Business', status='active')
        plan = Plan.objects.create(plan="reports-test", amount_monthly=1, amount_yearly=10, is_active=True)
        OrganizationSubscription.objects.create(organization=self.org, plan=plan, status="active")
        self.unit = Unit.objects.create(organization=self.org, name='Unit A')
        self.audience = OrganizationAudience.objects.create(organization=self.org, unit=self.unit, name='Audience A', audience_type='team')
        self.super_role = OrganizationRole.objects.create(organization=self.org, name='Super Admin', permissions={})
        self.unit_role = OrganizationRole.objects.create(organization=self.org, name='Unit Admin', permissions={})
        self.audience_role = OrganizationRole.objects.create(organization=self.org, name='Audience Admin', permissions={})
        self.super = self._user('super', self.super_role)
        self.unit_admin = self._user('unit', self.unit_role, unit=self.unit)
        self.audience_admin = self._user('audience', self.audience_role, audience=self.audience)
        self.other = Users.objects.create_user(email='other@example.com', password='Pass12345!', username='other')
        OrganizationUsers.objects.create(organization=self.other_org, user=self.other, membership_status='active', access_status='active')

    def _user(self, name, role, unit=None, audience=None):
        user = Users.objects.create_user(email=f'{name}@example.com', password='Pass12345!', username=name)
        OrganizationUsers.objects.create(organization=self.org, user=user, unit=unit, membership_status='active', access_status='active')
        OrganizationUserRole.objects.create(organization=self.org, user=user, role=role, unit=unit, audience=audience)
        return user

    def _report(self, user=None, status='generating', **kwargs):
        report_id = (Reports.objects.order_by('-report_id').values_list('report_id', flat=True).first() or 0) + 1
        return Reports.objects.create(report_id=report_id, organization=self.org, generated_by=user or self.super, report_type='attendance_summary', name='Attendance', scope=kwargs.pop('scope', 'organization'), status=status, filters={'start_date': '2026-08-01', 'end_date': '2026-08-02'}, **kwargs)

    def _authenticate(self, user, organization=None):
        token = AccessToken.for_user(user)
        token['current_organization_id'] = (organization or self.org).organization_id
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_tenant_isolation_and_owner_history(self):
        owned = self._report(user=self.super, scope="unit", unit=self.unit)
        self._report(user=self.unit_admin)
        self._report(user=self.super)
        self._authenticate(self.unit_admin)
        response = self.client.get('/api/reports/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['report_id'] for item in response.data['results']], [owned.report_id])
        self._authenticate(self.other, self.other_org)
        self.assertEqual(self.client.get(f'/api/reports/{owned.report_id}/').status_code, 403)

    def test_scope_and_date_validation(self):
        self._authenticate(self.super)
        self.assertEqual(self.client.post('/api/reports/', {'report_type':'attendance_summary','scope':'organization','unit_id':self.unit.unit_id}, format='json').status_code, 400)
        self.assertEqual(self.client.post('/api/reports/', {'report_type':'attendance_summary','scope':'unit'}, format='json').status_code, 400)
        self.assertEqual(self.client.post('/api/reports/', {'report_type':'attendance_summary','scope':'organization','start_date':'2026-08-02','end_date':'2026-08-01'}, format='json').status_code, 400)
        response = self.client.post('/api/reports/', {'report_type':'attendance_summary','scope':'unit','unit_id':self.unit.unit_id}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['filters']['start_date'], (timezone.localdate() - timedelta(days=30)).isoformat())

    def test_role_scoped_creation_and_audience_selector(self):
        self._authenticate(self.unit_admin)
        self.assertEqual(self.client.post('/api/reports/', {'report_type':'attendance_summary','scope':'organization'}, format='json').status_code, 403)
        self.assertEqual(self.client.post('/api/reports/', {'report_type':'attendance_summary','scope':'unit','unit_id':self.unit.unit_id}, format='json').status_code, 201)
        self._authenticate(self.audience_admin)
        self.assertEqual(self.client.post('/api/reports/', {'report_type':'audience_report','scope':'audience','audience_id':self.audience.audience_id}, format='json').status_code, 201)
        response = self.client.get('/api/reports/audiences/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'][0]['audience_id'], self.audience.audience_id)

    def test_regeneration_and_download_expiry(self):
        report = self._report(user=self.unit_admin, status='failed', scope='unit', unit=self.unit)
        ReportGenerationJob.objects.create(report=report, status='failed')
        self._authenticate(self.unit_admin)
        response = self.client.post(f'/api/reports/{report.report_id}/regenerate/')
        self.assertEqual(response.status_code, 200); self.assertEqual(response.data['status'], 'generating')
        self.assertEqual(self.client.post(f'/api/reports/{report.report_id}/regenerate/').status_code, 400)
        report.status = 'expired'; report.save(update_fields=['status'])
        self.assertEqual(self.client.get(f'/api/reports/{report.report_id}/download/').status_code, 410)

    def test_worker_ready_and_safe_download(self):
        with tempfile.TemporaryDirectory(dir='.') as root, override_settings(REPORT_STORAGE_ROOT=root):
            report = self._report(status='generating'); ReportGenerationJob.objects.create(report=report)
            self.assertTrue(generate_report(report.report_id)); report.refresh_from_db()
            self.assertEqual(report.status, 'ready'); self.assertNotIn(root, report.file_key)
            self._authenticate(self.super)
            detail = self.client.get(f'/api/reports/{report.report_id}/')
            self.assertTrue(detail.data['download_eligible'])
            path = urlparse(detail.data['download_url']).path + '?' + urlparse(detail.data['download_url']).query
            download = self.client.get(path)
            self.assertEqual(download.status_code, 200)
            download.close()

    def test_worker_watch_processes_queued_report_then_stops_cleanly(self):
        with tempfile.TemporaryDirectory(dir='.') as root, override_settings(REPORT_STORAGE_ROOT=root):
            report = self._report()
            ReportGenerationJob.objects.create(report=report)
            output = io.StringIO()
            with patch('api.management.commands.generate_reports.close_old_connections'), patch(
                'api.management.commands.generate_reports.time.sleep', side_effect=KeyboardInterrupt,
            ):
                call_command('generate_reports', watch=True, interval=1, stdout=output)
            report.refresh_from_db()
            self.assertEqual(report.status, 'ready')
            self.assertTrue(get_report_storage().exists(report.file_key))
            self.assertIn('1 ready', output.getvalue())
            self.assertIn('Report worker stopped', output.getvalue())

    def test_worker_claim_has_no_nullable_joins_and_does_not_reprocess(self):
        with tempfile.TemporaryDirectory(dir='.') as root, override_settings(REPORT_STORAGE_ROOT=root):
            report = self._report()
            job = ReportGenerationJob.objects.create(report=report)
            with CaptureQueriesContext(connection) as queries:
                self.assertTrue(generate_report(report.pk))
            claim_queries = [q['sql'] for q in queries if q['sql'].lstrip().upper().startswith('SELECT')
                             and ReportGenerationJob._meta.db_table in q['sql']]
            self.assertTrue(claim_queries)
            self.assertNotIn(' JOIN ', claim_queries[0].upper())
            self.assertFalse(generate_report(report.pk))
            job.refresh_from_db()
            self.assertEqual(job.status, 'completed')
            self.assertEqual(job.attempts, 1)

    def test_one_shot_worker_drains_multiple_batches(self):
        with tempfile.TemporaryDirectory(dir='.') as root, override_settings(REPORT_STORAGE_ROOT=root):
            reports = [self._report(), self._report()]
            for report in reports:
                ReportGenerationJob.objects.create(report=report)
            with patch('api.management.commands.generate_reports.close_old_connections'):
                call_command('generate_reports', batch_size=1, stdout=io.StringIO())
            self.assertEqual(Reports.objects.filter(status='ready').count(), 2)

    def test_attendance_export_counts_uppercase_and_corrected_outcomes(self):
        from api.models import AttendanceRecord, AttendanceSession
        from api.services.report_service import _rows
        session = AttendanceSession.objects.create(
            organization=self.org, unit=self.unit, audience=self.audience, created_by=self.super,
            name='Report attendance', scheduled_start_at=timezone.now(),
            scheduled_end_at=timezone.now() + timedelta(hours=1),
        )
        for user, outcome, correction in ((self.super, 'PRESENT', None), (self.unit_admin, 'LATE', 'ABSENT'), (self.audience_admin, 'ABSENT', 'LATE')):
            AttendanceRecord.objects.create(
                organization=self.org, unit=self.unit, audience=self.audience, session=session,
                user=user, status=outcome, original_status=outcome, corrected_status=correction,
            )
        report = self._report()
        report.filters = {}
        self.assertEqual(list(_rows(report))[1], [1, 3, 2, '66.67%'])

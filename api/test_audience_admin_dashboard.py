from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    AttendanceRecord, AttendanceSession, AudienceMember, OrganizationAudience,
    OrganizationRole, OrganizationUserRole, OrganizationUsers, TenantAuditLog,
)
from api.test_unit_admin_dashboard import UnitAdminDashboardAPITests as Fixtures
from api.docs.audience_admin_dashboard_docs import AudienceAdminDashboardEnvelopeSerializer


class AudienceAdminDashboardAPITests(APITestCase):
    url = "/api/v1/dashboard/audience-admin/"
    _user = Fixtures._user
    _session = Fixtures._session
    _record = Fixtures._record

    def setUp(self):
        Fixtures.setUp(self)
        OrganizationUserRole.objects.filter(user=self.admin).delete()
        self.role = OrganizationRole.objects.create(
            organization=self.organization, name="Audience Admin",
        )
        self.assign(self.audience_one)
        AudienceMember.objects.filter(audience=self.audience_one).update(joined_at=timezone.now() - timedelta(days=90))
        self.sibling = OrganizationAudience.objects.create(
            organization=self.organization, unit=self.unit_one,
            name="Unassigned sibling", audience_type="team",
        )

    def assign(self, audience):
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.admin,
            role=self.role, audience=audience, unit=audience.unit,
        )

    def test_all_sections_exclude_unassigned_audiences_in_same_unit(self):
        own = self._session(self.audience_one, AttendanceSession.COMPLETED, days=-1)
        record = self._record(own, self.member_one, AttendanceRecord.ABSENT)
        record.corrected_status = AttendanceRecord.LATE
        record.save()
        self._session(self.sibling, AttendanceSession.COMPLETED, days=-1)
        self._session(self.sibling, AttendanceSession.LIVE, hours=-2)
        AudienceMember.objects.create(audience=self.sibling, user=self.member_two)
        for audience in (self.audience_one, self.sibling, None):
            TenantAuditLog.objects.create(
                organization=self.organization, actor_user=self.admin,
                actor_role="Audience Admin", action="Dashboard event",
                action_category="session_completed", target_entity_type="audience",
                target_entity_id=str(audience.pk) if audience else "unit",
                target_display="Event", unit=self.unit_one, audience=audience, result="success",
            )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        data = response.data["data"]
        self.assertEqual(data["summary"]["total_audiences"], 1)
        self.assertEqual(data["summary"]["total_members"], 2)
        self.assertEqual(data["attendance"]["late"], 1)
        self.assertEqual(data["attendance"]["rate"], 50.0)
        self.assertEqual(data["summary"]["completed_sessions"], 1)
        self.assertEqual(len(data["attendance_trend"]), 7)
        self.assertEqual({s["audience_id"] for s in data["session_activity"]["recent_sessions"]}, {self.audience_one.pk})
        self.assertTrue(all(a["audience_id"] == self.audience_one.pk for a in data["attention_required"]))
        self.assertEqual([a["audience_id"] for a in data["recent_activity"]], [self.audience_one.pk])
        sibling_live = AttendanceSession.objects.get(audience=self.sibling, status=AttendanceSession.LIVE)
        self.assertIsNone(sibling_live.actual_ended_at)
        contract = AudienceAdminDashboardEnvelopeSerializer(data=response.data)
        self.assertTrue(contract.is_valid(), contract.errors)

    def test_multiple_assignments_aggregate_and_selection_preserves_options(self):
        self.assign(self.audience_two)
        AudienceMember.objects.create(audience=self.audience_two, user=self.member_one)
        self._session(self.audience_two, AttendanceSession.SCHEDULED, hours=2)
        data = self.client.get(self.url).data["data"]
        self.assertTrue(data["scope"]["is_aggregate"])
        self.assertEqual(data["summary"]["total_audiences"], 2)
        self.assertEqual(data["summary"]["total_members"], 2)
        data = self.client.get(self.url, {"audience_id": self.audience_one.pk}).data["data"]
        self.assertEqual(data["scope"]["audience_id"], self.audience_one.pk)
        self.assertEqual(len(data["scope"]["accessible_audiences"]), 2)
        self.assertEqual(data["summary"]["upcoming_sessions"], 0)

    def test_invalid_unassigned_foreign_and_unknown_selection(self):
        for value in ("", "bad", "0", "-1", "1.5", "9999999999999999999999999999999"):
            self.assertEqual(self.client.get(self.url, {"audience_id": value}).status_code, 400)
        self.assertEqual(self.client.get(self.url, {"audience_id": self.sibling.pk}).status_code, 403)
        foreign = OrganizationAudience.objects.create(
            organization=self.other_organization, unit=self.foreign_unit,
            name="Foreign audience", audience_type="team",
        )
        for value in (foreign.pk, 999999):
            self.assertEqual(self.client.get(self.url, {"audience_id": value}).status_code, 404)

    def test_empty_scope_and_archived_assignment(self):
        self.audience_one.is_archived = True
        self.audience_one.save()
        data = self.client.get(self.url).data["data"]
        self.assertEqual(data["scope"]["accessible_audiences"], [])
        self.assertEqual(data["summary"]["total_members"], 0)
        self.assertEqual(data["session_activity"]["recent_sessions"], [])
        self.assertEqual(data["attendance"]["rate"], 0)
        self.assertEqual(data["recent_activity"], [])

    def test_member_and_inactive_membership_denied(self):
        self.client.force_authenticate(self.member_one)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_authenticate(self.admin)
        OrganizationUsers.objects.filter(user=self.admin).update(is_active=False)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_unit_and_super_admin_scope(self):
        OrganizationUserRole.objects.filter(user=self.admin).delete()
        assignment = OrganizationUserRole.objects.create(
            organization=self.organization, user=self.admin,
            role=self.unit_admin_role, unit=self.unit_one,
        )
        data = self.client.get(self.url).data["data"]
        self.assertEqual({a["id"] for a in data["scope"]["accessible_audiences"]}, {self.audience_one.pk, self.sibling.pk})
        assignment.role = self.super_admin_role
        assignment.unit = None
        assignment.save()
        data = self.client.get(self.url).data["data"]
        self.assertEqual(data["summary"]["total_audiences"], 3)

    def test_unauthenticated(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_role_with_no_assignments_returns_zero_counts_and_empty_arrays(self):
        OrganizationUserRole.objects.filter(user=self.admin).delete()
        OrganizationUserRole.objects.create(organization=self.organization, user=self.admin, role=self.role)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        data = response.data['data']
        self.assertEqual(data['summary']['total_members'], 0)
        self.assertEqual(data['summary']['attention_required_count'], 0)
        for name in ('attendance_trend', 'recent_activity', 'attention_required'):
            self.assertEqual(data[name], [])
        for name in ('active_sessions', 'today_sessions', 'recent_sessions'):
            self.assertEqual(data['session_activity'][name], [])

    def test_real_live_sessions_today_and_ready_to_start_are_distinct(self):
        now = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
        with patch('django.utils.timezone.now', return_value=now):
            live = self._session(self.audience_one, AttendanceSession.LIVE)
            ready = self._session(self.audience_one, AttendanceSession.SCHEDULED)
            future = self._session(self.audience_one, AttendanceSession.SCHEDULED, hours=2)
            elapsed = self._session(self.audience_one, AttendanceSession.LIVE, hours=-2)
            self._session(self.sibling, AttendanceSession.LIVE)
            data = self.client.get(self.url).data['data']
        activity = data['session_activity']
        self.assertEqual(activity['active'], 1)
        self.assertEqual(activity['upcoming'], 1)
        self.assertEqual([s['id'] for s in activity['active_sessions']], [str(live.pk)])
        cards = {s['id']: s for s in activity['today_sessions']}
        self.assertEqual(set(cards), {str(s.pk) for s in (live, ready, future, elapsed)})
        self.assertEqual(cards[str(ready.pk)]['status'], 'SCHEDULED')
        self.assertEqual(cards[str(ready.pk)]['display_status'], 'ready_to_start')
        self.assertEqual(cards[str(elapsed.pk)]['status'], 'COMPLETED')

    def test_outcomes_survive_roster_changes_and_admin_role_does_not_count(self):
        current = self._session(self.audience_one, AttendanceSession.COMPLETED, days=-1)
        self._record(current, self.member_one, AttendanceRecord.PRESENT)
        first = self.client.get(self.url).data['data']
        self.assertEqual(first['attendance']['total_expected'], 2)
        self.assertEqual(first['attendance']['absent'], 1)
        self.assertEqual(first['attendance']['rate'], 50)
        self.assertFalse(AttendanceRecord.objects.filter(session=current, user=self.admin).exists())
        AudienceMember.objects.filter(user=self.member_two).update(is_active=False)
        AudienceMember.objects.create(audience=self.audience_one, user=self.admin)
        second = self.client.get(self.url).data['data']
        self.assertEqual(second['attendance'], first['attendance'])
        self.assertEqual(second['summary']['total_members'], 2)

    def test_inactive_members_and_post_start_joins_do_not_gain_absence(self):
        OrganizationUsers.objects.filter(user=self.member_two).update(access_status='suspended')
        AudienceMember.objects.create(audience=self.audience_one, user=self.admin)
        ended = self._session(self.audience_one, AttendanceSession.COMPLETED, days=-1)
        data = self.client.get(self.url).data['data']
        self.assertEqual(data['attendance']['total_expected'], 1)
        self.assertEqual(data['attendance']['absent'], 1)
        self.assertFalse(AttendanceRecord.objects.filter(session=ended, user=self.admin).exists())
        self.assertFalse(AttendanceRecord.objects.filter(session=ended, user=self.member_two).exists())

    @override_settings(TIME_ZONE='Africa/Lagos')
    def test_period_boundaries_comparison_trend_and_early_end(self):
        now = datetime(2026, 12, 3, 11, tzinfo=dt_timezone.utc)
        with patch('django.utils.timezone.now', return_value=now):
            # Local current period starts November 4, 00:00 = November 3, 23:00 UTC.
            boundary = datetime(2026, 11, 3, 23, tzinfo=dt_timezone.utc)
            previous = self._session(self.audience_one, AttendanceSession.COMPLETED, days=-35)
            current = self._session(self.audience_one, AttendanceSession.COMPLETED, days=-1)
            self._record(previous, self.member_one, AttendanceRecord.PRESENT)
            self._record(current, self.member_one, AttendanceRecord.PRESENT)
            self._record(current, self.member_two, AttendanceRecord.LATE)
            # An early completion belongs to its actual end day, not the planned end.
            AttendanceSession.objects.filter(pk=current.pk).update(actual_ended_at=boundary, scheduled_end_at=now + timedelta(days=1))
            data = self.client.get(self.url).data['data']
        self.assertEqual(data['timezone'], 'Africa/Lagos')
        self.assertEqual(data['reporting_period']['current_start'], '2026-11-04')
        self.assertEqual(data['attendance']['comparison'], {'previous_rate': 50.0, 'change': 50.0, 'direction': 'up'})
        self.assertEqual(data['attendance']['rate'], 100)
        self.assertEqual(sum(b['present'] for b in data['attendance_trend']), 0)
        self.assertEqual([b['period'] for b in data['attendance_trend']], ['2026-11-27', '2026-11-28', '2026-11-29', '2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03'])

    def test_attention_count_is_not_truncated_and_selection_limits_every_list(self):
        for index in range(12):
            self._session(self.audience_one, AttendanceSession.COMPLETED, days=-1, name=f'Low {index}')
        self.assign(self.audience_two)
        self._session(self.audience_two, AttendanceSession.LIVE)
        data = self.client.get(self.url, {'audience_id': self.audience_one.pk,
            'unit_id': self.unit_two.pk, 'organization_id': self.other_organization.pk,
            'user_id': self.member_one.pk, 'membership_id': 99999}).data['data']
        self.assertEqual(data['scope']['audience_id'], self.audience_one.pk)
        self.assertEqual(data['scope']['tenant_id'], self.organization.pk)
        self.assertEqual(data['summary']['attention_required_count'], 12)
        self.assertEqual(len(data['attention_required']), 10)
        self.assertEqual(data['session_activity']['active_sessions'], [])
        for row in data['attention_required'] + data['session_activity']['recent_sessions'] + data['session_activity']['today_sessions']:
            self.assertEqual(row['audience_id'], self.audience_one.pk)

    def test_openapi_examples_match_success_serializer(self):
        from api.docs.audience_admin_dashboard_docs import _example
        for ids, members in (([12], 2), ([12, 13], 2), ([12], 0), ([], 0)):
            serializer = AudienceAdminDashboardEnvelopeSerializer(data=_example(ids, members=members))
            self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_bearer_jwt_uses_signed_tenant_context_and_ignores_authority_parameters(self):
        from api.services.auth_service import build_tenant_token_pair
        membership = OrganizationUsers.objects.get(user=self.admin, organization=self.organization)
        token = build_tenant_token_pair(self.admin, self.organization, membership)['access']
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + token)
        response = self.client.get(self.url, {'organization_id': self.other_organization.pk, 'unit_id': self.foreign_unit.pk})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['data']['scope']['tenant_id'], self.organization.pk)
        self.assertEqual(response.data['data']['scope']['audience_id'], self.audience_one.pk)

    def test_foreign_sessions_members_and_activity_are_not_aggregated(self):
        foreign = OrganizationAudience.objects.create(
            organization=self.other_organization, unit=self.foreign_unit,
            name='Secret audience', audience_type='team',
        )
        AudienceMember.objects.create(audience=foreign, user=self.member_one)
        start = timezone.now() - timedelta(minutes=5)
        AttendanceSession.objects.create(
            organization=self.other_organization, unit=self.foreign_unit, audience=foreign,
            created_by=self.admin, name='Secret session', scheduled_start_at=start,
            scheduled_end_at=start + timedelta(hours=1), status=AttendanceSession.LIVE,
        )
        TenantAuditLog.objects.create(
            organization=self.other_organization, actor_user=self.admin, actor_role='Audience Admin',
            action='Secret event', action_category='session', target_entity_type='audience',
            target_entity_id=str(foreign.pk), target_display='Secret',
            unit=self.foreign_unit, audience=foreign, result='success',
        )
        response = self.client.get(self.url)
        data = response.data['data']
        self.assertEqual(data['summary']['total_members'], 2)
        self.assertEqual(data['summary']['active_sessions'], 0)
        self.assertEqual(data['recent_activity'], [])
        self.assertNotIn('Secret', str(data))

from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from api.models import (
    AttendanceRecord,
    AttendanceSession,
    AudienceMember,
    OrganizationAudience,
    OrganizationRole,
    OrganizationUserRole,
    OrganizationUsers,
    Organizations,
    TenantAuditLog,
    Unit,
    Users,
)
from api.services.unit_admin_dashboard_service import build_unit_admin_dashboard


class UnitAdminDashboardAPITests(APITestCase):
    url = "/api/v1/dashboard/unit-admin/"

    def setUp(self):
        self.organization = Organizations.objects.create(
            name="Unit Dashboard Tenant",
            slug="unit-dashboard-tenant",
            subdomain="unit-dashboard-tenant",
            status="active",
        )
        self.other_organization = Organizations.objects.create(
            name="Other Dashboard Tenant",
            slug="other-dashboard-tenant",
            subdomain="other-dashboard-tenant",
            status="active",
        )
        self.unit_one = Unit.objects.create(organization=self.organization, name="Alpha")
        self.unit_two = Unit.objects.create(organization=self.organization, name="Beta")
        self.unassigned_unit = Unit.objects.create(organization=self.organization, name="Gamma")
        self.foreign_unit = Unit.objects.create(organization=self.other_organization, name="Foreign")
        self.audience_one = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit_one,
            name="Alpha Audience",
            audience_type="team",
            expected_member_count=2,
        )
        self.audience_two = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit_two,
            name="Beta Audience",
            audience_type="class",
            expected_member_count=2,
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization, name="Unit Admin"
        )
        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization, name="Super Admin"
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization, name="Member"
        )
        self.admin = self._user("unit-admin@test.local")
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.admin,
            role=self.unit_admin_role,
            unit=self.unit_one,
        )
        self.creator = self.admin
        self.member_one = self._user("member-one@test.local", role=self.member_role)
        self.member_two = self._user("member-two@test.local", role=self.member_role)
        AudienceMember.objects.create(audience=self.audience_one, user=self.member_one)
        AudienceMember.objects.create(audience=self.audience_one, user=self.member_two)
        self.client.force_authenticate(self.admin)

    def _user(self, email, role=None):
        user = Users.objects.create_user(email=email, username=email, password="pass")
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=user,
            membership_type="admin" if role is None else "member",
            membership_status="active",
            access_status="active",
        )
        if role:
            OrganizationUserRole.objects.create(
                organization=self.organization, user=user, role=role
            )
        return user

    def _session(self, audience, session_status, *, days=0, hours=0, name=None):
        start = timezone.now().replace(microsecond=0) + timedelta(days=days, hours=hours)
        if session_status in {
            AttendanceSession.COMPLETED,
            AttendanceSession.LOCKED,
            AttendanceSession.ARCHIVED,
            AttendanceSession.CANCELLED,
        } and start > timezone.now():
            start = timezone.now().replace(microsecond=0) - timedelta(hours=2)
        return AttendanceSession.objects.create(
            organization=self.organization,
            unit=audience.unit,
            audience=audience,
            created_by=self.creator,
            name=name or f"{session_status} {audience.name}",
            scheduled_date=start.date(),
            scheduled_start_at=start,
            scheduled_end_at=start + timedelta(hours=1),
            late_allowance_minutes=10,
            eligibility_rule={"type": "audience_members"},
            qr_refresh_interval_seconds=30,
            status=session_status,
        )

    def _record(self, session, user, record_status):
        return AttendanceRecord.objects.create(
            organization=self.organization,
            unit=session.unit,
            audience=session.audience,
            session=session,
            user=user,
            recorded_at_server=timezone.now(),
            status=record_status,
            original_status=record_status,
        )

    def test_unit_admin_loads_assigned_unit_and_empty_unit_is_safe(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data["data"]
        self.assertEqual(data["scope"]["unit_id"], self.unit_one.unit_id)
        self.assertFalse(data["scope"]["is_aggregate"])
        self.assertEqual(data["summary"]["total_audiences"], 1)
        self.assertEqual(data["summary"]["total_members"], 2)
        self.assertEqual(len(data["attendance_trend"]), 7)

        empty_admin = self._user("empty-admin@test.local")
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=empty_admin,
            role=self.unit_admin_role,
            unit=self.unassigned_unit,
        )
        self.client.force_authenticate(empty_admin)
        empty = self.client.get(self.url)
        self.assertEqual(empty.status_code, status.HTTP_200_OK)
        self.assertEqual(empty.data["data"]["summary"]["total_members"], 0)
        self.assertEqual(empty.data["data"]["session_activity"]["recent_sessions"], [])

    def test_multiple_assignments_aggregate_and_filter_every_section(self):
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.admin,
            role=self.unit_admin_role,
            unit=self.unit_two,
        )
        AudienceMember.objects.create(audience=self.audience_two, user=self.member_one)
        second_only = self._user("second-only@test.local", role=self.member_role)
        AudienceMember.objects.create(audience=self.audience_two, user=second_only)
        self._session(self.audience_one, AttendanceSession.COMPLETED, days=-1)
        self._session(self.audience_two, AttendanceSession.COMPLETED, days=-1)

        aggregate = self.client.get(self.url)
        self.assertEqual(aggregate.status_code, status.HTTP_200_OK)
        self.assertTrue(aggregate.data["data"]["scope"]["is_aggregate"])
        self.assertEqual(aggregate.data["data"]["summary"]["total_audiences"], 2)
        self.assertEqual(aggregate.data["data"]["summary"]["total_members"], 3)

        filtered = self.client.get(self.url, {"unit_id": self.unit_two.unit_id})
        self.assertEqual(filtered.status_code, status.HTTP_200_OK)
        filtered_data = filtered.data["data"]
        self.assertEqual(filtered_data["scope"]["unit_id"], self.unit_two.unit_id)
        self.assertEqual(filtered_data["summary"]["total_audiences"], 1)
        self.assertTrue(all(
            item["unit_id"] == self.unit_two.unit_id
            for item in filtered_data["audiences"]["items"]
        ))
        self.assertTrue(all(
            item["unit_id"] == self.unit_two.unit_id
            for item in filtered_data["session_activity"]["recent_sessions"]
        ))

    def test_unassigned_cross_tenant_malformed_and_unauthorized_access(self):
        denied = self.client.get(self.url, {"unit_id": self.unassigned_unit.unit_id})
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        foreign = self.client.get(self.url, {"unit_id": self.foreign_unit.unit_id})
        self.assertEqual(foreign.status_code, status.HTTP_404_NOT_FOUND)
        malformed = self.client.get(self.url, {"unit_id": "not-an-id"})
        self.assertEqual(malformed.status_code, status.HTTP_400_BAD_REQUEST)

        ordinary_user = self._user("ordinary@test.local", role=self.member_role)
        self.client.force_authenticate(ordinary_user)
        unauthorized = self.client.get(self.url)
        self.assertEqual(unauthorized.status_code, status.HTTP_403_FORBIDDEN)

    def test_super_admin_can_select_any_active_tenant_unit(self):
        super_admin = self._user("super@test.local")
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=super_admin,
            role=self.super_admin_role,
        )
        self.client.force_authenticate(super_admin)
        response = self.client.get(self.url, {"unit_id": self.unassigned_unit.unit_id})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["data"]["scope"]["unit_id"], self.unassigned_unit.unit_id)

    def test_recent_activity_formats_custom_user_name_without_get_full_name(self):
        self.admin.first_name = "Jane"
        self.admin.last_name = "Doe"
        self.admin.save(update_fields=["first_name", "last_name"])
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.admin,
            actor_role="Unit Admin",
            action="Completed attendance session",
            action_category="session_completed",
            target_entity_type="attendance_session",
            target_entity_id="00000000-0000-0000-0000-000000000001",
            target_display="Sunday Service",
            unit=self.unit_one,
            audience=self.audience_one,
            result="success",
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        activity = response.data["data"]["recent_activity"]
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity[0]["actor_name"], "Jane Doe")

    def test_attendance_metrics_comparison_and_session_classification(self):
        current = self._session(self.audience_one, AttendanceSession.COMPLETED, days=-1)
        self._record(current, self.member_one, AttendanceRecord.PRESENT)
        self._record(current, self.member_two, AttendanceRecord.LATE)
        previous = self._session(self.audience_one, AttendanceSession.COMPLETED, days=-35)
        self._record(previous, self.member_one, AttendanceRecord.PRESENT)
        cancelled = self._session(self.audience_one, AttendanceSession.CANCELLED, days=-1)
        self._record(cancelled, self.member_one, AttendanceRecord.PRESENT)
        self._session(self.audience_one, AttendanceSession.LIVE, hours=-1)
        self._session(self.audience_one, AttendanceSession.SCHEDULED, hours=2)

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        dashboard = response.data["data"]
        attendance = dashboard["attendance"]
        self.assertEqual(attendance["present"], 1)
        self.assertEqual(attendance["late"], 1)
        self.assertEqual(attendance["total_expected"], 2)
        self.assertEqual(attendance["rate"], 100.0)
        self.assertEqual(attendance["comparison"]["previous_rate"], 50.0)
        self.assertEqual(attendance["comparison"]["change"], 50.0)
        self.assertEqual(dashboard["session_activity"]["active"], 1)
        self.assertEqual(dashboard["session_activity"]["upcoming"], 1)
        self.assertEqual(dashboard["session_activity"]["completed"], 1)
        self.assertEqual(dashboard["session_activity"]["cancelled"], 1)

    def test_limits_ordering_and_query_count(self):
        for index in range(12):
            audience = OrganizationAudience.objects.create(
                organization=self.organization,
                unit=self.unit_one,
                name=f"Audience {index:02d}",
                audience_type="team",
            )
            self._session(
                audience,
                AttendanceSession.COMPLETED,
                days=-(index % 5),
                name=f"Session {index:02d}",
            )

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        dashboard = response.data["data"]
        self.assertLessEqual(len(dashboard["audiences"]["items"]), 10)
        self.assertLessEqual(len(dashboard["session_activity"]["recent_sessions"]), 5)
        self.assertLessEqual(len(dashboard["attention_required"]), 10)
        starts = [row["starts_at"] for row in dashboard["session_activity"]["recent_sessions"]]
        self.assertEqual(starts, sorted(starts, reverse=True))

        with CaptureQueriesContext(connection) as queries:
            build_unit_admin_dashboard(
                organization=self.organization,
                units=[self.unit_one],
                selected_unit=self.unit_one,
            )
        self.assertLessEqual(len(queries), 20)

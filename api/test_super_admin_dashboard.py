from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    AttendanceRecord,
    AttendanceRejectionEvent,
    AttendanceSession,
    AudienceMember,
    Invitations,
    OrganizationAudience,
    OrganizationRole,
    OrganizationSubscription,
    OrganizationUserRole,
    OrganizationUsers,
    Organizations,
    Plan,
    TenantAuditLog,
    Unit,
    Users,
)


class SuperAdminDashboardAPITests(APITestCase):
    def setUp(self):
        self.organization = Organizations.objects.create(
            name="Dashboard Tenant",
            slug="dashboard-tenant",
            subdomain="dashboard-tenant",
            official_email="owner@dashboard.test",
            status="active",
        )
        self.plan = Plan.objects.create(
            plan="dashboard-plan",
            amount_monthly="10.00",
            amount_yearly="100.00",
            is_active=True,
        )
        OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active",
        )
        self.unit = Unit.objects.create(
            organization=self.organization,
            name="Engineering",
            status="active",
        )
        self.audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit,
            name="Backend Team",
            audience_type="team",
        )
        self.admin = Users.objects.create_user(
            email="admin@dashboard.test",
            username="dashboard-admin",
            password="pass",
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.admin,
            membership_type="admin",
            membership_status="active",
            access_status="active",
        )
        self.super_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.admin,
            role=self.super_role,
        )
        self.member = Users.objects.create_user(
            email="member@dashboard.test",
            username="dashboard-member",
            password="pass",
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member,
            membership_type="member",
            membership_status="active",
            access_status="active",
            unit=self.unit,
        )
        AudienceMember.objects.create(audience=self.audience, user=self.member)
        self.client.force_authenticate(self.admin)

    def _session(self, *, unit=None, audience=None, status=AttendanceSession.LIVE, name="Live Session"):
        unit = unit or self.unit
        audience = audience or self.audience
        start = timezone.now().replace(microsecond=0)
        return AttendanceSession.objects.create(
            organization=self.organization,
            unit=unit,
            audience=audience,
            created_by=self.admin,
            name=name,
            scheduled_date=timezone.localdate(),
            scheduled_start_at=start,
            scheduled_end_at=start + timedelta(hours=1),
            late_allowance_minutes=10,
            eligibility_rule={"type": "audience_members"},
            qr_refresh_interval_seconds=30,
            status=status,
        )

    def test_super_admin_receives_tenant_scoped_dashboard_values(self):
        session = self._session()
        AttendanceRecord.objects.create(
            organization=self.organization,
            unit=self.unit,
            audience=self.audience,
            session=session,
            user=self.member,
            recorded_at_server=timezone.now(),
            status=AttendanceRecord.PRESENT,
            original_status=AttendanceRecord.PRESENT,
        )
        AttendanceRejectionEvent.objects.create(
            organization=self.organization,
            session=session,
            user=self.member,
            code="ATTENDANCE_ALREADY_RECORDED",
        )
        Invitations.objects.create(
            organization=self.organization,
            invited_email="accepted@dashboard.test",
            invited_by=self.admin,
            invited_role=self.super_role,
            status=Invitations.STATUS_ACCEPTED,
            accepted_at=timezone.now(),
        )
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.admin,
            actor_role="Super Admin",
            action="Updated dashboard tenant",
            action_category="organization",
            target_entity_type="organization",
            target_entity_id=str(self.organization.pk),
            target_display=self.organization.name,
            result="success",
        )

        response = self.client.get("/api/v1/dashboard/super-admin/")

        self.assertEqual(response.status_code, 200, response.data)
        data = response.data["data"]
        self.assertEqual(data["scope"]["organization_id"], self.organization.pk)
        self.assertEqual(data["summary_metrics"]["subscription"]["plan_name"], "dashboard-plan")
        self.assertEqual(data["summary_metrics"]["invitation_acceptance_rate"]["value"], 100.0)
        self.assertEqual(data["summary_metrics"]["duplicate_attendance_rate"]["numerator"], 1)
        self.assertEqual(data["summary_metrics"]["failed_qr_validation_rate"]["denominator"], 2)
        self.assertFalse(data["summary_metrics"]["attendance_dispute_rate"]["available"])
        self.assertFalse(data["summary_metrics"]["late_sync_rate"]["available"])
        self.assertEqual(data["sessions"][0]["present_count"], 1)
        self.assertEqual(data["sessions"][0]["eligible_count"], 1)
        self.assertEqual(data["attendance_trend"][-1]["attendance_rate"], 100.0)
        self.assertEqual(len(data["recent_activity"]), 1)

    def test_non_super_admin_receives_forbidden(self):
        ordinary = Users.objects.create_user(
            email="ordinary@dashboard.test",
            username="ordinary-dashboard",
            password="pass",
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=ordinary,
            membership_type="member",
            membership_status="active",
            access_status="active",
        )
        self.client.force_authenticate(ordinary)

        response = self.client.get("/api/v1/dashboard/super-admin/")

        self.assertEqual(response.status_code, 403)

    def test_empty_tenant_returns_safe_empty_and_unavailable_values(self):
        response = self.client.get("/api/v1/dashboard/super-admin/")

        self.assertEqual(response.status_code, 200, response.data)
        data = response.data["data"]
        self.assertEqual(data["attention_queue"], [])
        self.assertEqual(data["sessions"], [])
        self.assertEqual(data["recent_activity"], [])
        self.assertEqual(data["summary_metrics"]["invitation_acceptance_rate"]["value"], 0.0)
        self.assertEqual(data["summary_metrics"]["failed_qr_validation_rate"]["value"], 0.0)
        self.assertEqual(len(data["attendance_trend"]), 7)

    def test_unit_scope_applies_to_all_applicable_sections(self):
        first = self._session(name="Engineering Session")
        AttendanceRecord.objects.create(
            organization=self.organization,
            unit=self.unit,
            audience=self.audience,
            session=first,
            user=self.member,
            recorded_at_server=timezone.now(),
            status=AttendanceRecord.PRESENT,
            original_status=AttendanceRecord.PRESENT,
        )
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.admin,
            actor_role="Super Admin",
            action="Engineering action",
            action_category="unit",
            target_entity_type="unit",
            unit=self.unit,
            result="success",
        )

        second_unit = Unit.objects.create(
            organization=self.organization,
            name="Operations",
            status="active",
        )
        second_audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=second_unit,
            name="Operations Team",
            audience_type="team",
        )
        second_member = Users.objects.create_user(
            email="operations@dashboard.test",
            username="operations-member",
            password="pass",
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=second_member,
            membership_type="member",
            membership_status="active",
            access_status="active",
            unit=second_unit,
        )
        AudienceMember.objects.create(audience=second_audience, user=second_member)
        self._session(unit=second_unit, audience=second_audience, name="Operations Session")
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.admin,
            actor_role="Super Admin",
            action="Operations action",
            action_category="unit",
            target_entity_type="unit",
            unit=second_unit,
            result="success",
        )

        response = self.client.get(
            f"/api/v1/dashboard/super-admin/?scope=unit&unit_id={self.unit.pk}"
        )

        self.assertEqual(response.status_code, 200, response.data)
        data = response.data["data"]
        self.assertEqual(data["scope"]["unit_id"], self.unit.pk)
        self.assertEqual([row["unit_id"] for row in data["unit_performance"]], [self.unit.pk])
        self.assertEqual([row["unit_name"] for row in data["sessions"]], ["Engineering"])
        self.assertEqual([row["event"] for row in data["recent_activity"]], ["Engineering action"])
        self.assertEqual(data["attendance_trend"][-1]["eligible_count"], 1)

    def test_foreign_unit_is_rejected_and_foreign_activity_never_leaks(self):
        other = Organizations.objects.create(
            name="Other Tenant",
            slug="other-dashboard-tenant",
            subdomain="other-dashboard-tenant",
            official_email="owner@other-dashboard.test",
            status="active",
        )
        other_unit = Unit.objects.create(organization=other, name="Foreign Unit", status="active")
        TenantAuditLog.objects.create(
            organization=other,
            action="Foreign tenant action",
            action_category="organization",
            target_entity_type="organization",
            result="success",
        )

        invalid = self.client.get(
            f"/api/v1/dashboard/super-admin/?scope=unit&unit_id={other_unit.pk}"
        )
        regular = self.client.get("/api/v1/dashboard/super-admin/")

        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(regular.status_code, 200, regular.data)
        self.assertNotIn(
            "Foreign tenant action",
            [row["event"] for row in regular.data["data"]["recent_activity"]],
        )

from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from api.models import OrganizationRole, OrganizationUserRole, OrganizationUsers, Organizations, Unit, Users


class TenantRbacAcceptanceTests(APITestCase):
    def setUp(self):
        self.org = Organizations.objects.create(name="Tenant A", slug="rbac-a", subdomain="rbac-a", organization_type="Business")
        self.other_org = Organizations.objects.create(name="Tenant B", slug="rbac-b", subdomain="rbac-b", organization_type="Business")
        self.unit = Unit.objects.create(organization=self.org, name="Scoped Unit")
        self.other_unit = Unit.objects.create(organization=self.other_org, name="Foreign Unit")
        self.super_role = OrganizationRole.objects.create(organization=self.org, name="Super Admin")
        self.unit_role = OrganizationRole.objects.create(organization=self.org, name="Unit Admin")
        self.audience_role = OrganizationRole.objects.create(organization=self.org, name="Audience Admin")

    def actor(self, name, role, *, unit=None):
        user = Users.objects.create_user(email=f"{name}@example.com", username=name, password="Pass12345!")
        OrganizationUsers.objects.create(organization=self.org, user=user, unit=unit, membership_status="active", access_status="active")
        OrganizationUserRole.objects.create(organization=self.org, user=user, role=role, unit=unit)
        token = AccessToken.for_user(user)
        token["current_organization_id"] = self.org.organization_id
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return user

    def test_audience_admin_is_denied_units_users_and_subscription(self):
        self.actor("audience-admin", self.audience_role)
        self.assertEqual(self.client.get("/api/units/").status_code, 403)
        self.assertEqual(self.client.get("/api/users/").status_code, 403)
        self.assertEqual(self.client.get("/api/subscription/").status_code, 403)

    def test_unit_admin_is_denied_units_and_subscription(self):
        self.actor("unit-admin", self.unit_role, unit=self.unit)
        self.assertEqual(self.client.get("/api/units/").status_code, 403)
        self.assertEqual(self.client.get("/api/subscription/").status_code, 403)
        self.assertEqual(self.client.get("/api/reports/").status_code, 200)

    def test_super_admin_units_are_tenant_filtered(self):
        self.actor("super-admin", self.super_role)
        response = self.client.get("/api/units/")
        self.assertEqual(response.status_code, 200, response.data)
        serialized = str(response.data)
        self.assertIn("Scoped Unit", serialized)
        self.assertNotIn("Foreign Unit", serialized)

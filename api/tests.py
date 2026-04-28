from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from api.models import (
    Organizations,
    OrganizationSubscription,
    OrganizationUsers,
    Plan,
    Users,
)


TEST_MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class SystemAdminOrganizationFlowTests(APITestCase):
    def setUp(self):
        self.system_admin = Users.objects.create_superuser(
            email="system-admin@example.com",
            password="AdminPass123!",
            username="system.admin"
        )
        self.client.force_authenticate(user=self.system_admin)

        self.plan = Plan.objects.create(
            plan="starter",
            amount_monthly="1000.00",
            amount_yearly="10000.00",
            is_active=True
        )

    def test_system_admin_can_create_organization_with_frontend_payload(self):
        payload = {
            "name": "Acme Academy",
            "official_email": "info@acme.test",
            "organization_type": "School",
            "industry_sector": "Education",
            "city": "Lagos",
            "subdomain": "acme-academy",
            "plan": "starter",
            "first_name": "Ada",
            "last_name": "Okafor",
            "email": "ada@acme.test",
            "password": "ZetaAdmin!482",
            "password_confirm": "ZetaAdmin!482",
        }

        response = self.client.post("/api/system-admin/organizations/", payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(name="Acme Academy")
        admin_user = Users.objects.get(email="ada@acme.test")
        subscription = OrganizationSubscription.objects.get(organization=organization)

        self.assertEqual(organization.official_email, "info@acme.test")
        self.assertEqual(organization.industry_sector, "Education")
        self.assertEqual(organization.country, "Nigeria")
        self.assertEqual(organization.city, "Lagos")
        self.assertTrue(organization.slug)
        self.assertEqual(admin_user.first_name, "Ada")
        self.assertEqual(admin_user.last_name, "Okafor")
        self.assertEqual(subscription.plan, self.plan)
        self.assertTrue(
            OrganizationUsers.objects.filter(
                organization=organization,
                user=admin_user,
                is_active=True
            ).exists()
        )
        self.assertEqual(organization.country, "Nigeria")

    def test_create_organization_requires_personal_information(self):
        payload = {
            "name": "Acme Academy",
            "official_email": "info@acme.test",
            "organization_type": "School",
            "industry_sector": "Education",
            "city": "Lagos",
            "subdomain": "acme-academy",
            "plan": "starter",
            "last_name": "Okafor",
            "email": "ada@acme.test",
            "password": "ZetaAdmin!482",
            "password_confirm": "ZetaAdmin!482",
        }

        response = self.client.post("/api/system-admin/organizations/", payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("first_name", response.data)

    def test_update_organization_requires_personal_information_and_passwords(self):
        organization = Organizations.objects.create(
            name="Acme Academy",
            slug="acme-academy",
            subdomain="acmeacademy",
            official_email="info@acme.test",
            organization_type="School",
            industry_sector="Education",
            country="Nigeria",
            city="Lagos",
            status="active"
        )
        OrganizationSubscription.objects.create(
            organization=organization,
            plan=self.plan,
            status="active"
        )
        primary_admin = Users.objects.create_user(
            email="ada@acme.test",
            password="ZetaAdmin!482",
            username="ada.okafor",
            first_name="Ada",
            last_name="Okafor",
            is_active=True
        )
        OrganizationUsers.objects.create(
            organization=organization,
            user=primary_admin,
            is_active=True
        )

        payload = {
            "name": "Acme Academy",
            "official_email": "info@acme.test",
            "organization_type": "School",
            "industry_sector": "Education",
            "country": "Nigeria",
            "city": "Lagos",
            "subdomain": "acmeacademy",
            "plan": "starter",
        }

        response = self.client.patch(
            f"/api/system-admin/organizations/{organization.organization_id}/",
            payload,
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("first_name", response.data)
        self.assertIn("last_name", response.data)
        self.assertIn("email", response.data)
        self.assertIn("password", response.data)
        self.assertIn("password_confirm", response.data)

    def test_regular_organization_create_requires_personal_information(self):
        payload = {
            "name": "Regular Org",
            "official_email": "info@regular.test",
            "organization_type": "Business",
            "industry_sector": "Technology",
            "city": "Lagos",
            "subdomain": "regular-org",
            "plan": "starter",
        }

        response = self.client.post("/api/organizations/", payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("first_name", response.data)
        self.assertIn("last_name", response.data)
        self.assertIn("email", response.data)
        self.assertIn("password", response.data)
        self.assertIn("password_confirm", response.data)

    def test_regular_organization_update_requires_personal_information(self):
        organization = Organizations.objects.create(
            name="Regular Org",
            slug="regular-org",
            subdomain="regular-org",
            official_email="info@regular.test",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="trial"
        )
        OrganizationSubscription.objects.create(
            organization=organization,
            plan=self.plan,
            status="active"
        )
        primary_admin = Users.objects.create_user(
            email="regular-admin@test.com",
            password="ZetaAdmin!482",
            username="regular.admin",
            first_name="Regular",
            last_name="Admin",
            is_active=True
        )
        OrganizationUsers.objects.create(
            organization=organization,
            user=primary_admin,
            is_active=True
        )
        OrganizationUsers.objects.create(
            organization=organization,
            user=self.system_admin,
            is_active=True
        )

        response = self.client.patch(
            f"/api/organizations/{organization.organization_id}/",
            {
                "name": "Regular Org Updated",
                "official_email": "hello@regular.test",
                "organization_type": "Business",
                "industry_sector": "Technology",
                "country": "Nigeria",
                "city": "Lagos",
                "subdomain": "regular-org",
                "plan": "starter",
            },
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("first_name", response.data)
        self.assertIn("last_name", response.data)
        self.assertIn("email", response.data)
        self.assertIn("password", response.data)
        self.assertIn("password_confirm", response.data)

    def test_system_admin_can_update_organization_and_primary_admin_details(self):
        organization = Organizations.objects.create(
            name="Acme Academy",
            slug="acme-academy",
            subdomain="acmeacademy",
            official_email="info@acme.test",
            organization_type="School",
            industry_sector="Education",
            country="Nigeria",
            city="Lagos",
            status="active"
        )
        subscription = OrganizationSubscription.objects.create(
            organization=organization,
            plan=self.plan,
            status="active"
        )
        primary_admin = Users.objects.create_user(
            email="ada@acme.test",
            password="ZetaAdmin!482",
            username="ada.okafor",
            first_name="Ada",
            last_name="Okafor",
            is_active=True
        )
        OrganizationUsers.objects.create(
            organization=organization,
            user=primary_admin,
            is_active=True
        )

        enterprise_plan = Plan.objects.create(
            plan="enterprise",
            amount_monthly="2500.00",
            amount_yearly="25000.00",
            is_active=True
        )

        payload = {
            "name": "Acme International Academy",
            "official_email": "hello@acme.test",
            "organization_type": "School",
            "industry_sector": "Technology",
            "country": "Nigeria",
            "city": "Accra",
            "subdomain": "acme-global",
            "plan": "enterprise",
            "first_name": "Amara",
            "last_name": "Okafor",
            "email": "amara@acme.test",
            "password": "OmegaAdmin!483",
            "password_confirm": "OmegaAdmin!483",
        }

        response = self.client.put(
            f"/api/system-admin/organizations/{organization.organization_id}/",
            payload,
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        organization.refresh_from_db()
        primary_admin.refresh_from_db()
        subscription.refresh_from_db()

        self.assertEqual(organization.name, "Acme International Academy")
        self.assertEqual(organization.official_email, "hello@acme.test")
        self.assertEqual(organization.industry_sector, "Technology")
        self.assertEqual(organization.country, "Nigeria")
        self.assertEqual(organization.city, "Accra")
        self.assertEqual(organization.subdomain, "acme-global")
        self.assertEqual(primary_admin.first_name, "Amara")
        self.assertEqual(primary_admin.email, "amara@acme.test")
        self.assertEqual(subscription.plan, enterprise_plan)

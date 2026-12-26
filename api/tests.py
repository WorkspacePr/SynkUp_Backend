from decimal import Decimal
import shutil
import tempfile
from base64 import urlsafe_b64encode
from django.contrib.auth.hashers import make_password
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.test import override_settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.cache import cache
from django.db import OperationalError
from django.utils import timezone
from django.utils.encoding import force_bytes
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.test import APITestCase, APIRequestFactory, force_authenticate
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from api.models import (
    ActivityLogs,
    AttendanceSession,
    AudienceMember,
    Billing,
    EmailOTPCodes,
    LoginSessions,
    Modules,
    Organizations,
    OrganizationAudience,
    OrganizationModules,
    OrganizationRole,
    OrganizationOnboarding,
    OrganizationOnboardingStep,
    OrganizationSubscription,
    OrganizationUserIdentifier,
    OrganizationUserRole,
    OrganizationUsers,
    PlatformAuditLog,
    PlatformPermission,
    PlatformRole,
    PlatformRolePermission,
    PlatformUserRole,
    Plan,
    ReferenceCategory,
    ReferenceItem,
    Unit,
    Users,
    Invitations,
    OrganizationRegistrationVerification,
    TenantAuditLog,
)
from api.serializers import (
    OnboardingAudienceSetupSerializer,
    OnboardingUnitSetupSerializer,
    SystemAdminOrganizationUpsertSerializer,
)
from api.services.reference_data_service import seed_default_reference_data
from api.services.auth_service import (
    reset_password as reset_password_service,
    reset_tenant_password,
    request_tenant_password_reset,
    verify_otp_and_login,
)
from api.services.onboarding_service import get_onboarding_status
from api.views.auth_view import (
    login_user,
    verify_login_otp,
    resend_login_otp,
    request_tenant_password_reset_view,
    resend_tenant_password_reset_view,
    request_password_reset,
    reset_tenant_password_view,
    reset_password,
    resend_tenant_login_user_otp,
    tenant_login_user,
    verify_tenant_login_user_otp,
)
from api.views.tenant_discovery_view import TenantDiscoveryView
from api.views.onboarding_registration_view import (
    RegistrationCreateOrganizationView,
    RegistrationVerificationCodeView,
    RegistrationVerificationResendView,
    RegistrationVerificationSendView,
)
from api.views.system_view import SystemHealthViewSet
from api.views.billing_view import BillingViewSet
from api.views.attendance_view import AttendanceSessionViewSet
from api.views.onboarding_view import (
    OrganizationOnboardingAdminInviteDetailView,
    OrganizationOnboardingAdminInviteListCreateView,
    OrganizationOnboardingAdminInviteRoleListView,
    OrganizationOnboardingAdminInviteSkipView,
    OrganizationOnboardingAudienceDetailView,
    OrganizationOnboardingAudienceListCreateView,
    OrganizationOnboardingAudienceMembersImportView,
    OrganizationOnboardingAudienceMembersView,
    OrganizationOnboardingDetailView,
    OrganizationOnboardingCompleteStepView,
    OrganizationOnboardingLaunchChecklistView,
    OrganizationOnboardingLaunchView,
    OrganizationOnboardingProfileView,
    OrganizationOnboardingReviewView,
    OrganizationOnboardingUnitDetailView,
    OrganizationOnboardingUnitListCreateView,
)
from api.views.invitation_view import InvitationViewSet
from api.views.organization_view import OrganizationViewSet
from api.views.report_view import ReportViewSet
from api.views.unit_view import UnitViewSet
from api.views.organization_audience_view import OrganizationAudienceViewSet
from api.services.tenant_context_service import attach_tenant_context


TEST_MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'api.middleware.tenant_middleware.TenantContextMiddleware',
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


class SeedInitialSetupCommandTests(APITestCase):
    def test_seed_initial_setup_creates_expected_records(self):
        from django.core.management import call_command
        from api.models import Modules, OrganizationModules

        call_command("seed_initial_setup")

        organization = Organizations.objects.get(subdomain="syncup-demo")
        subscription = OrganizationSubscription.objects.get(organization=organization)
        enterprise_plan = Plan.objects.get(plan="enterprise")
        free_trial_plan = Plan.objects.get(plan="free_trial")

        self.assertEqual(Modules.objects.count(), 6)
        self.assertEqual(Plan.objects.count(), 4)
        self.assertEqual(free_trial_plan.amount_monthly, Decimal("0.00"))
        self.assertEqual(free_trial_plan.max_units_allowed, 3)
        self.assertEqual(subscription.plan, enterprise_plan)
        self.assertEqual(
            OrganizationModules.objects.filter(organization=organization).count(),
            6
        )
        self.assertEqual(
            OrganizationUsers.objects.filter(organization=organization).count(),
            6
        )
        self.assertTrue(
            OrganizationOnboarding.objects.filter(organization=organization).exists()
        )
        self.assertTrue(
            OrganizationUserRole.objects.filter(
                organization=organization,
                role__name="Super Admin",
            ).exists()
        )
        self.assertTrue(
            PlatformUserRole.objects.filter(
                role__name="System Admin",
            ).count() >= 1
        )

        seeded_user = Users.objects.get(email="brasenekhator@gmail.com")
        self.assertTrue(seeded_user.is_staff)
        self.assertTrue(seeded_user.is_superuser)
        self.assertTrue(seeded_user.check_password("12345678"))

    def test_seed_initial_setup_is_idempotent(self):
        from django.core.management import call_command
        from api.models import Modules

        call_command("seed_initial_setup")
        call_command("seed_initial_setup")

        self.assertEqual(Organizations.objects.filter(subdomain="syncup-demo").count(), 1)
        self.assertEqual(Plan.objects.count(), 4)
        self.assertEqual(
            Plan.objects.filter(plan="free_trial", is_active=True).count(),
            1
        )
        self.assertEqual(Modules.objects.count(), 6)
        self.assertEqual(Users.objects.filter(is_superuser=True, is_staff=True).count(), 6)


@override_settings(
    MIDDLEWARE=TEST_MIDDLEWARE,
    DEBUG=False,
    ALLOW_UNVERIFIED_ORGANIZATION_REGISTRATION=False,
    REGISTRATION_VERIFICATION_CODE_TTL_MINUTES=10,
    REGISTRATION_VERIFICATION_TOKEN_TTL_MINUTES=15,
    REGISTRATION_VERIFICATION_RESEND_SECONDS=60,
)
class OrganizationRegistrationVerificationTests(APITestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.bootstrap_user = Users.objects.create_user(
            email="bootstrap-verification@example.com",
            password="BootstrapPass123!",
            username="bootstrap.verification",
        )
        self.system_admin = Users.objects.create_superuser(
            email="system-admin-registration@example.com",
            password="AdminPass123!",
            username="system.admin.registration",
        )
        self.free_trial_plan, _ = Plan.objects.update_or_create(
            plan="free_trial",
            defaults={
                "amount_monthly": "0.00",
                "amount_yearly": "0.00",
                "max_units_allowed": 3,
                "max_users_allowed": 25,
                "is_active": True,
            },
        )
        self.paid_plan, _ = Plan.objects.update_or_create(
            plan="enterprise",
            defaults={
                "amount_monthly": "5000.00",
                "amount_yearly": "50000.00",
                "is_active": True,
            },
        )
        self.user_mgmt_module = Modules.objects.create(
            module_id=7771,
            module_name="User Management",
            description="User management",
            is_active=True,
        )
        self.free_trial_plan.modules.add(self.user_mgmt_module)
        self.paid_plan.modules.add(self.user_mgmt_module)

    def _send_payload(self, **overrides):
        payload = {
            "email": "admin@example.com",
            "organization_name": "Acme Academy",
            "subdomain": "acme-academy",
        }
        payload.update(overrides)
        return payload

    def _create_payload(self, verification_token=None, **overrides):
        payload = {
            "name": "Acme Academy",
            "official_email": "info@acme.test",
            "organization_type": "School",
            "industry_sector": "Education",
            "city": "Lagos",
            "subdomain": "acme-academy",
            "first_name": "Ada",
            "last_name": "Okafor",
            "email": "admin@example.com",
            "password": "ZetaAdmin!482",
            "password_confirm": "ZetaAdmin!482",
        }
        if verification_token is not None:
            payload["verification_token"] = verification_token
        payload.update(overrides)
        return payload

    def _public_create(self, verification_token=None, **overrides):
        return self.client.post(
            "/api/onboarding/registration/create-organization/",
            self._create_payload(verification_token=verification_token, **overrides),
            format="json",
        )

    def _resend_payload(self, **overrides):
        return self._send_payload(**overrides)

    def _check_subdomain(self, subdomain):
        return self.client.get(
            "/api/onboarding/registration/check-subdomain/",
            {"subdomain": subdomain},
        )

    def test_available_subdomain_returns_available_true(self):
        response = self._check_subdomain("acme")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data,
            {
                "subdomain": "acme",
                "available": True,
                "message": "Subdomain is available.",
                "suggestions": [],
            },
        )

    def test_taken_subdomain_returns_available_false_with_taken_reason(self):
        Organizations.objects.create(
            name="Acme Existing",
            slug="acme-existing",
            subdomain="acme",
            official_email="existing@example.com",
            organization_type="School",
            industry_sector="Education",
            country="Nigeria",
            city="Lagos",
            status="active",
        )

        response = self._check_subdomain("acme")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["subdomain"], "acme")
        self.assertFalse(response.data["available"])
        self.assertEqual(response.data["reason"], "taken")
        self.assertTrue(response.data["suggestions"])

    def test_reserved_subdomain_returns_available_false_with_reserved_reason(self):
        response = self._check_subdomain("admin")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["subdomain"], "admin")
        self.assertFalse(response.data["available"])
        self.assertEqual(response.data["reason"], "reserved")
        self.assertEqual(
            response.data["message"],
            "This subdomain is reserved and cannot be used.",
        )
        self.assertTrue(response.data["suggestions"])

    def test_invalid_subdomain_returns_available_false_with_invalid_reason(self):
        response = self._check_subdomain("acme!")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["subdomain"], "acme!")
        self.assertFalse(response.data["available"])
        self.assertEqual(response.data["reason"], "invalid_format")
        self.assertEqual(
            response.data["message"],
            "Subdomain can only contain lowercase letters, numbers, and hyphens.",
        )
        self.assertIn("acme", response.data["suggestions"])

    def test_uppercase_input_is_normalized(self):
        response = self._check_subdomain("AcMe")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["subdomain"], "acme")
        self.assertTrue(response.data["available"])

    def test_leading_and_trailing_whitespace_is_trimmed(self):
        response = self._check_subdomain("  acme  ")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["subdomain"], "acme")
        self.assertTrue(response.data["available"])

    def test_suggestions_are_returned_for_invalid_taken_and_reserved_subdomains(self):
        Organizations.objects.create(
            name="Taken Org",
            slug="taken-org",
            subdomain="taken",
            official_email="taken@example.com",
            organization_type="School",
            industry_sector="Education",
            country="Nigeria",
            city="Lagos",
            status="active",
        )

        for value in ["taken", "admin", "bad!slug"]:
            response = self._check_subdomain(value)
            self.assertFalse(response.data["available"])
            self.assertTrue(response.data["suggestions"])

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_send_verification_succeeds_for_available_org_and_subdomain(self, mocked_generate, mocked_send):
        response = self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["message"], "Verification code sent successfully.")
        self.assertTrue(
            OrganizationRegistrationVerification.objects.filter(
                email="admin@example.com",
                subdomain="acme-academy",
            ).exists()
        )

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_resend_verification_succeeds_with_same_email_format_path(self, mocked_generate, mocked_send):
        first = self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )
        self.assertEqual(first.status_code, status.HTTP_200_OK)

        verification = OrganizationRegistrationVerification.objects.get(email="admin@example.com")
        verification.last_sent_at = timezone.now() - timedelta(minutes=2)
        verification.save(update_fields=["last_sent_at", "updated_at"])

        response = self.client.post(
            "/api/onboarding/registration/resend-verification/",
            self._resend_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["message"], "Verification code resent successfully.")
        self.assertEqual(mocked_send.call_count, 2)

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_resend_verification_rate_limit_returns_standardized_error(self, mocked_generate, mocked_send):
        first = self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )
        self.assertEqual(first.status_code, status.HTTP_200_OK)

        response = self.client.post(
            "/api/onboarding/registration/resend-verification/",
            self._resend_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(response.data["code"], "REGISTRATION_VERIFICATION_RESEND_FAILED")
        self.assertIn("Please wait", response.data["message"])

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_duplicate_organization_name_rejected(self, mocked_generate, mocked_send):
        Organizations.objects.create(
            name="Acme Academy",
            slug="acme-academy-existing",
            subdomain="acme-existing",
            official_email="existing@example.com",
            organization_type="School",
            industry_sector="Education",
            country="Nigeria",
            city="Lagos",
            status="active",
        )

        response = self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("organization_name", response.data)

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_duplicate_subdomain_rejected(self, mocked_generate, mocked_send):
        Organizations.objects.create(
            name="Different Org",
            slug="different-org",
            subdomain="acme-academy",
            official_email="existing@example.com",
            organization_type="School",
            industry_sector="Education",
            country="Nigeria",
            city="Lagos",
            status="active",
        )

        response = self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("subdomain", response.data)

    def test_send_verification_uses_same_reserved_and_format_validation(self):
        reserved_response = self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(subdomain="admin"),
            format="json",
        )
        invalid_response = self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(subdomain="bad!slug"),
            format="json",
        )

        self.assertEqual(reserved_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("subdomain", reserved_response.data)
        self.assertEqual(
            reserved_response.data["subdomain"][0],
            "This subdomain is reserved and cannot be used.",
        )
        self.assertEqual(invalid_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("subdomain", invalid_response.data)
        self.assertEqual(
            invalid_response.data["subdomain"][0],
            "Subdomain can only contain lowercase letters, numbers, and hyphens.",
        )

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_invalid_code_rejected(self, mocked_generate, mocked_send):
        self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )
        response = self.client.post(
            "/api/onboarding/registration/verify-code/",
            {"email": "admin@example.com", "code": "999999"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["message"], "Invalid verification code.")

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_expired_code_rejected(self, mocked_generate, mocked_send):
        self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )
        verification = OrganizationRegistrationVerification.objects.get(email="admin@example.com")
        verification.code_expires_at = timezone.now() - timedelta(minutes=1)
        verification.save(update_fields=["code_expires_at", "updated_at"])

        response = self.client.post(
            "/api/onboarding/registration/verify-code/",
            {"email": "admin@example.com", "code": "123456"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["message"], "Verification code has expired.")

    @patch("api.services.registration_verification_service.send_otp_email", return_value=True)
    @patch("api.services.registration_verification_service.generate_otp", return_value="123456")
    def test_valid_code_returns_verification_token(self, mocked_generate, mocked_send):
        self.client.post(
            "/api/onboarding/registration/send-verification/",
            self._send_payload(),
            format="json",
        )
        response = self.client.post(
            "/api/onboarding/registration/verify-code/",
            {"email": "admin@example.com", "code": "123456"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("verification_token", response.data)

    def _verified_token(self):
        with patch("api.services.registration_verification_service.send_otp_email", return_value=True), patch(
            "api.services.registration_verification_service.generate_otp",
            return_value="123456",
        ):
            self.client.post(
                "/api/onboarding/registration/send-verification/",
                self._send_payload(),
                format="json",
            )
        response = self.client.post(
            "/api/onboarding/registration/verify-code/",
            {"email": "admin@example.com", "code": "123456"},
            format="json",
        )
        return response.data["verification_token"]

    def test_organization_create_without_token_rejected(self):
        self.client.force_authenticate(user=self.bootstrap_user)
        response = self.client.post(
            "/api/organizations/",
            self._create_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("verification_token", response.data)
        self.assertFalse(Organizations.objects.filter(subdomain="acme-academy").exists())

    def test_token_email_mismatch_rejected(self):
        token = self._verified_token()
        self.client.force_authenticate(user=self.bootstrap_user)
        response = self.client.post(
            "/api/organizations/",
            self._create_payload(
                verification_token=token,
                email="different-admin@example.com",
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("verification_token", response.data)
        self.assertFalse(Organizations.objects.filter(subdomain="acme-academy").exists())

    def test_token_consumed_after_successful_organization_create(self):
        token = self._verified_token()
        self.client.force_authenticate(user=self.bootstrap_user)
        response = self.client.post(
            "/api/organizations/",
            self._create_payload(verification_token=token),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        verification = OrganizationRegistrationVerification.objects.get(email="admin@example.com")
        self.assertTrue(verification.token_used)

    def test_reused_token_rejected(self):
        token = self._verified_token()
        self.client.force_authenticate(user=self.bootstrap_user)
        first = self.client.post(
            "/api/organizations/",
            self._create_payload(verification_token=token),
            format="json",
        )
        Organizations.objects.filter(subdomain="acme-academy").delete()
        Users.objects.filter(email="admin@example.com").delete()
        second = self.client.post(
            "/api/organizations/",
            self._create_payload(verification_token=token),
            format="json",
        )

        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("verification_token", second.data)

    def test_public_create_organization_works_with_valid_verification_token(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn("organization", response.data)
        self.assertIn("user", response.data)
        self.assertIn("tokens", response.data)
        self.assertIn("access", response.data["tokens"])
        self.assertIn("refresh", response.data["tokens"])
        self.assertEqual(response.data["organization"]["subdomain"], "acme-academy")
        self.assertEqual(response.data["subscription"]["plan"], "free_trial")
        self.assertEqual(response.data["subscription"]["status"], "trial")

    def test_public_create_organization_auto_signs_in_primary_admin(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        access_token = response.data["tokens"]["access"]
        organization_id = response.data["organization"]["organization_id"]

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
        onboarding_response = self.client.get(
            f"/api/organizations/{organization_id}/onboarding/"
        )
        profile_response = self.client.get("/api/auth/profile/")

        self.assertEqual(onboarding_response.status_code, status.HTTP_200_OK)
        self.assertEqual(profile_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            profile_response.data["user"]["email"],
            "admin@example.com",
        )

    def test_public_create_organization_returns_initial_profile_onboarding_state(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["onboarding"]["status"], "in_progress")
        self.assertEqual(response.data["onboarding"]["current_step"], "organization_profile")

        organization = Organizations.objects.get(subdomain="acme-academy")
        onboarding = OrganizationOnboarding.objects.get(organization=organization)
        self.assertEqual(onboarding.steps.get(step_key="organization_profile").status, "active")
        self.assertEqual(onboarding.steps.get(step_key="primary_admin").status, "completed")
        self.assertEqual(onboarding.steps.get(step_key="plan_selection").status, "completed")
        self.assertEqual(onboarding.steps.get(step_key="review_details").status, "pending")
        self.assertEqual(onboarding.steps.get(step_key="unit_setup").status, "pending")

    def test_onboarding_status_endpoint_keeps_new_org_on_profile(self):
        token = self._verified_token()
        create_response = self._public_create(verification_token=token)

        self.assertEqual(create_response.status_code, status.HTTP_201_CREATED)
        access_token = create_response.data["tokens"]["access"]
        organization_id = create_response.data["organization"]["organization_id"]

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
        response = self.client.get(
            f"/api/organizations/{organization_id}/onboarding/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "in_progress")
        self.assertEqual(response.data["current_step"], "organization_profile")
        step_map = {step["step_key"]: step["status"] for step in response.data["steps"]}
        self.assertEqual(step_map["organization_profile"], "active")
        self.assertEqual(step_map["primary_admin"], "completed")
        self.assertEqual(step_map["plan_selection"], "completed")
        self.assertEqual(step_map["review_details"], "pending")
        self.assertEqual(step_map["unit_setup"], "pending")

    def test_public_create_organization_rejects_missing_token(self):
        response = self._public_create()

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("verification_token", response.data)

    def test_public_create_organization_rejects_invalid_or_reused_token(self):
        invalid = self._public_create(verification_token="invalid-token")
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(invalid.data["code"], "REGISTRATION_VERIFICATION_TOKEN_INVALID")
        self.assertIn("verification_token", invalid.data["details"])

        token = self._verified_token()
        first = self._public_create(verification_token=token)
        Organizations.objects.filter(subdomain="acme-academy").delete()
        Users.objects.filter(email="admin@example.com").delete()
        reused = self._public_create(verification_token=token)

        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(reused.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(reused.data["code"], "REGISTRATION_VERIFICATION_TOKEN_INVALID")
        self.assertIn("verification_token", reused.data["details"])

    def test_public_create_organization_uses_same_reserved_and_format_validation(self):
        reserved_response = self._public_create(
            verification_token="placeholder-token",
            subdomain="admin",
        )

        self.assertEqual(reserved_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("subdomain", reserved_response.data)
        self.assertEqual(
            reserved_response.data["subdomain"][0],
            "This subdomain is reserved and cannot be used.",
        )

        invalid_response = self._public_create(
            verification_token="placeholder-token",
            subdomain="bad!slug",
        )
        self.assertEqual(invalid_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("subdomain", invalid_response.data)
        self.assertEqual(
            invalid_response.data["subdomain"][0],
            "Subdomain can only contain lowercase letters, numbers, and hyphens.",
        )

    def test_public_create_organization_creates_primary_admin(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain="acme-academy")
        membership = OrganizationUsers.objects.get(
            organization=organization,
            user__email="admin@example.com",
        )
        self.assertTrue(membership.is_primary_admin)
        self.assertEqual(membership.membership_type, "owner")
        self.assertEqual(membership.membership_status, "active")
        self.assertEqual(membership.display_name, "Ada Okafor")
        self.assertEqual(membership.contact_email, "admin@example.com")
        self.assertEqual(membership.access_status, "active")

    def test_public_create_organization_creates_onboarding(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain="acme-academy")
        self.assertTrue(
            OrganizationOnboarding.objects.filter(organization=organization).exists()
        )

    def test_public_create_organization_succeeds_without_plan(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_public_create_organization_always_assigns_free_trial(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain="acme-academy")
        subscription = OrganizationSubscription.objects.get(organization=organization)
        self.assertEqual(subscription.plan, self.free_trial_plan)
        self.assertEqual(subscription.status, "trial")
        self.assertTrue(timezone.is_aware(subscription.trial_started_at))
        self.assertEqual(subscription.trial_ends_at - subscription.trial_started_at, timedelta(days=14))
        original_dates = (subscription.trial_started_at, subscription.trial_ends_at)
        retry = self._public_create(verification_token=token)
        self.assertEqual(retry.status_code, status.HTTP_400_BAD_REQUEST)
        subscription.refresh_from_db()
        self.assertEqual((subscription.trial_started_at, subscription.trial_ends_at), original_dates)
        self.assertEqual(OrganizationSubscription.objects.filter(organization=organization).count(), 1)

    def test_public_create_organization_rejects_submitted_paid_plan(self):
        token = self._verified_token()
        response = self._public_create(
            verification_token=token,
            plan=self.paid_plan.plan,
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("plan", response.data["details"])
        self.assertEqual(
            response.data["details"]["plan"][0],
            "Plan selection is not available during onboarding. Organizations start on Free Trial.",
        )

    def test_plan_selection_step_is_completed_for_public_registration(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain="acme-academy")
        onboarding = OrganizationOnboarding.objects.get(organization=organization)
        self.assertEqual(
            onboarding.steps.get(step_key="plan_selection").status,
            "completed",
        )

    def test_system_admin_creation_cannot_activate_unpaid_plan(self):
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.post(
            "/api/system-admin/organizations/",
            self._create_payload(
                plan=self.paid_plan.plan,
                subdomain="paid-org",
                email="paid@example.com",
                official_email="paid@example.com",
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain="paid-org")
        subscription = OrganizationSubscription.objects.get(organization=organization)
        self.assertEqual(subscription.plan.plan, 'free_trial')
        self.assertEqual(subscription.status, 'trial')

    def test_public_create_organization_creates_default_tenant_roles_and_modules(self):
        token = self._verified_token()
        response = self._public_create(verification_token=token)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain="acme-academy")
        expected_roles = {
            "Super Admin",
            "Unit Admin",
            "Audience Admin",
            "Read-Only Admin",
            "Member",
        }
        self.assertEqual(
            set(
                OrganizationRole.objects.filter(
                    organization=organization
                ).values_list("name", flat=True)
            ),
            expected_roles,
        )
        self.assertTrue(
            OrganizationModules.objects.filter(
                organization=organization,
                module=self.user_mgmt_module,
                is_enabled=True,
            ).exists()
        )

    def test_public_create_organization_allows_missing_city(self):
        token = self._verified_token()
        payload = self._create_payload(verification_token=token)
        payload.pop("city", None)
        response = self.client.post(
            "/api/onboarding/registration/create-organization/",
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain="acme-academy")
        self.assertIn(organization.city, ("", None))

    def test_existing_protected_organizations_route_remains_unchanged(self):
        token = self._verified_token()
        unauthenticated = self.client.post(
            "/api/organizations/",
            self._create_payload(verification_token=token),
            format="json",
        )
        self.assertEqual(unauthenticated.status_code, status.HTTP_401_UNAUTHORIZED)


class ReferenceDataTests(APITestCase):
    def setUp(self):
        seed_default_reference_data()
        self.plan = Plan.objects.create(
            plan="reference-plan",
            amount_monthly="1000.00",
            amount_yearly="10000.00",
            is_active=True,
        )
        self.organization = Organizations.objects.create(
            name="Reference Org",
            slug="reference-org",
            subdomain="reference-org",
            official_email="reference@example.com",
            organization_type="business",
            industry_sector="technology",
            country="nigeria",
            city="Lagos",
            status="active",
        )
        self.unit = Unit.objects.create(
            organization=self.organization,
            name="HQ Unit",
        )

    def _org_payload(self, **overrides):
        payload = {
            "name": "Validated Org",
            "official_email": "validated@example.com",
            "organization_type": "school",
            "industry_sector": "education",
            "country": "nigeria",
            "city": "Lagos",
            "subdomain": "validated-org",
            "plan": self.plan.plan,
            "first_name": "Ada",
            "last_name": "Okafor",
            "email": "ada.validated@example.com",
            "password": "ValidPass123!",
            "password_confirm": "ValidPass123!",
        }
        payload.update(overrides)
        return payload

    def test_get_reference_data_returns_all_active_categories(self):
        response = self.client.get("/api/reference-data/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("organization_type", response.data)
        self.assertIn("industry_sector", response.data)
        self.assertIn("attendance_identifier", response.data)
        self.assertIn("unit_type", response.data)
        self.assertIn("audience_type", response.data)
        self.assertIn("country", response.data)
        self.assertIn("timezone", response.data)

    def test_get_reference_data_category_returns_unit_types(self):
        response = self.client.get("/api/reference-data/unit_type/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["category"]["code"], "unit_type")
        self.assertEqual(response.data["category"]["name"], "Unit Type")
        self.assertTrue(any(item["code"] == "campus" for item in response.data["items"]))

    def test_missing_reference_category_returns_standardized_error(self):
        response = self.client.get("/api/reference-data/not-a-category/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.data["code"], "REFERENCE_CATEGORY_NOT_FOUND")
        self.assertEqual(response.data["message"], "Reference category not found.")
        self.assertEqual(response.data["details"]["category_code"], "not-a-category")

    def test_inactive_items_are_not_returned(self):
        item = ReferenceItem.objects.get(category__code="unit_type", code="campus")
        item.is_active = False
        item.save(update_fields=["is_active", "updated_at"])

        response = self.client.get("/api/reference-data/unit_type/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(any(entry["code"] == "campus" for entry in response.data["items"]))

    def test_organization_type_validation_accepts_active_reference_code(self):
        serializer = SystemAdminOrganizationUpsertSerializer(data=self._org_payload())

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["organization_type"], "School")
        self.assertEqual(serializer.validated_data["industry_sector"], "Education")
        self.assertEqual(serializer.validated_data["country"], "Nigeria")

    def test_organization_type_validation_rejects_invalid_code(self):
        serializer = SystemAdminOrganizationUpsertSerializer(
            data=self._org_payload(organization_type="invalid-type")
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("organization_type", serializer.errors)

    def test_unit_type_validation_accepts_active_reference_code(self):
        serializer = OnboardingUnitSetupSerializer(
            data={
                "name": "Campus Unit",
                "type": "campus",
                "country": "ghana",
            },
            context={"organization": self.organization},
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["type"], "campus")
        self.assertEqual(serializer.validated_data["country"], "Ghana")

    def test_audience_type_validation_rejects_invalid_code(self):
        serializer = OnboardingAudienceSetupSerializer(
            data={
                "name": "Audience A",
                "audience_type": "invalid-audience",
                "unit_id": self.unit.unit_id,
            },
            context={"organization": self.organization},
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("audience_type", serializer.errors)

    def test_seed_is_idempotent(self):
        category_count = ReferenceCategory.objects.count()
        item_count = ReferenceItem.objects.count()

        seed_default_reference_data()
        seed_default_reference_data()
        call_command("seed_reference_data")

        self.assertEqual(ReferenceCategory.objects.count(), category_count)
        self.assertEqual(ReferenceItem.objects.count(), item_count)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class PhaseOneAndTwoSecurityTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.system_admin = Users.objects.create_superuser(
            email="platform@example.com",
            password="AdminPass123!",
            username="platform.admin"
        )
        self.platform_role = PlatformRole.objects.create(name="Operations")
        PlatformUserRole.objects.create(user=self.system_admin, role=self.platform_role)

        self.plan = Plan.objects.create(
            plan="starter",
            amount_monthly="1000.00",
            amount_yearly="10000.00",
            is_active=True
        )
        self.organization = Organizations.objects.create(
            name="Tenant Org",
            slug="tenant-org",
            subdomain="tenant-org",
            official_email="tenant@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active"
        )
        self.subscription = OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active"
        )
        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={}
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={}
        )

        self.tenant_admin = Users.objects.create_user(
            email="tenant-admin@example.com",
            password="TenantPass123!",
            username="tenant.admin"
        )
        self.tenant_member = Users.objects.create_user(
            email="tenant-member@example.com",
            password="TenantPass123!",
            username="tenant.member"
        )
        self.outsider = Users.objects.create_user(
            email="outsider@example.com",
            password="TenantPass123!",
            username="outsider.user"
        )

        self.admin_membership = OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.tenant_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            accepted_at=timezone.now(),
            invited_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.tenant_admin,
            role=self.super_admin_role
        )

        self.member_membership = OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.tenant_member,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            accepted_at=timezone.now(),
            invited_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.tenant_member,
            role=self.member_role
        )

    def test_create_organization_assigns_primary_admin_and_super_admin_role(self):
        self.client.force_authenticate(user=self.system_admin)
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

        organization = Organizations.objects.get(subdomain="acme-academy")
        admin_user = Users.objects.get(email="ada@acme.test")
        membership = OrganizationUsers.objects.get(organization=organization, user=admin_user)

        self.assertTrue(membership.is_primary_admin)
        self.assertEqual(membership.membership_status, "active")
        self.assertEqual(membership.membership_type, "owner")
        self.assertEqual(membership.display_name, "Ada Okafor")
        self.assertEqual(membership.contact_email, "ada@acme.test")
        self.assertEqual(membership.access_status, "active")
        self.assertTrue(
            OrganizationUserRole.objects.filter(
                organization=organization,
                user=admin_user,
                role__name="Super Admin"
            ).exists()
        )

    def test_tenant_member_cannot_create_subscription(self):
        self.client.force_authenticate(user=self.tenant_member)
        response = self.client.post(
            "/api/organization-subscriptions/",
            {
                "organization_id": self.organization.organization_id,
                "plan_id": self.plan.plan,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_tenant_super_admin_can_create_subscription(self):
        self.client.force_authenticate(user=self.tenant_admin)
        response = self.client.post(
            "/api/organization-subscriptions/",
            {
                "organization_id": self.organization.organization_id,
                "plan_id": self.plan.plan,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_tenant_member_cannot_create_billing(self):
        self.client.force_authenticate(user=self.tenant_member)
        response = self.client.post(
            "/api/billing/",
            {
                "organization": self.organization.organization_id,
                "plan": self.plan.plan,
                "payment_status": "pending",
                "billing_cycle": "monthly",
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_platform_admin_can_create_billing(self):
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.post(
            "/api/billing/",
            {
                "organization": self.organization.organization_id,
                "plan": self.plan.plan,
                "payment_status": "pending",
                "billing_cycle": "monthly",
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_organization_user_unit_must_match_organization(self):
        other_org = Organizations.objects.create(
            name="Other Org",
            slug="other-org",
            subdomain="other-org",
            official_email="other@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active"
        )
        other_unit = Unit.objects.create(
            organization=other_org,
            name="Other Unit"
        )
        invalid_membership = OrganizationUsers(
            organization=self.organization,
            user=self.outsider,
            unit=other_unit,
            membership_status="active",
            membership_type="member",
        )

        with self.assertRaises(ValidationError):
            invalid_membership.full_clean()

    def test_audience_unit_must_match_organization(self):
        unit = Unit.objects.create(
            organization=self.organization,
            name="Main Unit"
        )
        other_org = Organizations.objects.create(
            name="Other Audience Org",
            slug="other-audience-org",
            subdomain="other-audience-org",
            official_email="other-audience@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active"
        )
        invalid_audience = OrganizationAudience(
            organization=other_org,
            unit=unit,
            name="Mismatch",
            audience_type="team"
        )

        with self.assertRaises(ValidationError):
            invalid_audience.full_clean()

    def test_attendance_session_requires_matching_unit_and_audience_organization(self):
        unit = Unit.objects.create(
            organization=self.organization,
            name="Attendance Unit"
        )
        audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=unit,
            name="Attendance Team",
            audience_type="team"
        )
        other_org = Organizations.objects.create(
            name="Other Attendance Org",
            slug="other-attendance-org",
            subdomain="other-attendance-org",
            official_email="other-attendance@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active"
        )
        invalid_session = AttendanceSession(
            organization=other_org,
            unit=unit,
            audience=audience,
            title="Mismatch Session",
            start_time=timezone.now(),
            end_time=timezone.now(),
            created_by=self.tenant_admin
        )

        with self.assertRaises(ValidationError):
            invalid_session.full_clean()

    def test_system_health_view_requires_platform_admin(self):
        request = self.factory.get("/api/system/health/")
        force_authenticate(request, user=self.outsider)
        response = SystemHealthViewSet.as_view({"get": "list"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class InvitationLifecycleTests(APITestCase):
    def setUp(self):
        self.organization = Organizations.objects.create(
            name="Invite Org",
            slug="invite-org",
            subdomain="invite-org",
            official_email="invite@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active"
        )
        self.plan = Plan.objects.create(
            plan="growth",
            amount_monthly="2000.00",
            amount_yearly="20000.00",
            is_active=True
        )
        OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active"
        )
        module = Modules.objects.create(module_id=9101, module_name="User Management", is_active=True)
        self.plan.modules.add(module)
        OrganizationModules.objects.create(organization=self.organization, module=module, is_enabled=True)
        sender = patch("api.services.invitation_service.send_html_email", return_value=True)
        sender.start()
        self.addCleanup(sender.stop)
        self.unit_a = Unit.objects.create(organization=self.organization, name="Unit A")
        self.unit_b = Unit.objects.create(organization=self.organization, name="Unit B")
        self.audience_a = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit_a,
            name="Audience A",
            audience_type="team"
        )

        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={}
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Unit Admin",
            permissions={}
        )
        self.audience_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Audience Admin",
            permissions={}
        )
        self.read_only_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Read-Only Admin",
            permissions={}
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={}
        )

        self.super_admin = Users.objects.create_user(
            email="super@example.com",
            password="InvitePass123!",
            username="super.admin"
        )
        self.member = Users.objects.create_user(
            email="member@example.com",
            password="InvitePass123!",
            username="plain.member"
        )
        self.unit_admin = Users.objects.create_user(
            email="unit@example.com",
            password="InvitePass123!",
            username="unit.admin"
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            accepted_at=timezone.now(),
            invited_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            accepted_at=timezone.now(),
            invited_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member,
            role=self.member_role
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            unit=self.unit_a,
            membership_status="active",
            membership_type="admin",
            joined_at=timezone.now(),
            accepted_at=timezone.now(),
            invited_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            role=self.unit_admin_role,
            unit=self.unit_a
        )

    def test_super_admin_can_invite_user(self):
        self.client.force_authenticate(user=self.super_admin)
        response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "new-user@example.com",
                "invited_role_id": self.member_role.id,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Invitations.objects.count(), 1)
        invite = Invitations.objects.get()
        self.assertEqual(invite.status, Invitations.STATUS_PENDING)
        self.assertTrue(invite.token)

    def test_plain_member_cannot_invite_user(self):
        self.client.force_authenticate(user=self.member)
        response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "blocked@example.com",
                "invited_role_id": self.member_role.id,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_unit_admin_cannot_invite_outside_their_unit(self):
        self.client.force_authenticate(user=self.unit_admin)
        response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "unit-fail@example.com",
                "invited_role_id": self.member_role.id,
                "invited_unit_id": self.unit_b.unit_id,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_duplicate_pending_invite_is_rejected(self):
        self.client.force_authenticate(user=self.super_admin)
        payload = {
            "organization_id": self.organization.organization_id,
            "invited_email": "duplicate@example.com",
            "invited_role_id": self.member_role.id,
        }
        first = self.client.post("/api/invitations/", payload, format="json")
        second = self.client.post("/api/invitations/", payload, format="json")

        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_accepted_invite_creates_active_membership(self):
        self.client.force_authenticate(user=self.super_admin)
        create_response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "accepted@example.com",
                "invited_role_id": self.member_role.id,
                "invited_unit_id": self.unit_a.unit_id,
            },
            format="json"
        )
        invite_token = create_response.data["token"]
        self.client.force_authenticate(user=None)

        accept_response = self.client.post(
            "/api/invitations/accept/",
            {
                "token": invite_token,
                "first_name": "Accepted",
                "last_name": "User",
                "username": "accepted.user",
                "password": "AcceptedPass123!",
                "password_confirm": "AcceptedPass123!",
            },
            format="json"
        )
        self.assertEqual(accept_response.status_code, status.HTTP_200_OK)

        user = Users.objects.get(email="accepted@example.com")
        membership = OrganizationUsers.objects.get(organization=self.organization, user=user)
        self.assertEqual(membership.membership_status, "active")
        self.assertEqual(membership.unit, self.unit_a)
        self.assertIsNotNone(membership.accepted_at)

    def test_accepted_invite_creates_organization_user_role(self):
        self.client.force_authenticate(user=self.super_admin)
        create_response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "audience-admin@example.com",
                "invited_role_id": self.audience_admin_role.id,
                "invited_unit_id": self.unit_a.unit_id,
                "invited_audience_id": self.audience_a.audience_id,
            },
            format="json"
        )
        invite_token = create_response.data["token"]
        self.client.force_authenticate(user=None)

        self.client.post(
            "/api/invitations/accept/",
            {
                "token": invite_token,
                "first_name": "Audience",
                "last_name": "Admin",
                "username": "audience.admin",
                "password": "AudiencePass123!",
                "password_confirm": "AudiencePass123!",
            },
            format="json"
        )

        user = Users.objects.get(email="audience-admin@example.com")
        self.assertTrue(
            OrganizationUserRole.objects.filter(
                organization=self.organization,
                user=user,
                role=self.audience_admin_role,
                unit=self.unit_a,
                audience=self.audience_a,
            ).exists()
        )

    def test_expired_invite_is_rejected(self):
        invitation = Invitations.objects.create(
            organization=self.organization,
            invited_email="expired@example.com",
            invited_by=self.super_admin,
            invited_role=self.member_role,
            token="expired-token",
            status=Invitations.STATUS_PENDING,
            expires_at=timezone.now() - timezone.timedelta(days=1),
        )
        response = self.client.post(
            "/api/invitations/accept/",
            {"token": invitation.token},
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_revoked_invite_is_rejected(self):
        self.client.force_authenticate(user=self.super_admin)
        create_response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "revoked@example.com",
                "invited_role_id": self.member_role.id,
            },
            format="json"
        )
        invitation_id = create_response.data["invite_id"]
        token = create_response.data["token"]
        revoke_response = self.client.post(
            f"/api/invitations/{invitation_id}/revoke/",
            {},
            format="json"
        )
        self.assertEqual(revoke_response.status_code, status.HTTP_200_OK)
        self.client.force_authenticate(user=None)
        accept_response = self.client.post(
            "/api/invitations/accept/",
            {"token": token},
            format="json"
        )
        self.assertEqual(accept_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_role_in_org_is_not_referenced_anywhere(self):
        workspace = Path(__file__).resolve().parent
        for path in workspace.rglob("*"):
            if not path.is_file():
                continue
            if path == Path(__file__).resolve() or path.suffix != ".py" or "migrations" in path.parts:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("role_in_org", content, f"Found legacy role_in_org reference in {path}")


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class OrganizationOnboardingTests(APITestCase):
    def setUp(self):
        self.system_admin = Users.objects.create_superuser(
            email="onboarding-system@example.com",
            password="AdminPass123!",
            username="onboarding.system"
        )
        self.plan = Plan.objects.create(
            plan="starter-onboarding",
            amount_monthly="3000.00",
            amount_yearly="30000.00",
            is_active=True
        )

        self.organization = Organizations.objects.create(
            name="Onboarding Org",
            slug="onboarding-org",
            subdomain="onboarding-org",
            official_email="onboarding@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active"
        )
        OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active"
        )
        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={}
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={}
        )
        self.super_admin = Users.objects.create_user(
            email="org-super@example.com",
            password="OnboardPass123!",
            username="org.super"
        )
        self.member = Users.objects.create_user(
            email="org-member@example.com",
            password="OnboardPass123!",
            username="org.member"
        )
        self.outsider = Users.objects.create_user(
            email="other-org@example.com",
            password="OnboardPass123!",
            username="other.org"
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member,
            role=self.member_role
        )

        self.other_org = Organizations.objects.create(
            name="Other Tenant",
            slug="other-tenant",
            subdomain="other-tenant",
            official_email="other-tenant@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active"
        )
        other_super_role = OrganizationRole.objects.create(
            organization=self.other_org,
            name="Super Admin",
            permissions={}
        )
        OrganizationUsers.objects.create(
            organization=self.other_org,
            user=self.outsider,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.other_org,
            user=self.outsider,
            role=other_super_role
        )

    def test_organization_creation_creates_onboarding_record(self):
        self.client.force_authenticate(user=self.system_admin)
        payload = {
            "name": "Created Org",
            "official_email": "created@example.com",
            "organization_type": "School",
            "industry_sector": "Education",
            "city": "Lagos",
            "subdomain": "created-org",
            "plan": self.plan.plan,
            "first_name": "Ada",
            "last_name": "Creator",
            "email": "ada.creator@example.com",
            "password": "CreatePass123!",
            "password_confirm": "CreatePass123!",
        }

        response = self.client.post("/api/system-admin/organizations/", payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        organization = Organizations.objects.get(subdomain="created-org")
        self.assertTrue(
            OrganizationOnboarding.objects.filter(organization=organization).exists()
        )

    def test_default_onboarding_steps_are_created(self):
        self.client.force_authenticate(user=self.system_admin)
        payload = {
            "name": "Steps Org",
            "official_email": "steps@example.com",
            "organization_type": "School",
            "industry_sector": "Education",
            "city": "Lagos",
            "subdomain": "steps-org",
            "plan": self.plan.plan,
            "first_name": "Step",
            "last_name": "Owner",
            "email": "step.owner@example.com",
            "password": "StepsPass123!",
            "password_confirm": "StepsPass123!",
        }
        self.client.post("/api/system-admin/organizations/", payload, format="json")
        organization = Organizations.objects.get(subdomain="steps-org")
        onboarding = OrganizationOnboarding.objects.get(organization=organization)
        step_keys = list(onboarding.steps.order_by("order").values_list("step_key", flat=True))
        self.assertEqual(
            step_keys,
            [
                "organization_profile",
                "primary_admin",
                "plan_selection",
                "review_details",
                "unit_setup",
                "admin_invites",
                "audience_setup",
                "launch",
            ]
        )

    def test_new_organization_keeps_profile_active_and_primary_admin_completed(self):
        self.client.force_authenticate(user=self.system_admin)
        payload = {
            "name": "Auto Complete Org",
            "official_email": "auto@example.com",
            "organization_type": "School",
            "industry_sector": "Education",
            "city": "Lagos",
            "subdomain": "auto-complete-org",
            "plan": self.plan.plan,
            "first_name": "Auto",
            "last_name": "Owner",
            "email": "auto.owner@example.com",
            "password": "AutoPass123!",
            "password_confirm": "AutoPass123!",
        }
        self.client.post("/api/system-admin/organizations/", payload, format="json")
        organization = Organizations.objects.get(subdomain="auto-complete-org")
        onboarding = OrganizationOnboarding.objects.get(organization=organization)
        profile_step = onboarding.steps.get(step_key="organization_profile")
        admin_step = onboarding.steps.get(step_key="primary_admin")
        review_step = onboarding.steps.get(step_key="review_details")
        unit_step = onboarding.steps.get(step_key="unit_setup")
        self.assertEqual(onboarding.current_step, "organization_profile")
        self.assertEqual(profile_step.status, "active")
        self.assertEqual(admin_step.status, "completed")
        self.assertEqual(review_step.status, "pending")
        self.assertEqual(unit_step.status, "pending")

    def test_plan_selection_is_completed_when_subscription_exists(self):
        self.client.force_authenticate(user=self.super_admin)
        response = self.client.get(
            f"/api/organizations/{self.organization.organization_id}/onboarding/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        plan_step = onboarding.steps.get(step_key="plan_selection")
        self.assertEqual(plan_step.status, "completed")

    def test_member_cannot_complete_onboarding_step(self):
        self.client.force_authenticate(user=self.member)
        response = self.client.post(
            f"/api/organizations/{self.organization.organization_id}/onboarding/steps/review_details/complete/",
            {"metadata": {"checked": True}},
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_super_admin_can_complete_onboarding_step(self):
        self.client.force_authenticate(user=self.super_admin)
        response = self.client.post(
            f"/api/organizations/{self.organization.organization_id}/onboarding/steps/review_details/complete/",
            {"metadata": {"checked": True}},
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(
            onboarding.steps.get(step_key="review_details").status,
            "completed"
        )

    def test_launch_is_blocked_if_required_steps_are_incomplete(self):
        self.client.force_authenticate(user=self.super_admin)
        response = self.client.post(
            f"/api/organizations/{self.organization.organization_id}/onboarding/launch/",
            {},
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_launch_succeeds_when_required_steps_are_completed(self):
        self.client.force_authenticate(user=self.super_admin)
        self.client.get(f"/api/organizations/{self.organization.organization_id}/onboarding/")
        self.client.post(
            f"/api/organizations/{self.organization.organization_id}/onboarding/steps/review_details/complete/",
            {"metadata": {"checked": True}},
            format="json"
        )
        self.client.post(
            f"/api/organizations/{self.organization.organization_id}/onboarding/steps/unit_setup/complete/",
            {"metadata": {"units_created": 1}},
            format="json"
        )
        response = self.client.post(
            f"/api/organizations/{self.organization.organization_id}/onboarding/launch/",
            {},
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(onboarding.status, "completed")
        self.assertEqual(onboarding.steps.get(step_key="launch").status, "completed")

    def test_cross_tenant_onboarding_access_is_denied(self):
        self.client.force_authenticate(user=self.outsider)
        response = self.client.get(
            f"/api/organizations/{self.organization.organization_id}/onboarding/"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class TenantAuditLogTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.system_admin = Users.objects.create_superuser(
            email="audit-system@example.com",
            password="AdminPass123!",
            username="audit.system"
        )
        self.organization = Organizations.objects.create(
            name="Audit Org",
            slug="audit-org",
            subdomain="audit-org",
            official_email="audit@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active"
        )
        self.plan = Plan.objects.create(
            plan="audit-plan",
            amount_monthly="4000.00",
            amount_yearly="40000.00",
            is_active=True
        )
        OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active"
        )
        self.unit = Unit.objects.create(organization=self.organization, name="Audit Unit")
        self.audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit,
            name="Audit Audience",
            audience_type="team"
        )
        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={}
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Unit Admin",
            permissions={}
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={}
        )
        self.super_admin = Users.objects.create_user(
            email="audit-super@example.com",
            password="AuditPass123!",
            username="audit.super"
        )
        self.unit_admin = Users.objects.create_user(
            email="audit-unit@example.com",
            password="AuditPass123!",
            username="audit.unit"
        )
        self.member = Users.objects.create_user(
            email="audit-member@example.com",
            password="AuditPass123!",
            username="audit.member"
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            unit=self.unit,
            membership_status="active",
            membership_type="admin",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            role=self.unit_admin_role,
            unit=self.unit
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member,
            role=self.member_role
        )

    def test_tenant_audit_log_is_created_for_onboarding_step_completion(self):
        self.client.force_authenticate(user=self.super_admin)
        self.client.get(f"/api/organizations/{self.organization.organization_id}/onboarding/")
        response = self.client.post(
            f"/api/organizations/{self.organization.organization_id}/onboarding/steps/review_details/complete/",
            {"metadata": {"done": True}},
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action_category="onboarding",
                action__icontains="Completed onboarding step",
            ).exists()
        )

    def test_tenant_audit_log_is_created_for_invitation_creation(self):
        self.client.force_authenticate(user=self.super_admin)
        response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "audited-invite@example.com",
                "invited_role_id": self.member_role.id,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action_category="invitation",
                action__icontains="Invited",
            ).exists()
        )

    def test_tenant_audit_log_is_created_for_invitation_acceptance(self):
        self.client.force_authenticate(user=self.super_admin)
        create_response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "accept-audit@example.com",
                "invited_role_id": self.member_role.id,
            },
            format="json"
        )
        token = create_response.data["token"]
        self.client.force_authenticate(user=None)
        accept_response = self.client.post(
            "/api/invitations/accept/",
            {
                "token": token,
                "first_name": "Accept",
                "last_name": "Audit",
                "username": "accept.audit",
                "password": "AcceptAudit123!",
                "password_confirm": "AcceptAudit123!",
            },
            format="json"
        )
        self.assertEqual(accept_response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action_category="invitation",
                action__icontains="Accepted invitation",
            ).exists()
        )

    def test_tenant_audit_log_is_created_for_unit_creation(self):
        request = self.factory.post("/api/units/", {"name": "Created Unit"}, format="json")
        force_authenticate(request, user=self.super_admin)
        response = UnitViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action_category="unit",
                action__icontains="Created unit",
            ).exists()
        )

    def test_tenant_audit_log_is_created_for_audience_creation(self):
        request = self.factory.post(
            "/api/audiences/",
            {"name": "Created Audience", "audience_type": "team", "unit": self.unit.unit_id},
            format="json"
        )
        force_authenticate(request, user=self.super_admin)
        response = OrganizationAudienceViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action_category="audience",
                action__icontains="Created audience",
            ).exists()
        )

    def test_tenant_audit_log_requires_organization(self):
        with self.assertRaises(ValidationError):
            TenantAuditLog(
                action="Missing org",
                action_category="test",
                target_entity_type="test",
            ).full_clean()

    def test_tenant_audit_log_cannot_be_updated(self):
        log = TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.super_admin,
            action="Original",
            action_category="test",
            target_entity_type="test",
        )
        with self.assertRaises(ValidationError):
            log.action = "Changed"
            log.save()

    def test_tenant_audit_log_cannot_be_deleted(self):
        log = TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.super_admin,
            action="Original",
            action_category="test",
            target_entity_type="test",
        )
        with self.assertRaises(ValidationError):
            log.delete()

    def test_super_admin_can_view_logs(self):
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.super_admin,
            action="Admin view",
            action_category="test",
            target_entity_type="test",
        )
        self.client.force_authenticate(user=self.super_admin)
        response = self.client.get(f"/api/organizations/{self.organization.organization_id}/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_unit_admin_only_sees_unit_scoped_logs(self):
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.super_admin,
            action="Unit scoped",
            action_category="test",
            target_entity_type="test",
            unit=self.unit,
        )
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.super_admin,
            action="Org wide",
            action_category="test",
            target_entity_type="test",
        )
        self.client.force_authenticate(user=self.unit_admin)
        response = self.client.get(f"/api/organizations/{self.organization.organization_id}/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["action"], "Unit scoped")

    def test_member_cannot_view_logs(self):
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.super_admin,
            action="Denied member",
            action_category="test",
            target_entity_type="test",
        )
        self.client.force_authenticate(user=self.member)
        response = self.client.get(f"/api/organizations/{self.organization.organization_id}/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_system_admin_can_view_read_only_logs(self):
        TenantAuditLog.objects.create(
            organization=self.organization,
            actor_user=self.super_admin,
            action="Platform read",
            action_category="test",
            target_entity_type="test",
        )
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.get(f"/api/organizations/{self.organization.organization_id}/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class PlatformAuditLogTests(APITestCase):
    def setUp(self):
        self.system_admin = Users.objects.create_superuser(
            email="platform-system@example.com",
            password="AdminPass123!",
            username="platform.system"
        )
        self.organization = Organizations.objects.create(
            name="Platform Audit Org",
            slug="platform-audit-org",
            subdomain="platform-audit-org",
            official_email="platform-audit@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active"
        )
        self.plan = Plan.objects.create(
            plan="platform-audit-plan",
            amount_monthly="5000.00",
            amount_yearly="50000.00",
            is_active=True
        )
        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={}
        )
        self.tenant_super_admin = Users.objects.create_user(
            email="tenant-super@example.com",
            password="TenantPass123!",
            username="tenant.super"
        )
        self.developer = Users.objects.create_user(
            email="platform-dev@example.com",
            password="DevPass123!",
            username="platform.dev"
        )
        self.developer_role = PlatformRole.objects.get(name="Developer")
        self.audit_permission, _ = PlatformPermission.objects.get_or_create(
            code="view_platform_audit_logs",
            defaults={"description": "Can view platform audit logs"}
        )
        PlatformRolePermission.objects.create(
            role=self.developer_role,
            permission=self.audit_permission
        )
        PlatformUserRole.objects.create(
            user=self.developer,
            role=self.developer_role
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.tenant_super_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.tenant_super_admin,
            role=self.super_admin_role
        )

    def test_platform_audit_log_requires_no_organization(self):
        log = PlatformAuditLog.objects.create(
            actor_user=self.system_admin,
            action="Standalone platform action",
            action_category="test",
            target_entity_type="platform",
        )
        self.assertIsNone(log.organization)

    def test_platform_audit_log_cannot_be_updated(self):
        log = PlatformAuditLog.objects.create(
            actor_user=self.system_admin,
            action="Original platform log",
            action_category="test",
            target_entity_type="platform",
        )
        with self.assertRaises(ValidationError):
            log.action = "Updated"
            log.save()

    def test_platform_audit_log_cannot_be_deleted(self):
        log = PlatformAuditLog.objects.create(
            actor_user=self.system_admin,
            action="Original platform log",
            action_category="test",
            target_entity_type="platform",
        )
        with self.assertRaises(ValidationError):
            log.delete()

    def test_system_admin_can_view_platform_audit_logs(self):
        PlatformAuditLog.objects.create(
            actor_user=self.system_admin,
            action="Viewed platform logs",
            action_category="test",
            target_entity_type="platform",
        )
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.get("/api/system-admin/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_platform_user_with_explicit_permission_can_view_platform_audit_logs(self):
        PlatformAuditLog.objects.create(
            actor_user=self.system_admin,
            action="Permissioned view",
            action_category="test",
            target_entity_type="platform",
        )
        self.client.force_authenticate(user=self.developer)
        response = self.client.get("/api/system-admin/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_tenant_super_admin_cannot_view_platform_audit_logs(self):
        self.client.force_authenticate(user=self.tenant_super_admin)
        response = self.client.get("/api/system-admin/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_platform_audit_log_is_created_for_system_admin_tenant_action(self):
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.post(
            "/api/system-admin/organizations/",
            {
                "name": "Platform Created Org",
                "official_email": "created@example.com",
                "organization_type": "School",
                "industry_sector": "Education",
                "city": "Abuja",
                "subdomain": "platform-created-org",
                "plan": self.plan.plan,
                "first_name": "Ada",
                "last_name": "Admin",
                "email": "ada.admin@example.com",
                "password": "PlatformAdmin123!",
                "password_confirm": "PlatformAdmin123!",
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            PlatformAuditLog.objects.filter(
                action_category="organization",
                action="Created organization from system admin",
                organization__name="Platform Created Org",
            ).exists()
        )

    def test_platform_audit_log_is_created_for_system_admin_module_action(self):
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.post(
            "/api/system-admin/modules/",
            {
                "module_id": 7001,
                "module_name": "Platform Audit Module",
                "description": "Module for platform audit test",
                "is_active": True,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            PlatformAuditLog.objects.filter(
                action_category="module",
                action="Created module from system admin",
                target_entity_id="7001",
            ).exists()
        )

    def test_platform_audit_log_is_created_for_plan_action(self):
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.post(
            "/api/system-admin/plans/",
            {
                "plan": "enterprise-audit",
                "amount_monthly": "10000.00",
                "amount_yearly": "100000.00",
                "max_units_allowed": 10,
                "max_users_allowed": 100,
                "module_ids": [],
                "is_active": True,
            },
            format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            PlatformAuditLog.objects.filter(
                action_category="plan",
                action="Created plan from system admin",
                target_entity_id="enterprise-audit",
            ).exists()
        )

    def test_denied_platform_access_is_logged_where_practical(self):
        self.client.force_authenticate(user=self.tenant_super_admin)
        response = self.client.get("/api/system-admin/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(
            PlatformAuditLog.objects.filter(
                actor_user=self.tenant_super_admin,
                action="Denied platform audit log access",
                result="denied",
            ).exists()
        )


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class TenantResolverAndScopeEnforcementTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.system_admin = Users.objects.create_superuser(
            email="resolver-system@example.com",
            password="AdminPass123!",
            username="resolver.system",
        )
        self.organization_a = Organizations.objects.create(
            name="Resolver Org A",
            slug="resolver-org-a",
            subdomain="resolver-a",
            official_email="resolver-a@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active",
        )
        self.organization_b = Organizations.objects.create(
            name="Resolver Org B",
            slug="resolver-org-b",
            subdomain="resolver-b",
            official_email="resolver-b@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active",
        )
        self.plan = Plan.objects.create(
            plan="resolver-plan",
            amount_monthly="2500.00",
            amount_yearly="25000.00",
            is_active=True,
        )
        OrganizationSubscription.objects.create(
            organization=self.organization_a,
            plan=self.plan,
            status="active",
        )
        OrganizationSubscription.objects.create(
            organization=self.organization_b,
            plan=self.plan,
            status="active",
        )
        self.unit_a = Unit.objects.create(organization=self.organization_a, name="Unit A")
        self.unit_b = Unit.objects.create(organization=self.organization_b, name="Unit B")
        self.audience_a = OrganizationAudience.objects.create(
            organization=self.organization_a,
            unit=self.unit_a,
            name="Audience A",
            audience_type="team",
        )
        self.audience_b = OrganizationAudience.objects.create(
            organization=self.organization_b,
            unit=self.unit_b,
            name="Audience B",
            audience_type="team",
        )
        self.super_role_a = OrganizationRole.objects.create(
            organization=self.organization_a,
            name="Super Admin",
            permissions={},
        )
        self.super_role_b = OrganizationRole.objects.create(
            organization=self.organization_b,
            name="Super Admin",
            permissions={},
        )
        self.member_role_a = OrganizationRole.objects.create(
            organization=self.organization_a,
            name="Member",
            permissions={},
        )
        self.multi_org_admin = Users.objects.create_user(
            email="multi-admin@example.com",
            password="AdminPass123!",
            username="multi.admin",
        )
        self.member_user = Users.objects.create_user(
            email="member-scope@example.com",
            password="MemberPass123!",
            username="member.scope",
        )

        OrganizationUsers.objects.create(
            organization=self.organization_a,
            user=self.multi_org_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization_a,
            user=self.multi_org_admin,
            role=self.super_role_a,
        )
        OrganizationUsers.objects.create(
            organization=self.organization_b,
            user=self.multi_org_admin,
            membership_status="active",
            membership_type="admin",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization_b,
            user=self.multi_org_admin,
            role=self.super_role_b,
        )
        OrganizationUsers.objects.create(
            organization=self.organization_a,
            user=self.member_user,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization_a,
            user=self.member_user,
            role=self.member_role_a,
        )

    def test_multi_org_user_without_org_context_is_rejected(self):
        request = self.factory.post("/api/units/", {"name": "No Context Unit"}, format="json")
        force_authenticate(request, user=self.multi_org_admin)
        response = UnitViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_multi_org_user_with_valid_org_context_is_allowed(self):
        request = self.factory.post(
            "/api/units/",
            {"name": "Scoped Unit"},
            format="json",
            HTTP_HOST=f"{self.organization_a.subdomain}.example.com",
        )
        force_authenticate(request, user=self.multi_org_admin)
        attach_tenant_context(request)
        response = UnitViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Unit.objects.filter(organization=self.organization_a, name="Scoped Unit").exists())

    def test_payload_organization_id_mismatch_is_rejected(self):
        request = self.factory.post(
            "/api/billing/",
            {
                "organization": self.organization_b.organization_id,
                "plan": self.plan.plan,
                "payment_status": "pending",
                "payment_method": "card",
                "billing_cycle": "monthly",
            },
            format="json",
            HTTP_HOST=f"{self.organization_a.subdomain}.example.com",
        )
        force_authenticate(request, user=self.multi_org_admin)
        attach_tenant_context(request)
        response = BillingViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_unit_from_another_org_is_rejected(self):
        request = self.factory.post(
            "/api/audiences/",
            {
                "name": "Wrong Unit Audience",
                "audience_type": "team",
                "unit": self.unit_b.unit_id,
            },
            format="json",
            HTTP_HOST=f"{self.organization_a.subdomain}.example.com",
        )
        force_authenticate(request, user=self.multi_org_admin)
        attach_tenant_context(request)
        response = OrganizationAudienceViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_audience_from_another_org_is_rejected(self):
        request = self.factory.post(
            "/api/attendance/",
            {
                "title": "Cross Audience Session",
                "audience": self.audience_b.audience_id,
                "status": "draft",
                "start_time": timezone.now().isoformat(),
                "end_time": (timezone.now() + timedelta(hours=1)).isoformat(),
            },
            format="json",
            HTTP_HOST=f"{self.organization_a.subdomain}.example.com",
        )
        force_authenticate(request, user=self.multi_org_admin)
        attach_tenant_context(request)
        response = AttendanceSessionViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_tenant_route_does_not_silently_use_first_membership(self):
        request = self.factory.post("/api/units/", {"name": "Ambiguous Unit"}, format="json")
        force_authenticate(request, user=self.multi_org_admin)
        response = UnitViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Unit.objects.filter(name="Ambiguous Unit").exists())

    def test_platform_route_does_not_require_tenant_context(self):
        self.client.force_authenticate(user=self.system_admin)
        response = self.client.get("/api/system-admin/audit-logs/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_tenant_super_admin_still_works_with_valid_org_context(self):
        self.client.force_authenticate(user=self.multi_org_admin)
        response = self.client.post(
            f"/api/organizations/{self.organization_a.organization_id}/onboarding/steps/review_details/complete/",
            {"metadata": {"approved": True}},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_plain_member_still_blocked_from_admin_mutations(self):
        self.client.force_authenticate(user=self.member_user)
        response = self.client.post(
            f"/api/organizations/{self.organization_a.organization_id}/onboarding/steps/review_details/complete/",
            {"metadata": {"approved": True}},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cross_tenant_denied_attempt_is_logged(self):
        request = self.factory.post(
            "/api/audiences/",
            {
                "name": "Logged Cross Tenant Attempt",
                "audience_type": "team",
                "unit": self.unit_b.unit_id,
            },
            format="json",
            HTTP_HOST=f"{self.organization_a.subdomain}.example.com",
        )
        force_authenticate(request, user=self.multi_org_admin)
        attach_tenant_context(request)
        response = OrganizationAudienceViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization_a,
                action="Denied tenant context resolution",
                result="denied",
            ).exists()
        )


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class PlanAndSubscriptionLimitEnforcementTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Limits Org",
            slug="limits-org",
            subdomain="limits-org",
            official_email="limits@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active",
        )
        self.admin_user = Users.objects.create_user(
            email="limits-admin@example.com",
            password="AdminPass123!",
            username="limits.admin",
        )
        self.member_user = Users.objects.create_user(
            email="existing-member@example.com",
            password="MemberPass123!",
            username="existing.member",
        )
        self.new_user = Users.objects.create_user(
            email="new-member@example.com",
            password="MemberPass123!",
            username="new.member",
        )
        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={},
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Unit Admin",
            permissions={},
        )
        self.audience_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Audience Admin",
            permissions={},
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={},
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.admin_user,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.admin_user,
            role=self.super_admin_role,
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member_user,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member_user,
            role=self.member_role,
        )

        self.attendance_module = Modules.objects.create(
            module_id=101,
            module_name="Attendance",
            description="Attendance",
            is_active=True,
        )
        self.user_mgmt_module = Modules.objects.create(
            module_id=102,
            module_name="User Management",
            description="User management",
            is_active=True,
        )
        self.billing_module = Modules.objects.create(
            module_id=103,
            module_name="Billing",
            description="Billing",
            is_active=True,
        )
        self.reports_module = Modules.objects.create(
            module_id=104,
            module_name="Reports",
            description="Reports",
            is_active=True,
        )
        self.plan = Plan.objects.create(
            plan="limits-plan",
            amount_monthly="5000.00",
            amount_yearly="50000.00",
            max_units_allowed=1,
            max_users_allowed=2,
            is_active=True,
        )
        self.plan.modules.set([self.attendance_module, self.user_mgmt_module, self.reports_module, self.billing_module])
        self.subscription = OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active",
        )
        self.primary_unit = Unit.objects.create(
            organization=self.organization,
            name="Primary Unit",
            status="active",
        )
        self.audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.primary_unit,
            name="Primary Audience",
            audience_type="team",
        )
        OrganizationModules.objects.create(
            organization=self.organization,
            module=self.attendance_module,
            is_enabled=True,
        )
        OrganizationModules.objects.create(
            organization=self.organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )
        OrganizationModules.objects.create(
            organization=self.organization,
            module=self.reports_module,
            is_enabled=True,
        )
        OrganizationModules.objects.create(
            organization=self.organization,
            module=self.billing_module,
            is_enabled=True,
        )

    def _attendance_request(self):
        return {
            "title": "Team Standup",
            "audience": self.audience.audience_id,
            "status": "draft",
            "start_time": timezone.now().isoformat(),
            "end_time": (timezone.now() + timedelta(hours=1)).isoformat(),
        }

    def test_user_limit_reached_blocks_member_creation(self):
        request = self.factory.post(
            f"/api/organizations/{self.organization.organization_id}/add_member/",
            {"user_id": self.new_user.user_id},
            format="json",
        )
        force_authenticate(request, user=self.admin_user)
        response = OrganizationViewSet.as_view({"post": "add_member"})(request, pk=self.organization.organization_id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "plan_limit_reached")

    def test_user_limit_reached_blocks_invitation_creation(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            "/api/invitations/",
            {
                "organization_id": self.organization.organization_id,
                "invited_email": "invitee@example.com",
                "invited_role_id": self.member_role.id,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "plan_limit_reached")

    def test_unit_limit_reached_blocks_unit_creation(self):
        request = self.factory.post("/api/units/", {"name": "Overflow Unit"}, format="json")
        force_authenticate(request, user=self.admin_user)
        response = UnitViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "plan_limit_reached")

    def test_expired_subscription_blocks_attendance_session_creation(self):
        self.subscription.status = "cancelled"
        self.subscription.save(update_fields=["status"])
        request = self.factory.post("/api/attendance/", self._attendance_request(), format="json")
        force_authenticate(request, user=self.admin_user)
        response = AttendanceSessionViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["reason"], "subscription_status")

    def test_expired_subscription_rejects_legacy_unverified_activation(self):
        self.subscription.status = "cancelled"
        self.subscription.save(update_fields=["status"])
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            "/api/organization-subscriptions/",
            {
                "organization_id": self.organization.organization_id,
                "plan_id": self.plan.plan,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, 'cancelled')

    def test_unavailable_module_blocks_organization_module_enablement(self):
        self.plan.modules.remove(self.billing_module)
        request = self.factory.post(
            f"/api/organizations/{self.organization.organization_id}/enable_module/",
            {"module_id": self.billing_module.module_id},
            format="json",
        )
        force_authenticate(request, user=self.admin_user)
        response = OrganizationViewSet.as_view({"post": "enable_module"})(request, pk=self.organization.organization_id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "feature_not_in_plan")

    def test_inactive_global_module_blocks_access_even_if_included_in_plan(self):
        self.attendance_module.is_active = False
        self.attendance_module.save(update_fields=["is_active"])
        request = self.factory.post("/api/attendance/", self._attendance_request(), format="json")
        force_authenticate(request, user=self.admin_user)
        response = AttendanceSessionViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "MODULE_INACTIVE_GLOBAL")

    def test_plan_module_missing_blocks_access(self):
        self.plan.modules.remove(self.attendance_module)
        request = self.factory.post("/api/attendance/", self._attendance_request(), format="json")
        force_authenticate(request, user=self.admin_user)
        response = AttendanceSessionViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "feature_not_in_plan")

    def test_organization_module_disabled_blocks_feature_access(self):
        org_module = OrganizationModules.objects.get(
            organization=self.organization,
            module=self.attendance_module,
        )
        org_module.is_enabled = False
        org_module.save(update_fields=["is_enabled"])
        request = self.factory.post("/api/attendance/", self._attendance_request(), format="json")
        force_authenticate(request, user=self.admin_user)
        response = AttendanceSessionViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "ORGANIZATION_MODULE_DISABLED")

    def test_denied_plan_limit_action_creates_tenant_audit_log(self):
        request = self.factory.post("/api/units/", {"name": "Audit Limit Unit"}, format="json")
        force_authenticate(request, user=self.admin_user)
        response = UnitViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Denied create_unit",
                action_category="plan_limit",
                result="denied",
            ).exists()
        )

    def test_read_only_access_still_works_after_subscription_expiry(self):
        self.subscription.status = "cancelled"
        self.subscription.save(update_fields=["status"])
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.get(f"/api/subscriptions/current/{self.organization.organization_id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class OrganizationOnboardingProfileReviewTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Profile Org",
            slug="profile-org",
            subdomain="profile-org",
            official_email=None,
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active",
        )
        self.other_organization = Organizations.objects.create(
            name="Other Org",
            slug="other-org",
            subdomain="other-org",
            official_email="other@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active",
        )
        self.plan = Plan.objects.create(
            plan="growth",
            amount_monthly="2500.00",
            amount_yearly="25000.00",
            is_active=True,
        )
        OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active",
        )
        OrganizationSubscription.objects.create(
            organization=self.other_organization,
            plan=self.plan,
            status="active",
        )

        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={},
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Unit Admin",
            permissions={},
        )
        self.audience_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Audience Admin",
            permissions={},
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={},
        )
        self.other_super_role = OrganizationRole.objects.create(
            organization=self.other_organization,
            name="Super Admin",
            permissions={},
        )

        self.super_admin = Users.objects.create_user(
            email="profile-super@example.com",
            password="AdminPass123!",
            username="profile.super",
        )
        self.primary_admin = Users.objects.create_user(
            email="profile-primary@example.com",
            password="AdminPass123!",
            username="profile.primary",
            first_name="Primary",
            last_name="Admin",
        )
        self.member_user = Users.objects.create_user(
            email="profile-member@example.com",
            password="MemberPass123!",
            username="profile.member",
        )
        self.outsider = Users.objects.create_user(
            email="profile-outsider@example.com",
            password="MemberPass123!",
            username="profile.outsider",
        )
        self.platform_admin = Users.objects.create_superuser(
            email="profile-platform@example.com",
            password="AdminPass123!",
            username="profile.platform",
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role,
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            membership_status="active",
            membership_type="admin",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            role=self.member_role,
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member_user,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member_user,
            role=self.member_role,
        )

        OrganizationUsers.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            role=self.other_super_role,
        )

    def _profile_url(self, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/profile/"

    def _review_url(self, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/review/"

    def _ensure_profile_complete(self):
        self.organization.official_email = "profile@example.com"
        self.organization.save(update_fields=["official_email", "updated_at"])

    def _mark_onboarding_completed(self):
        request = self.factory.get(
            f"/api/organizations/{self.organization.organization_id}/onboarding/"
        )
        force_authenticate(request, user=self.super_admin)
        OrganizationOnboardingDetailView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        now = timezone.now()
        for step in onboarding.steps.all():
            if step.step_key == "admin_invites":
                step.status = "skipped"
                step.skipped_by = self.super_admin
                step.skipped_at = now
                step.save(update_fields=["status", "skipped_by", "skipped_at", "updated_at"])
            else:
                step.status = "completed"
                step.completed_by = self.super_admin
                step.completed_at = now
                step.save(update_fields=["status", "completed_by", "completed_at", "updated_at"])
        onboarding.status = "completed"
        onboarding.current_step = "launch"
        onboarding.completed_by = self.super_admin
        onboarding.completed_at = now
        onboarding.save(update_fields=["status", "current_step", "completed_by", "completed_at", "updated_at"])

    def test_super_admin_can_update_profile(self):
        request = self.factory.patch(
            self._profile_url(),
            {
                "official_email": "updated-profile@example.com",
                "country": "Ghana",
                "city": "Accra",
                "phone": "+233000000000",
            },
            format="json",
        )
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.organization.refresh_from_db()
        self.assertEqual(self.organization.official_email, "updated-profile@example.com")
        self.assertEqual(self.organization.city, "Accra")

    def test_primary_admin_can_update_profile(self):
        request = self.factory.patch(
            self._profile_url(),
            {
                "official_email": "primary-admin-update@example.com",
                "address": "12 Broad Street",
            },
            format="json",
        )
        force_authenticate(request, user=self.primary_admin)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.organization.refresh_from_db()
        self.assertEqual(self.organization.official_email, "primary-admin-update@example.com")
        self.assertEqual(self.organization.address, "12 Broad Street")

    def test_plain_member_cannot_update_profile(self):
        request = self.factory.patch(
            self._profile_url(),
            {"official_email": "blocked@example.com"},
            format="json",
        )
        force_authenticate(request, user=self.member_user)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cross_tenant_update_rejected(self):
        request = self.factory.patch(
            self._profile_url(),
            {"official_email": "cross-tenant@example.com"},
            format="json",
        )
        force_authenticate(request, user=self.outsider)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_profile_update_creates_tenant_audit_log(self):
        request = self.factory.patch(
            self._profile_url(),
            {"official_email": "audited-profile@example.com"},
            format="json",
        )
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Updated organization onboarding profile",
                result="success",
            ).exists()
        )

    def test_profile_logo_upload_uses_generated_filename_and_public_url(self):
        logo_file = SimpleUploadedFile(
            "Bensonidahosa.jpg",
            b"\xff\xd8\xff\xdbvalid-jpeg-content",
            content_type="image/jpeg",
        )

        media_root = Path.cwd() / "test_media_uploads"
        media_root.mkdir(exist_ok=True)
        try:
            with override_settings(MEDIA_ROOT=str(media_root)):
                request = self.factory.patch(
                    self._profile_url(),
                    {"logo": logo_file},
                    format="multipart",
                )
                force_authenticate(request, user=self.super_admin)
                response = OrganizationOnboardingProfileView.as_view()(
                    request,
                    organization_id=self.organization.organization_id,
                )
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.organization.refresh_from_db()
        self.assertTrue(self.organization.logo.name.startswith("organization_logos/"))
        self.assertNotIn("Bensonidahosa.jpg", self.organization.logo.name)
        self.assertIn("/media/organization_logos/", response.data["logo"])

    def test_profile_logo_upload_rejects_invalid_extension(self):
        logo_file = SimpleUploadedFile(
            "Bensonidahosa.gif",
            b"GIF89a",
            content_type="image/gif",
        )
        request = self.factory.patch(
            self._profile_url(),
            {"logo": logo_file},
            format="multipart",
        )
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("logo", response.data["details"])

    def test_profile_logo_upload_rejects_invalid_image_content(self):
        logo_file = SimpleUploadedFile(
            "Bensonidahosa.jpg",
            b"not-a-real-image",
            content_type="image/jpeg",
        )
        request = self.factory.patch(
            self._profile_url(),
            {"logo": logo_file},
            format="multipart",
        )
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("logo", response.data["details"])

    def test_valid_profile_completes_organization_profile_step(self):
        initial_request = self.factory.get(
            f"/api/organizations/{self.organization.organization_id}/onboarding/"
        )
        force_authenticate(initial_request, user=self.super_admin)
        OrganizationOnboardingDetailView.as_view()(
            initial_request,
            organization_id=self.organization.organization_id,
        )
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(
            onboarding.steps.get(step_key="organization_profile").status,
            "active",
        )

        request = self.factory.patch(
            self._profile_url(),
            {"official_email": "complete-profile@example.com"},
            format="json",
        )
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        onboarding.refresh_from_db()
        self.assertEqual(
            onboarding.steps.get(step_key="organization_profile").status,
            "completed",
        )

    def test_review_endpoint_returns_can_launch_false_when_unit_and_audience_incomplete(self):
        self._ensure_profile_complete()
        request = self.factory.get(self._review_url())
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingReviewView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["can_launch"])

    def test_review_endpoint_includes_blocking_issues(self):
        self._ensure_profile_complete()
        request = self.factory.get(self._review_url())
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingReviewView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        codes = {issue["code"] for issue in response.data["blocking_issues"]}
        self.assertIn("unit_setup_incomplete", codes)
        self.assertIn("audience_setup_incomplete", codes)

    def test_platform_system_admin_can_view_review_read_only(self):
        self._ensure_profile_complete()
        request = self.factory.get(self._review_url())
        force_authenticate(request, user=self.platform_admin)
        response = OrganizationOnboardingReviewView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["organization"]["organization_id"],
            self.organization.organization_id,
        )

    def test_subdomain_cannot_be_changed_after_onboarding_completed(self):
        self._ensure_profile_complete()
        self._mark_onboarding_completed()
        request = self.factory.patch(
            self._profile_url(),
            {"subdomain": "new-completed-subdomain"},
            format="json",
        )
        force_authenticate(request, user=self.super_admin)
        response = OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.organization.refresh_from_db()
        self.assertEqual(self.organization.subdomain, "profile-org")


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class OrganizationOnboardingUnitSetupTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Units Org",
            slug="units-org",
            subdomain="units-org",
            official_email="units@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active",
        )
        self.other_organization = Organizations.objects.create(
            name="Other Units Org",
            slug="other-units-org",
            subdomain="other-units-org",
            official_email="other-units@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active",
        )
        self.user_mgmt_module = Modules.objects.create(
            module_id=9101,
            module_name="User Management",
            description="User management",
            is_active=True,
        )
        self.plan = Plan.objects.create(
            plan="unit-setup-plan",
            amount_monthly="500.00",
            amount_yearly="5000.00",
            max_units_allowed=10,
            max_users_allowed=10,
            is_active=True,
        )
        self.plan.modules.add(self.user_mgmt_module)
        OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active",
        )
        OrganizationSubscription.objects.create(
            organization=self.other_organization,
            plan=self.plan,
            status="active",
        )
        OrganizationModules.objects.create(
            organization=self.organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )
        OrganizationModules.objects.create(
            organization=self.other_organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )

        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={},
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Unit Admin",
            permissions={},
        )
        self.audience_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Audience Admin",
            permissions={},
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={},
        )
        self.other_super_role = OrganizationRole.objects.create(
            organization=self.other_organization,
            name="Super Admin",
            permissions={},
        )

        self.super_admin = Users.objects.create_user(
            email="unit-super@example.com",
            password="AdminPass123!",
            username="unit.super",
        )
        self.primary_admin = Users.objects.create_user(
            email="unit-primary@example.com",
            password="AdminPass123!",
            username="unit.primary",
        )
        self.member_user = Users.objects.create_user(
            email="unit-member@example.com",
            password="MemberPass123!",
            username="unit.member",
        )
        self.unit_admin_user = Users.objects.create_user(
            email="unit-admin@example.com",
            password="AdminPass123!",
            username="unit.admin",
        )
        self.audience_admin_user = Users.objects.create_user(
            email="audience-admin@example.com",
            password="AdminPass123!",
            username="audience.admin",
        )
        self.outsider = Users.objects.create_user(
            email="unit-outsider@example.com",
            password="AdminPass123!",
            username="unit.outsider",
        )
        self.platform_admin = Users.objects.create_superuser(
            email="unit-platform@example.com",
            password="AdminPass123!",
            username="unit.platform",
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role,
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            membership_status="active",
            membership_type="admin",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            role=self.member_role,
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member_user,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member_user,
            role=self.member_role,
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.unit_admin_user,
            membership_status="active",
            membership_type="admin",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.audience_admin_user,
            membership_status="active",
            membership_type="admin",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

        OrganizationUsers.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            role=self.other_super_role,
        )

    def _units_url(self, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/units/"

    def _unit_detail_url(self, unit, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/units/{unit.unit_id}/"

    def _list_units(self, user, organization=None):
        organization = organization or self.organization
        request = self.factory.get(self._units_url(organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingUnitListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _create_unit(self, user, payload, organization=None):
        organization = organization or self.organization
        request = self.factory.post(self._units_url(organization), payload, format="json")
        force_authenticate(request, user=user)
        return OrganizationOnboardingUnitListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _patch_unit(self, user, unit, payload, organization=None):
        organization = organization or self.organization
        request = self.factory.patch(
            self._unit_detail_url(unit, organization),
            payload,
            format="json",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingUnitDetailView.as_view()(
            request,
            organization_id=organization.organization_id,
            unit_id=unit.unit_id,
        )

    def _delete_unit(self, user, unit, organization=None):
        organization = organization or self.organization
        request = self.factory.delete(self._unit_detail_url(unit, organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingUnitDetailView.as_view()(
            request,
            organization_id=organization.organization_id,
            unit_id=unit.unit_id,
        )

    def _seed_scoped_units(self):
        member_unit = Unit.objects.create(
            organization=self.organization,
            name="Member Unit",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        unit_admin_unit = Unit.objects.create(
            organization=self.organization,
            name="Unit Admin Unit",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        audience_unit = Unit.objects.create(
            organization=self.organization,
            name="Audience Unit",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        extra_unit = Unit.objects.create(
            organization=self.organization,
            name="Extra Unit",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )

        member_membership = OrganizationUsers.objects.get(
            organization=self.organization,
            user=self.member_user,
        )
        member_membership.unit = member_unit
        member_membership.save()

        unit_admin_membership = OrganizationUsers.objects.get(
            organization=self.organization,
            user=self.unit_admin_user,
        )
        unit_admin_membership.unit = unit_admin_unit
        unit_admin_membership.save()

        audience_admin_membership = OrganizationUsers.objects.get(
            organization=self.organization,
            user=self.audience_admin_user,
        )
        audience_admin_membership.unit = audience_unit
        audience_admin_membership.save()

        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.unit_admin_user,
            role=self.unit_admin_role,
            unit=unit_admin_unit,
        )
        audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=audience_unit,
            name="Audience One",
            audience_type="team",
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.audience_admin_user,
            role=self.audience_admin_role,
            audience=audience,
        )
        AudienceMember.objects.create(
            audience=audience,
            user=self.audience_admin_user,
            is_active=True,
        )

        return {
            "member_unit": member_unit,
            "unit_admin_unit": unit_admin_unit,
            "audience_unit": audience_unit,
            "extra_unit": extra_unit,
        }

    def test_super_admin_can_create_onboarding_unit(self):
        response = self._create_unit(self.super_admin, {"name": "HQ 2", "type": "Branch"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Unit.objects.filter(organization=self.organization, name="HQ 2").exists())

    def test_primary_admin_can_create_onboarding_unit(self):
        response = self._create_unit(
            self.primary_admin,
            {"name": "Campus 2", "description": "Main campus"},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Unit.objects.filter(organization=self.organization, name="Campus 2").exists())

    def test_plain_member_cannot_create_onboarding_unit(self):
        response = self._create_unit(self.member_user, {"name": "Blocked Unit"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_primary_admin_can_view_all_onboarding_units(self):
        self._seed_scoped_units()
        response = self._list_units(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 4)

    def test_super_admin_can_view_all_onboarding_units(self):
        self._seed_scoped_units()
        response = self._list_units(self.super_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 4)

    def test_unit_admin_can_view_only_assigned_units(self):
        units = self._seed_scoped_units()
        response = self._list_units(self.unit_admin_user)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["unit_id"], units["unit_admin_unit"].unit_id)

    def test_audience_admin_can_view_only_units_for_assigned_audiences(self):
        units = self._seed_scoped_units()
        response = self._list_units(self.audience_admin_user)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["unit_id"], units["audience_unit"].unit_id)

    def test_member_can_view_only_assigned_unit(self):
        units = self._seed_scoped_units()
        response = self._list_units(self.member_user)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["unit_id"], units["member_unit"].unit_id)

    def test_unit_admin_cannot_manage_onboarding_units(self):
        response = self._create_unit(self.unit_admin_user, {"name": "Scoped Creation"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cross_tenant_unit_create_update_archive_rejected(self):
        create_response = self._create_unit(self.outsider, {"name": "Cross Create"})
        self.assertEqual(create_response.status_code, status.HTTP_403_FORBIDDEN)

        unit = Unit.objects.create(
            organization=self.organization,
            name="Tenant Unit",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        update_response = self._patch_unit(self.outsider, unit, {"description": "Nope"})
        archive_response = self._delete_unit(self.outsider, unit)
        self.assertEqual(update_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(archive_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_unit_creation_enforces_plan_unit_limit(self):
        self.plan.max_units_allowed = 2
        self.plan.save(update_fields=["max_units_allowed"])
        Unit.objects.create(
            organization=self.organization,
            name="Unit A",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        Unit.objects.create(
            organization=self.organization,
            name="Unit B",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        response = self._create_unit(self.super_admin, {"name": "Unit C"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "plan_limit_reached")

    def test_unit_creation_creates_tenant_audit_log(self):
        response = self._create_unit(self.super_admin, {"name": "Audited Unit"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Created onboarding unit 'Audited Unit'",
                result="success",
            ).exists()
        )

    def test_unit_creation_completes_unit_setup(self):
        request = self.factory.get(f"/api/organizations/{self.organization.organization_id}/onboarding/")
        force_authenticate(request, user=self.super_admin)
        OrganizationOnboardingDetailView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(onboarding.steps.get(step_key="unit_setup").status, "active")

        response = self._create_unit(self.super_admin, {"name": "First Unit"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        onboarding.refresh_from_db()
        self.assertEqual(onboarding.steps.get(step_key="unit_setup").status, "completed")

    def test_archiving_last_active_unit_before_launch_is_blocked(self):
        unit = Unit.objects.create(
            organization=self.organization,
            name="Only Unit",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        response = self._delete_unit(self.super_admin, unit)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        unit.refresh_from_db()
        self.assertFalse(unit.is_archived)

    def test_updating_unit_creates_tenant_audit_log(self):
        unit = Unit.objects.create(
            organization=self.organization,
            name="Update Me",
            created_by=self.super_admin,
            updated_by=self.super_admin,
        )
        response = self._patch_unit(
            self.super_admin,
            unit,
            {"description": "Updated description", "city": "Ibadan"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Updated onboarding unit 'Update Me'",
                result="success",
            ).exists()
        )

    def test_platform_system_admin_can_view_onboarding_units_read_only(self):
        self._seed_scoped_units()
        response = self._list_units(self.platform_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 4)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class OrganizationOnboardingAdminInvitesTests(APITestCase):
    def setUp(self):
        email_patch = patch('api.services.invitation_service.send_html_email', return_value=True)
        self.email_sender = email_patch.start()
        self.addCleanup(email_patch.stop)
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Invites Org",
            slug="invites-org",
            subdomain="invites-org",
            official_email="invites@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active",
        )
        self.other_organization = Organizations.objects.create(
            name="Other Invites Org",
            slug="other-invites-org",
            subdomain="other-invites-org",
            official_email="other-invites@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active",
        )
        self.user_mgmt_module = Modules.objects.create(
            module_id=9201,
            module_name="User Management",
            description="User management",
            is_active=True,
        )
        self.plan = Plan.objects.create(
            plan="admin-invites-plan",
            amount_monthly="700.00",
            amount_yearly="7000.00",
            max_units_allowed=10,
            max_users_allowed=50,
            is_active=True,
        )
        self.plan.modules.add(self.user_mgmt_module)
        OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active",
        )
        OrganizationSubscription.objects.create(
            organization=self.other_organization,
            plan=self.plan,
            status="active",
        )
        OrganizationModules.objects.create(
            organization=self.organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )
        OrganizationModules.objects.create(
            organization=self.other_organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )

        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={},
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Unit Admin",
            permissions={},
        )
        self.audience_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Audience Admin",
            permissions={},
        )
        self.read_only_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Read-Only Admin",
            permissions={},
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={},
        )
        self.other_super_role = OrganizationRole.objects.create(
            organization=self.other_organization,
            name="Super Admin",
            permissions={},
        )

        self.primary_admin = Users.objects.create_user(
            email="primary-invites@example.com",
            password="AdminPass123!",
            username="primary.invites",
        )
        self.super_admin = Users.objects.create_user(
            email="super-invites@example.com",
            password="AdminPass123!",
            username="super.invites",
        )
        self.unit_admin = Users.objects.create_user(
            email="unit-invites@example.com",
            password="AdminPass123!",
            username="unit.invites",
        )
        self.audience_admin = Users.objects.create_user(
            email="audience-invites@example.com",
            password="AdminPass123!",
            username="audience.invites",
        )
        self.member_user = Users.objects.create_user(
            email="member-invites@example.com",
            password="MemberPass123!",
            username="member.invites",
        )
        self.outsider = Users.objects.create_user(
            email="outsider-invites@example.com",
            password="AdminPass123!",
            username="outsider.invites",
        )
        self.platform_admin = Users.objects.create_superuser(
            email="platform-invites@example.com",
            password="AdminPass123!",
            username="platform.invites",
        )

        self.unit_one = Unit.objects.create(
            organization=self.organization,
            name="Invite Unit One",
            created_by=self.primary_admin,
            updated_by=self.primary_admin,
        )
        self.unit_two = Unit.objects.create(
            organization=self.organization,
            name="Invite Unit Two",
            created_by=self.primary_admin,
            updated_by=self.primary_admin,
        )
        self.audience_one = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit_one,
            name="Invite Audience One",
            audience_type="team",
        )
        self.other_unit = Unit.objects.create(
            organization=self.other_organization,
            name="Other Invite Unit",
            created_by=self.outsider,
            updated_by=self.outsider,
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            membership_status="active",
            membership_type="admin",
            unit=self.unit_one,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.audience_admin,
            membership_status="active",
            membership_type="admin",
            unit=self.unit_one,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member_user,
            membership_status="active",
            membership_type="member",
            unit=self.unit_two,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            role=self.member_role,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            role=self.unit_admin_role,
            unit=self.unit_one,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.audience_admin,
            role=self.audience_admin_role,
            audience=self.audience_one,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member_user,
            role=self.member_role,
        )
        OrganizationUserRole.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            role=self.other_super_role,
        )

    def _list_url(self, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/admin-invites/"

    def _detail_url(self, invite_id, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/admin-invites/{invite_id}/"

    def test_delivery_failure_can_be_resent_without_duplicate(self):
        self.email_sender.return_value = False
        response = self._create_invite(self.super_admin, {
            'invited_email': 'retry@example.com',
            'invited_role_id': self.super_admin_role.id,
        })
        self.assertEqual(response.status_code, 502)
        invitation = Invitations.objects.get(pk=response.data['details']['invite_id'])
        self.assertEqual(invitation.delivery_status, 'failed')
        token = invitation.token

        self.email_sender.return_value = True
        request = self.factory.post(self._detail_url(invitation.pk) + 'resend/', {}, format='json')
        force_authenticate(request, user=self.super_admin)
        resent = OrganizationOnboardingAdminInviteDetailView.as_view()(
            request, organization_id=self.organization.pk, invite_id=invitation.pk,
        )
        self.assertEqual(resent.status_code, 200)
        invitation.refresh_from_db()
        self.assertEqual(invitation.delivery_status, 'sent')
        self.assertNotEqual(invitation.token, token)
        self.assertEqual(Invitations.objects.filter(invited_email='retry@example.com').count(), 1)
        self.assertIn(invitation.token, self.email_sender.call_args.args[3])

    def _roles_url(self, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/admin-invite-roles/"

    def _skip_url(self, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/admin-invites/skip/"

    def _list_invites(self, user, organization=None):
        organization = organization or self.organization
        request = self.factory.get(self._list_url(organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingAdminInviteListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _create_invite(self, user, payload, organization=None):
        organization = organization or self.organization
        request = self.factory.post(self._list_url(organization), payload, format="json")
        force_authenticate(request, user=user)
        return OrganizationOnboardingAdminInviteListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _list_invite_roles(self, user, organization=None):
        organization = organization or self.organization
        request = self.factory.get(self._roles_url(organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingAdminInviteRoleListView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _revoke_invite(self, user, invite_id, organization=None):
        organization = organization or self.organization
        request = self.factory.delete(self._detail_url(invite_id, organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingAdminInviteDetailView.as_view()(
            request,
            organization_id=organization.organization_id,
            invite_id=invite_id,
        )

    def _skip_invites(self, user, payload=None):
        request = self.factory.post(self._skip_url(), payload or {}, format="json")
        force_authenticate(request, user=user)
        return OrganizationOnboardingAdminInviteSkipView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )

    def _users_request(self, method, path, action, user=None, pk=None, data=None):
        from api.views.user_view import UserViewSet
        request = getattr(self.factory, method)(path, data or {}, format="json",
            HTTP_HOST=f"{self.organization.subdomain}.example.com")
        force_authenticate(request, user=user or self.super_admin)
        return UserViewSet.as_view({method: action})(request, **({"pk": pk} if pk else {}))

    def test_onboarding_invite_directory_lifecycle(self):
        from api.services.invitation_service import accept_invitation
        response = self._create_invite(self.super_admin, {
            "invited_email": "directory-admin@example.com",
            "invited_role_id": self.unit_admin_role.pk,
            "invited_unit_id": self.unit_one.pk,
        })
        self.assertEqual(response.status_code, 201, response.data)
        invite = Invitations.objects.get(pk=response.data["invite_id"])
        membership = invite.provisioned_membership
        self.assertIsNotNone(membership)
        self.assertFalse(membership.is_active)
        self.assertFalse(OrganizationUserRole.objects.filter(organization=self.organization, user=membership.user).exists())
        result = self._users_request("get", "/api/users/?search=directory-admin&role=unit_admin", "list")
        self.assertEqual(result.status_code, 200, result.data)
        row = result.data["results"][0]
        self.assertEqual(row["id"], membership.user_id)
        self.assertEqual(row["role"], "unit_admin")
        self.assertEqual(row["unit"]["id"], self.unit_one.pk)
        self.assertEqual(row["access_status"], "pending_setup")
        self.assertFalse(row["login_enabled"])
        self.assertIsNone(row["full_name"])
        overview = self._users_request("get", "/api/users/overview/?search=directory-admin", "overview")
        self.assertEqual(overview.data["pending_access"], 1)
        self.assertEqual(overview.data["active_users"], 0)
        old_token = invite.token
        revoked = self._users_request("post", f"/api/users/{membership.user_id}/revoke-invitation/",
                                      "revoke_invitation", pk=membership.user_id)
        self.assertEqual(revoked.status_code, 200, revoked.data)
        self.assertEqual(revoked.data["access_status"], "invitation_revoked")
        self.assertEqual(accept_invitation(old_token, {})[1], 400)
        resent = self._users_request("post", f"/api/users/{membership.user_id}/resend-invitation/",
                                     "resend_invitation", pk=membership.user_id)
        self.assertEqual(resent.status_code, 200, resent.data)
        fresh = membership.access_invitations.get(status="pending")
        self.assertNotEqual(fresh.token, old_token)
        self.assertEqual(fresh.invited_role_id, self.unit_admin_role.pk)
        result, code = accept_invitation(fresh.token, {"password": "SafePass123!2026",
            "password_confirm": "SafePass123!2026", "first_name": "Known", "last_name": "Admin"})
        self.assertEqual(code, 200, result)
        membership.refresh_from_db()
        self.assertEqual(membership.access_status, "active")
        self.assertTrue(membership.is_active)
        self.assertEqual(membership.display_name, "Known Admin")
        self.assertEqual(OrganizationUsers.objects.filter(organization=self.organization, user=membership.user).count(), 1)
        self.assertEqual(OrganizationUserRole.objects.filter(organization=self.organization, user=membership.user,
                         role=self.unit_admin_role, unit=self.unit_one).count(), 1)

    def test_revoking_linked_legacy_invite_does_not_disable_active_membership(self):
        from api.services.invitation_service import accept_invitation
        membership = OrganizationUsers.objects.get(organization=self.organization, user=self.super_admin)
        invitation = Invitations.objects.create(
            organization=self.organization, invited_by=self.primary_admin,
            invited_email=self.super_admin.email, invited_role=self.super_admin_role,
            provisioned_membership=membership, token="legacy-active-token",
            expires_at=timezone.now() + timedelta(days=1),
        )
        response = self._revoke_invite(self.primary_admin, invitation.pk)
        self.assertEqual(response.status_code, 200, response.data)
        membership.refresh_from_db()
        self.assertEqual(membership.access_status, "active")
        self.assertTrue(membership.is_active)
        self.assertEqual(accept_invitation(invitation.token, {})[1], 400)
        self.assertTrue(OrganizationUserRole.objects.filter(organization=self.organization,
            user=self.super_admin, role=self.super_admin_role).exists())

    def test_onboarding_invite_expiry_and_dashboard_duplicate(self):
        response = self._create_invite(self.super_admin, {
            "invited_email": "shared-flow@example.com",
            "invited_role_id": self.unit_admin_role.pk,
            "invited_unit_id": self.unit_one.pk,
        })
        self.assertEqual(response.status_code, 201, response.data)
        invite = Invitations.objects.get(pk=response.data["invite_id"])
        membership = invite.provisioned_membership
        created = self._users_request("post", "/api/users/", "create", data={
            "email": invite.invited_email, "full_name": "Directory Name", "matric_or_staff_id": "SHARED-1",
            "role": "unit_admin", "unit_id": self.unit_one.pk,
        })
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["id"], membership.user_id)
        self.assertEqual(membership.access_invitations.count(), 1)
        self.assertEqual(OrganizationUsers.objects.filter(organization=self.organization, user=membership.user).count(), 1)
        Invitations.objects.filter(pk=invite.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        result = self._users_request("get", "/api/users/?access_status=invitation_expired&search=shared-flow", "list")
        self.assertEqual(result.data["count"], 1)
        self.assertEqual(result.data["results"][0]["invitation"]["status"], "expired")
        self.assertFalse(result.data["results"][0]["login_enabled"])

    def test_reconcile_legacy_invites_is_dry_run_and_idempotent(self):
        from io import StringIO
        invite = Invitations.objects.create(
            organization=self.organization, invited_by=self.super_admin,
            invited_email="legacy-admin@example.com", invited_role=self.unit_admin_role,
            invited_unit=self.unit_one, token="legacy-reconciliation-token",
            expires_at=timezone.now() + timedelta(days=3),
        )
        original_timestamp = invite.updated_at
        stream = StringIO()
        call_command("reconcile_invitations", "--dry-run", stdout=stream)
        invite.refresh_from_db()
        self.assertIsNone(invite.provisioned_membership_id)
        self.assertFalse(Users.objects.filter(email=invite.invited_email).exists())
        call_command("reconcile_invitations", "--apply", stdout=stream)
        invite.refresh_from_db()
        membership_id = invite.provisioned_membership_id
        self.assertIsNotNone(membership_id)
        self.assertEqual(invite.token, "legacy-reconciliation-token")
        self.assertEqual(invite.updated_at, original_timestamp)
        self.assertEqual(invite.provisioned_membership.membership_status, "pending")
        call_command("reconcile_invitations", "--apply", stdout=stream)
        invite.refresh_from_db()
        self.assertEqual(invite.provisioned_membership_id, membership_id)
        self.assertEqual(Users.objects.filter(email=invite.invited_email).count(), 1)

    def test_existing_account_onboarding_invite_preserves_identity(self):
        from api.services.invitation_service import accept_invitation
        existing = Users.objects.create_user(email="existing-invite@example.com",
            username="existing-invite", password="ExistingPass123!", first_name="Known")
        OrganizationUsers.objects.create(organization=self.other_organization, user=existing)
        original_hash = existing.password
        response = self._create_invite(self.super_admin, {
            "invited_email": existing.email, "invited_role_id": self.unit_admin_role.pk,
            "invited_unit_id": self.unit_one.pk,
        })
        self.assertEqual(response.status_code, 201, response.data)
        invite = Invitations.objects.get(pk=response.data["invite_id"])
        self.assertEqual(invite.provisioned_membership.user_id, existing.pk)
        self.assertEqual(invite.provisioned_membership.access_status, "pending_invitation")
        self.assertEqual(accept_invitation(invite.token, {})[1], 200)
        existing.refresh_from_db()
        self.assertEqual(existing.password, original_hash)
        self.assertEqual(existing.first_name, "Known")
        self.assertEqual(OrganizationUsers.objects.get(organization=self.other_organization, user=existing).access_status, "active")

    def test_super_admin_can_create_admin_invite(self):
        response = self._create_invite(
            self.super_admin,
            {
                "invited_email": "new-super-admin@example.com",
                "invited_role_id": self.super_admin_role.id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            Invitations.objects.filter(
                organization=self.organization,
                invited_email="new-super-admin@example.com",
            ).exists()
        )

    def test_primary_admin_can_create_admin_invite(self):
        response = self._create_invite(
            self.primary_admin,
            {
                "invited_email": "readonly-admin@example.com",
                "invited_role_id": self.read_only_role.id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_unit_admin_can_invite_audience_admin_only_inside_own_unit(self):
        response = self._create_invite(
            self.unit_admin,
            {
                "invited_email": "scoped-audience@example.com",
                "invited_role_id": self.audience_admin_role.id,
                "invited_unit_id": self.unit_one.unit_id,
                "invited_audience_id": self.audience_one.audience_id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_unit_admin_cannot_invite_super_admin(self):
        response = self._create_invite(
            self.unit_admin,
            {
                "invited_email": "blocked-super@example.com",
                "invited_role_id": self.super_admin_role.id,
                "invited_unit_id": self.unit_one.unit_id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_audience_admin_cannot_invite_unit_admin(self):
        response = self._create_invite(
            self.audience_admin,
            {
                "invited_email": "blocked-unit-admin@example.com",
                "invited_role_id": self.unit_admin_role.id,
                "invited_unit_id": self.unit_one.unit_id,
                "invited_audience_id": self.audience_one.audience_id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_member_cannot_invite(self):
        response = self._create_invite(
            self.member_user,
            {
                "invited_email": "blocked-member@example.com",
                "invited_role_id": self.member_role.id,
                "invited_unit_id": self.unit_two.unit_id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_duplicate_pending_admin_invite_rejected(self):
        payload = {
            "invited_email": "duplicate-admin@example.com",
            "invited_role_id": self.read_only_role.id,
        }
        first = self._create_invite(self.super_admin, payload)
        second = self._create_invite(self.super_admin, payload)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_member_invite_does_not_complete_admin_invites_step(self):
        response = self._create_invite(
            self.super_admin,
            {
                "invited_email": "step-admin@example.com",
                "invited_role_id": self.member_role.id,
                "invited_unit_id": self.unit_one.unit_id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertNotEqual(
            onboarding.steps.get(step_key="admin_invites").status,
            "completed",
        )

    def test_admin_invite_creation_completes_admin_invites_step(self):
        response = self._create_invite(
            self.super_admin,
            {
                "invited_email": "step-readonly-admin@example.com",
                "invited_role_id": self.read_only_role.id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(
            onboarding.steps.get(step_key="admin_invites").status,
            "completed",
        )

    def test_skip_admin_invites_completes_step(self):
        response = self._skip_invites(
            self.primary_admin,
            {"reason": "No additional admins needed for MVP."},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(
            onboarding.steps.get(step_key="admin_invites").status,
            "skipped",
        )

    def test_revoking_all_invites_does_not_undo_explicit_skip(self):
        skip_response = self._skip_invites(self.primary_admin, {"reason": "Skipped"})
        self.assertEqual(skip_response.status_code, status.HTTP_200_OK)
        create_response = self._create_invite(
            self.super_admin,
            {
                "invited_email": "revoked-after-skip@example.com",
                "invited_role_id": self.member_role.id,
                "invited_unit_id": self.unit_one.unit_id,
            },
        )
        self.assertEqual(create_response.status_code, status.HTTP_201_CREATED)
        revoke_response = self._revoke_invite(self.super_admin, create_response.data["invite_id"])
        self.assertEqual(revoke_response.status_code, status.HTTP_200_OK)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(
            onboarding.steps.get(step_key="admin_invites").status,
            "skipped",
        )

    def test_cross_tenant_invite_rejected(self):
        response = self._create_invite(
            self.outsider,
            {
                "invited_email": "cross-tenant@example.com",
                "invited_role_id": self.other_super_role.id,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_platform_system_admin_can_view_read_only_but_cannot_create_or_revoke(self):
        invite_response = self._create_invite(
            self.super_admin,
            {
                "invited_email": "visible-platform@example.com",
                "invited_role_id": self.member_role.id,
                "invited_unit_id": self.unit_one.unit_id,
            },
        )
        self.assertEqual(invite_response.status_code, status.HTTP_201_CREATED)

        list_response = self._list_invites(self.platform_admin)
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(list_response.data["count"], 1)

        create_response = self._create_invite(
            self.platform_admin,
            {
                "invited_email": "blocked-platform-create@example.com",
                "invited_role_id": self.member_role.id,
                "invited_unit_id": self.unit_one.unit_id,
            },
        )
        self.assertEqual(create_response.status_code, status.HTTP_403_FORBIDDEN)

        revoke_response = self._revoke_invite(
            self.platform_admin,
            invite_response.data["invite_id"],
        )
        self.assertEqual(revoke_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_member_cannot_view_admin_invite_list(self):
        response = self._list_invites(self.member_user)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_super_admin_can_view_admin_invite_roles(self):
        response = self._list_invite_roles(self.super_admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 5)
        self.assertEqual(
            [item["name"] for item in response.data["results"]],
            [
                "Super Admin",
                "Unit Admin",
                "Audience Admin",
                "Read-Only Admin",
                "Member",
            ],
        )
        role_map = {item["name"]: item["role_id"] for item in response.data["results"]}
        self.assertEqual(role_map["Super Admin"], self.super_admin_role.id)
        self.assertEqual(role_map["Unit Admin"], self.unit_admin_role.id)
        self.assertEqual(role_map["Audience Admin"], self.audience_admin_role.id)

    def test_platform_system_admin_can_view_admin_invite_roles_read_only(self):
        response = self._list_invite_roles(self.platform_admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 5)

    def test_member_cannot_view_admin_invite_roles(self):
        response = self._list_invite_roles(self.member_user)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class OrganizationOnboardingAudienceSetupTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Audience Org",
            slug="audience-org",
            subdomain="audience-org",
            official_email="audience@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active",
        )
        self.other_organization = Organizations.objects.create(
            name="Other Audience Org",
            slug="other-audience-org",
            subdomain="other-audience-org",
            official_email="other-audience@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active",
        )
        self.user_mgmt_module = Modules.objects.create(
            module_id=9301,
            module_name="User Management",
            description="User management",
            is_active=True,
        )
        self.plan = Plan.objects.create(
            plan="audience-setup-plan",
            amount_monthly="900.00",
            amount_yearly="9000.00",
            max_units_allowed=10,
            max_users_allowed=50,
            is_active=True,
        )
        self.plan.modules.add(self.user_mgmt_module)
        self.subscription = OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active",
        )
        OrganizationSubscription.objects.create(
            organization=self.other_organization,
            plan=self.plan,
            status="active",
        )
        self.org_module = OrganizationModules.objects.create(
            organization=self.organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )
        OrganizationModules.objects.create(
            organization=self.other_organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )

        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={},
        )
        self.unit_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Unit Admin",
            permissions={},
        )
        self.audience_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Audience Admin",
            permissions={},
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={},
        )
        self.other_super_role = OrganizationRole.objects.create(
            organization=self.other_organization,
            name="Super Admin",
            permissions={},
        )

        self.primary_admin = Users.objects.create_user(
            email="primary-audience@example.com",
            password="AdminPass123!",
            username="primary.audience",
        )
        self.super_admin = Users.objects.create_user(
            email="super-audience@example.com",
            password="AdminPass123!",
            username="super.audience",
        )
        self.unit_admin = Users.objects.create_user(
            email="unit-audience@example.com",
            password="AdminPass123!",
            username="unit.audience",
        )
        self.audience_admin = Users.objects.create_user(
            email="audience-admin@example.com",
            password="AdminPass123!",
            username="audadmin.audience",
        )
        self.member_user = Users.objects.create_user(
            email="member-audience@example.com",
            password="MemberPass123!",
            username="member.audience",
        )
        self.extra_admin = Users.objects.create_user(
            email="extra-audience-admin@example.com",
            password="AdminPass123!",
            username="extra.audience.admin",
        )
        self.outsider = Users.objects.create_user(
            email="outsider-audience@example.com",
            password="AdminPass123!",
            username="outsider.audience",
        )
        self.platform_admin = Users.objects.create_superuser(
            email="platform-audience@example.com",
            password="AdminPass123!",
            username="platform.audience",
        )

        self.unit_one = Unit.objects.create(
            organization=self.organization,
            name="Audience Unit One",
            created_by=self.primary_admin,
            updated_by=self.primary_admin,
        )
        self.unit_two = Unit.objects.create(
            organization=self.organization,
            name="Audience Unit Two",
            created_by=self.primary_admin,
            updated_by=self.primary_admin,
        )
        self.other_unit = Unit.objects.create(
            organization=self.other_organization,
            name="Other Audience Unit",
            created_by=self.outsider,
            updated_by=self.outsider,
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            membership_status="active",
            membership_type="admin",
            unit=self.unit_one,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.audience_admin,
            membership_status="active",
            membership_type="admin",
            unit=self.unit_one,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member_user,
            membership_status="active",
            membership_type="member",
            unit=self.unit_one,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.extra_admin,
            membership_status="active",
            membership_type="admin",
            unit=self.unit_one,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            role=self.member_role,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.unit_admin,
            role=self.unit_admin_role,
            unit=self.unit_one,
        )
        self.existing_audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit_one,
            name="Existing Audience",
            audience_type="team",
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.audience_admin,
            role=self.audience_admin_role,
            audience=self.existing_audience,
            unit=self.unit_one,
        )
        AudienceMember.objects.create(
            audience=self.existing_audience,
            user=self.member_user,
            is_active=True,
        )
        OrganizationUserRole.objects.create(
            organization=self.other_organization,
            user=self.outsider,
            role=self.other_super_role,
        )

    def _list_url(self, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/audiences/"

    def _detail_url(self, audience, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/audiences/{audience.audience_id}/"

    def _members_url(self, audience, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/audiences/{audience.audience_id}/members/"

    def _members_import_url(self, audience, organization=None):
        organization = organization or self.organization
        return f"/api/organizations/{organization.organization_id}/onboarding/audiences/{audience.audience_id}/members/import/"

    def _list_audiences(self, user, organization=None):
        organization = organization or self.organization
        request = self.factory.get(self._list_url(organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _create_audience(self, user, payload, organization=None):
        organization = organization or self.organization
        request = self.factory.post(self._list_url(organization), payload, format="json")
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _patch_audience(self, user, audience, payload, organization=None):
        organization = organization or self.organization
        request = self.factory.patch(self._detail_url(audience, organization), payload, format="json")
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceDetailView.as_view()(
            request,
            organization_id=organization.organization_id,
            audience_id=audience.audience_id,
        )

    def _delete_audience(self, user, audience, organization=None):
        organization = organization or self.organization
        request = self.factory.delete(self._detail_url(audience, organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceDetailView.as_view()(
            request,
            organization_id=organization.organization_id,
            audience_id=audience.audience_id,
        )

    def _list_audience_members(self, user, audience, organization=None):
        organization = organization or self.organization
        request = self.factory.get(self._members_url(audience, organization))
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceMembersView.as_view()(
            request,
            organization_id=organization.organization_id,
            audience_id=audience.audience_id,
        )

    def _add_audience_members(self, user, audience, payload, organization=None):
        organization = organization or self.organization
        request = self.factory.post(self._members_url(audience, organization), payload, format="json")
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceMembersView.as_view()(
            request,
            organization_id=organization.organization_id,
            audience_id=audience.audience_id,
        )

    def _import_audience_members(self, user, audience, uploaded_file, organization=None):
        organization = organization or self.organization
        request = self.factory.post(
            self._members_import_url(audience, organization),
            {"file": uploaded_file},
            format="multipart",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceMembersImportView.as_view()(
            request,
            organization_id=organization.organization_id,
            audience_id=audience.audience_id,
        )

    def test_super_admin_can_create_onboarding_audience(self):
        response = self._create_audience(
            self.super_admin,
            {"name": "New Audience", "audience_type": "team", "unit_id": self.unit_two.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_primary_admin_can_create_onboarding_audience(self):
        response = self._create_audience(
            self.primary_admin,
            {"name": "Primary Audience", "audience_type": "service_group", "unit_id": self.unit_two.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_every_active_canonical_audience_type_can_be_created(self):
        canonical_codes = {
            "class", "department", "team", "service_group",
            "event_group", "cohort", "unit_group", "other",
        }
        reference_codes = set(
            ReferenceItem.objects.filter(
                category__code="audience_type",
                category__is_active=True,
                is_active=True,
            ).values_list("code", flat=True)
        )
        self.assertEqual(reference_codes, canonical_codes)

        for index, audience_type in enumerate(sorted(canonical_codes)):
            with self.subTest(audience_type=audience_type):
                response = self._create_audience(
                    self.super_admin,
                    {
                        "name": f"Canonical Audience {index}",
                        "audience_type": audience_type,
                        "unit_id": self.unit_two.unit_id,
                    },
                )
                self.assertEqual(response.status_code, status.HTTP_201_CREATED)
                self.assertEqual(response.data["audience_type"], audience_type)

    def test_unsupported_and_inactive_audience_types_are_rejected(self):
        unsupported = self._create_audience(
            self.super_admin,
            {"name": "Unsupported", "audience_type": "service", "unit_id": self.unit_two.unit_id},
        )
        self.assertEqual(unsupported.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("audience_type", unsupported.data)

        inactive_item = ReferenceItem.objects.get(
            category__code="audience_type",
            code="cohort",
        )
        inactive_item.is_active = False
        inactive_item.save(update_fields=["is_active"])
        inactive = self._create_audience(
            self.super_admin,
            {"name": "Inactive", "audience_type": "cohort", "unit_id": self.unit_two.unit_id},
        )
        self.assertEqual(inactive.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("audience_type", inactive.data)

    def test_patch_can_change_audience_to_an_active_reference_type(self):
        response = self._patch_audience(
            self.super_admin,
            self.existing_audience,
            {"audience_type": "event_group"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.existing_audience.refresh_from_db()
        self.assertEqual(self.existing_audience.audience_type, "event_group")

    def test_unit_admin_can_create_audience_only_in_own_unit(self):
        allowed = self._create_audience(
            self.unit_admin,
            {"name": "Unit Scoped Audience", "audience_type": "team", "unit_id": self.unit_one.unit_id},
        )
        blocked = self._create_audience(
            self.unit_admin,
            {"name": "Blocked Other Unit Audience", "audience_type": "team", "unit_id": self.unit_two.unit_id},
        )
        self.assertEqual(allowed.status_code, status.HTTP_201_CREATED)
        self.assertEqual(blocked.status_code, status.HTTP_403_FORBIDDEN)

    def test_audience_admin_cannot_create_audience_in_mvp(self):
        response = self._create_audience(
            self.audience_admin,
            {"name": "Audience Admin Blocked", "audience_type": "team", "unit_id": self.unit_one.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_member_cannot_create_audience(self):
        response = self._create_audience(
            self.member_user,
            {"name": "Member Blocked Audience", "audience_type": "team", "unit_id": self.unit_one.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cross_tenant_unit_rejected(self):
        response = self._create_audience(
            self.super_admin,
            {"name": "Cross Tenant Audience", "audience_type": "team", "unit_id": self.other_unit.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_audience_creation_enforces_module_subscription_rules(self):
        self.subscription.status = "cancelled"
        self.subscription.save(update_fields=["status"])
        response = self._create_audience(
            self.super_admin,
            {"name": "Subscription Blocked Audience", "audience_type": "team", "unit_id": self.unit_one.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_audience_creation_creates_tenant_audit_log(self):
        response = self._create_audience(
            self.super_admin,
            {"name": "Audited Audience", "audience_type": "team", "unit_id": self.unit_two.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Created onboarding audience 'Audited Audience'",
                result="success",
            ).exists()
        )

    def test_audience_creation_completes_audience_setup(self):
        self.existing_audience.is_archived = True
        self.existing_audience.is_active = False
        self.existing_audience.save()
        request = self.factory.get(f"/api/organizations/{self.organization.organization_id}/onboarding/")
        force_authenticate(request, user=self.super_admin)
        OrganizationOnboardingDetailView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertNotEqual(onboarding.steps.get(step_key="audience_setup").status, "completed")

        response = self._create_audience(
            self.super_admin,
            {"name": "First Active Audience", "audience_type": "team", "unit_id": self.unit_one.unit_id},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        onboarding.refresh_from_db()
        self.assertEqual(onboarding.steps.get(step_key="audience_setup").status, "completed")

    def test_assigned_admin_gets_audience_admin_role(self):
        response = self._create_audience(
            self.super_admin,
            {
                "name": "Assigned Admin Audience",
                "audience_type": "team",
                "unit_id": self.unit_one.unit_id,
                "assigned_admin_ids": [self.extra_admin.user_id],
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        audience = OrganizationAudience.objects.get(name="Assigned Admin Audience")
        self.assertTrue(
            OrganizationUserRole.objects.filter(
                organization=self.organization,
                user=self.extra_admin,
                role=self.audience_admin_role,
                audience=audience,
            ).exists()
        )

    def test_updating_audience_creates_tenant_audit_log(self):
        response = self._patch_audience(
            self.super_admin,
            self.existing_audience,
            {"description": "Updated description", "expected_member_count": 20},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Updated onboarding audience 'Existing Audience'",
                result="success",
            ).exists()
        )

    def test_archiving_last_active_audience_before_launch_is_blocked(self):
        response = self._delete_audience(self.super_admin, self.existing_audience)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.existing_audience.refresh_from_db()
        self.assertFalse(self.existing_audience.is_archived)

    def test_platform_system_admin_can_view_read_only(self):
        response = self._list_audiences(self.platform_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_super_admin_can_add_onboarding_audience_members_manually(self):
        response = self._add_audience_members(
            self.super_admin,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": "John",
                        "last_name": "Doe",
                        "email": "john.doe@example.com",
                        "identifier": "BIU-001",
                    }
                ]
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["added_to_audience"], 1)
        created_user = Users.objects.get(email="john.doe@example.com")
        self.assertTrue(
            OrganizationUsers.objects.filter(
                organization=self.organization,
                user=created_user,
                membership_status="active",
                is_active=True,
            ).exists()
        )
        self.assertTrue(
            AudienceMember.objects.filter(
                audience=self.existing_audience,
                user=created_user,
                is_active=True,
            ).exists()
        )
        self.assertTrue(
            OrganizationUserIdentifier.objects.filter(
                organization=self.organization,
                user=created_user,
                identifier_type="custom",
                identifier_value="BIU-001",
                is_primary=True,
                is_active=True,
            ).exists()
        )

    def test_member_cannot_add_onboarding_audience_members(self):
        response = self._add_audience_members(
            self.member_user,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": "Blocked",
                        "last_name": "Member",
                        "email": "blocked.member@example.com",
                    }
                ]
            },
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_onboarding_audience_member_import_supports_csv(self):
        upload = SimpleUploadedFile(
            "audience-members.csv",
            b"first_name,last_name,email,identifier\nJane,Doe,jane.doe@example.com,BIU-002\n",
            content_type="text/csv",
        )
        response = self._import_audience_members(
            self.super_admin,
            self.existing_audience,
            upload,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["format"], "csv")
        self.assertEqual(response.data["added_to_audience"], 1)
        self.assertTrue(
            AudienceMember.objects.filter(
                audience=self.existing_audience,
                user__email="jane.doe@example.com",
                is_active=True,
            ).exists()
        )
        self.assertTrue(
            OrganizationUserIdentifier.objects.filter(
                organization=self.organization,
                user__email="jane.doe@example.com",
                identifier_value="BIU-002",
                is_active=True,
            ).exists()
        )

    def test_import_skips_duplicate_identifier_in_same_org(self):
        self._add_audience_members(
            self.super_admin,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": "Existing",
                        "last_name": "Identifier",
                        "email": "existing.identifier@example.com",
                        "identifier": "BIU-007",
                    }
                ]
            },
        )
        upload = SimpleUploadedFile(
            "duplicate-identifiers.csv",
            b"first_name,last_name,email,identifier\nDuplicate,User,duplicate.identifier@example.com,BIU-007\n",
            content_type="text/csv",
        )
        response = self._import_audience_members(
            self.super_admin,
            self.existing_audience,
            upload,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["added_to_audience"], 0)
        self.assertTrue(response.data["errors"])
        self.assertEqual(
            response.data["errors"][0]["error"],
            "Identifier already exists in this organization.",
        )

    def test_duplicate_identifier_in_same_org_is_rejected(self):
        response = self._add_audience_members(
            self.super_admin,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": "First",
                        "last_name": "User",
                        "email": "first.identifier@example.com",
                        "identifier": "BIU-003",
                    }
                ]
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        duplicate_response = self._add_audience_members(
            self.super_admin,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": "Second",
                        "last_name": "User",
                        "email": "second.identifier@example.com",
                        "identifier": "BIU-003",
                    }
                ]
            },
        )
        self.assertEqual(duplicate_response.status_code, status.HTTP_200_OK)
        self.assertEqual(duplicate_response.data["added_to_audience"], 0)
        self.assertTrue(duplicate_response.data["errors"])
        self.assertEqual(
            duplicate_response.data["errors"][0]["error"],
            "Identifier already exists in this organization.",
        )

    def test_same_identifier_in_different_org_is_allowed(self):
        other_audience = OrganizationAudience.objects.create(
            organization=self.other_organization,
            unit=self.other_unit,
            name="Other Audience",
            audience_type="team",
        )
        response = self._add_audience_members(
            self.super_admin,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": "OrgOne",
                        "last_name": "User",
                        "email": "org.one.identifier@example.com",
                        "identifier": "BIU-004",
                    }
                ]
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        other_request = self.factory.post(
            self._members_url(other_audience, self.other_organization),
            {
                "members": [
                    {
                        "first_name": "OrgTwo",
                        "last_name": "User",
                        "email": "org.two.identifier@example.com",
                        "identifier": "BIU-004",
                    }
                ]
            },
            format="json",
        )
        force_authenticate(other_request, user=self.outsider)
        other_response = OrganizationOnboardingAudienceMembersView.as_view()(
            other_request,
            organization_id=self.other_organization.organization_id,
            audience_id=other_audience.audience_id,
        )
        self.assertEqual(other_response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            OrganizationUserIdentifier.objects.filter(
                organization=self.other_organization,
                identifier_value="BIU-004",
                is_active=True,
            ).exists()
        )

    def test_existing_user_can_receive_identifier_if_not_duplicate(self):
        response = self._add_audience_members(
            self.super_admin,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": self.extra_admin.first_name or "",
                        "last_name": self.extra_admin.last_name or "",
                        "email": self.extra_admin.email,
                        "identifier": "BIU-005",
                        "identifier_type": "student_id",
                    }
                ]
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            OrganizationUserIdentifier.objects.filter(
                organization=self.organization,
                user=self.extra_admin,
                identifier_type="student_id",
                identifier_value="BIU-005",
                is_primary=True,
                is_active=True,
            ).exists()
        )

    def test_audience_member_response_includes_identifier(self):
        self._add_audience_members(
            self.super_admin,
            self.existing_audience,
            {
                "members": [
                    {
                        "first_name": "Listed",
                        "last_name": "User",
                        "email": "listed.user@example.com",
                        "identifier": "BIU-006",
                    }
                ]
            },
        )
        response = self._list_audience_members(self.super_admin, self.existing_audience)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        listed_member = next(
            item for item in response.data["results"]
            if item["email"] == "listed.user@example.com"
        )
        self.assertEqual(listed_member["identifier_type"], "custom")
        self.assertEqual(listed_member["identifier_value"], "BIU-006")

    def test_launch_not_blocked_when_audience_has_no_members(self):
        empty_audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit_two,
            name="No Members Yet",
            audience_type="team",
        )
        response = self._list_audiences(self.super_admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(
            onboarding.steps.get(step_key="audience_setup").status,
            "completed",
        )
        self.assertFalse(
            AudienceMember.objects.filter(audience=empty_audience).exists()
        )
        self.assertEqual(response.data["count"], 2)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class OrganizationOnboardingLaunchFinalizeTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Launch Org",
            slug="launch-org",
            subdomain="launch-org",
            official_email="launch@example.com",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="trial",
        )
        self.user_mgmt_module = Modules.objects.create(
            module_id=9401,
            module_name="User Management",
            description="User management",
            is_active=True,
        )
        self.plan = Plan.objects.create(
            plan="launch-plan",
            amount_monthly="1000.00",
            amount_yearly="10000.00",
            max_units_allowed=10,
            max_users_allowed=50,
            is_active=True,
        )
        self.plan.modules.add(self.user_mgmt_module)
        self.subscription = OrganizationSubscription.objects.create(
            organization=self.organization,
            plan=self.plan,
            status="active",
        )
        OrganizationModules.objects.create(
            organization=self.organization,
            module=self.user_mgmt_module,
            is_enabled=True,
        )

        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
            permissions={},
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Member",
            permissions={},
        )

        self.primary_admin = Users.objects.create_user(
            email="launch-primary@example.com",
            password="AdminPass123!",
            username="launch.primary",
        )
        self.super_admin = Users.objects.create_user(
            email="launch-super@example.com",
            password="AdminPass123!",
            username="launch.super",
        )
        self.member_user = Users.objects.create_user(
            email="launch-member@example.com",
            password="MemberPass123!",
            username="launch.member",
        )
        self.platform_admin = Users.objects.create_superuser(
            email="launch-platform@example.com",
            password="AdminPass123!",
            username="launch.platform",
        )

        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.super_admin,
            membership_status="active",
            membership_type="owner",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.member_user,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.super_admin,
            role=self.super_admin_role,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.primary_admin,
            role=self.member_role,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.member_user,
            role=self.member_role,
        )

    def _checklist_url(self):
        return f"/api/organizations/{self.organization.organization_id}/onboarding/launch-checklist/"

    def _launch_url(self):
        return f"/api/organizations/{self.organization.organization_id}/onboarding/launch/"

    def _get_checklist(self, user):
        request = self.factory.get(self._checklist_url())
        force_authenticate(request, user=user)
        return OrganizationOnboardingLaunchChecklistView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )

    def _launch(self, user):
        request = self.factory.post(self._launch_url(), {}, format="json")
        force_authenticate(request, user=user)
        return OrganizationOnboardingLaunchView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )

    def _mark_review_complete(self):
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        step = onboarding.steps.get(step_key="review_details")
        step.status = "completed"
        step.completed_by = self.primary_admin
        step.completed_at = timezone.now()
        step.save(update_fields=["status", "completed_by", "completed_at", "updated_at"])

    def _skip_admin_invites(self):
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        step = onboarding.steps.get(step_key="admin_invites")
        step.status = "skipped"
        step.skipped_by = self.primary_admin
        step.skipped_at = timezone.now()
        step.save(update_fields=["status", "skipped_by", "skipped_at", "updated_at"])

    def _make_launch_ready(self, *, skip_admin_invites=False):
        request = self.factory.get(f"/api/organizations/{self.organization.organization_id}/onboarding/")
        force_authenticate(request, user=self.primary_admin)
        OrganizationOnboardingDetailView.as_view()(
            request,
            organization_id=self.organization.organization_id,
        )
        self._mark_review_complete()
        unit = Unit.objects.create(
            organization=self.organization,
            name="Launch Unit",
            created_by=self.primary_admin,
            updated_by=self.primary_admin,
        )
        OrganizationAudience.objects.create(
            organization=self.organization,
            unit=unit,
            name="Launch Audience",
            audience_type="team",
        )
        if skip_admin_invites:
            self._skip_admin_invites()

    def test_launch_checklist_returns_blocking_issues(self):
        response = self._get_checklist(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["blocking_issues"])

    def test_launch_blocked_when_unit_missing(self):
        request = self.factory.get(f"/api/organizations/{self.organization.organization_id}/onboarding/")
        force_authenticate(request, user=self.primary_admin)
        OrganizationOnboardingDetailView.as_view()(request, organization_id=self.organization.organization_id)
        self._mark_review_complete()
        response = self._launch(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        codes = {issue["code"] for issue in response.data["blocking_issues"]}
        self.assertIn("MISSING_UNIT", codes)

    def test_launch_blocked_when_audience_missing(self):
        request = self.factory.get(f"/api/organizations/{self.organization.organization_id}/onboarding/")
        force_authenticate(request, user=self.primary_admin)
        OrganizationOnboardingDetailView.as_view()(request, organization_id=self.organization.organization_id)
        self._mark_review_complete()
        Unit.objects.create(
            organization=self.organization,
            name="Only Unit",
            created_by=self.primary_admin,
            updated_by=self.primary_admin,
        )
        response = self._launch(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        codes = {issue["code"] for issue in response.data["blocking_issues"]}
        self.assertIn("MISSING_AUDIENCE", codes)

    def test_launch_blocked_when_subscription_invalid(self):
        self._make_launch_ready()
        self.subscription.status = "cancelled"
        self.subscription.save(update_fields=["status"])
        response = self._launch(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["code"], "ONBOARDING_LAUNCH_BLOCKED")
        self.assertIn("blocking_issues", response.data["details"])
        codes = {issue["code"] for issue in response.data["blocking_issues"]}
        self.assertIn("INVALID_SUBSCRIPTION_STATUS", codes)

    def test_launch_blocked_for_plain_member(self):
        self._make_launch_ready()
        response = self._launch(self.member_user)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "ACCESS_DENIED")
        self.assertIn("permission", response.data["message"].lower())

    def test_launch_blocked_for_platform_system_admin_through_tenant_endpoint(self):
        self._make_launch_ready()
        response = self._launch(self.platform_admin)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "PLATFORM_READ_ONLY_ON_TENANT_ROUTE")

    def test_primary_admin_can_launch_when_valid(self):
        self._make_launch_ready(skip_admin_invites=True)
        response = self._launch(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["already_launched"])

    def test_super_admin_can_launch_when_valid(self):
        self._make_launch_ready(skip_admin_invites=True)
        response = self._launch(self.super_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["already_launched"])

    def test_launch_completes_launch_step(self):
        self._make_launch_ready(skip_admin_invites=True)
        self._launch(self.primary_admin)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(onboarding.steps.get(step_key="launch").status, "completed")

    def test_launch_completes_onboarding_record(self):
        self._make_launch_ready(skip_admin_invites=True)
        self._launch(self.primary_admin)
        onboarding = OrganizationOnboarding.objects.get(organization=self.organization)
        self.assertEqual(onboarding.status, "completed")
        self.assertIsNotNone(onboarding.completed_at)

    def test_launch_creates_tenant_audit_log(self):
        self._make_launch_ready(skip_admin_invites=True)
        response = self._launch(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action=f"Launched organization '{self.organization.name}'",
                result="success",
            ).exists()
        )

    def test_admin_invites_skipped_does_not_block_launch(self):
        self._make_launch_ready(skip_admin_invites=True)
        response = self._launch(self.primary_admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_launch_is_idempotent_or_returns_already_launched_cleanly(self):
        self._make_launch_ready(skip_admin_invites=True)
        first = self._launch(self.primary_admin)
        second = self._launch(self.primary_admin)
        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertTrue(second.data["already_launched"])


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class OnboardingJourneyStabilizationTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.bootstrap_user = Users.objects.create_user(
            email="bootstrap@example.com",
            password="BootstrapPass123!",
            username="bootstrap.user",
        )
        self.platform_admin = Users.objects.create_superuser(
            email="platform-readonly@example.com",
            password="AdminPass123!",
            username="platform.readonly",
        )
        self.user_management_module = Modules.objects.create(
            module_id=9911,
            module_name="User Management",
            description="User management",
            is_active=True,
        )
        self.plan = Plan.objects.create(
            plan="journey-plan",
            amount_monthly="1000.00",
            amount_yearly="10000.00",
            max_units_allowed=10,
            max_users_allowed=50,
            is_active=True,
        )
        self.plan.modules.add(self.user_management_module)

    def _register_organization(self, *, suffix="alpha"):
        with patch("api.services.registration_verification_service.send_otp_email", return_value=True), patch(
            "api.services.registration_verification_service.generate_otp",
            return_value="123456",
        ):
            verification_send = self.client.post(
                "/api/onboarding/registration/send-verification/",
                {
                    "email": f"owner-{suffix}@example.com",
                    "organization_name": f"Journey Org {suffix.title()}",
                    "subdomain": f"journey-{suffix}",
                },
                format="json",
            )
        self.assertEqual(verification_send.status_code, status.HTTP_200_OK)
        verification_confirm = self.client.post(
            "/api/onboarding/registration/verify-code/",
            {
                "email": f"owner-{suffix}@example.com",
                "code": "123456",
            },
            format="json",
        )
        self.assertEqual(verification_confirm.status_code, status.HTTP_200_OK)

        self.client.force_authenticate(user=self.bootstrap_user)
        payload = {
            "name": f"Journey Org {suffix.title()}",
            "official_email": f"org-{suffix}@example.com",
            "organization_type": "Business",
            "industry_sector": "Technology",
            "city": "Lagos",
            "subdomain": f"journey-{suffix}",
            "plan": self.plan.plan,
            "first_name": "Owner",
            "last_name": suffix.title(),
            "email": f"owner-{suffix}@example.com",
            "password": "OwnerPass123!",
            "password_confirm": "OwnerPass123!",
            "verification_token": verification_confirm.data["verification_token"],
        }
        response = self.client.post("/api/organizations/", payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        organization = Organizations.objects.get(subdomain=f"journey-{suffix}")
        owner = Users.objects.get(email=f"owner-{suffix}@example.com")
        return response, organization, owner

    def _profile_patch(self, user, organization, payload):
        request = self.factory.patch(
            f"/api/organizations/{organization.organization_id}/onboarding/profile/",
            payload,
            format="json",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingProfileView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _unit_create(self, user, organization, payload):
        request = self.factory.post(
            f"/api/organizations/{organization.organization_id}/onboarding/units/",
            payload,
            format="json",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingUnitListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _audience_create(self, user, organization, payload):
        request = self.factory.post(
            f"/api/organizations/{organization.organization_id}/onboarding/audiences/",
            payload,
            format="json",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingAudienceListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _admin_invite_create(self, user, organization, payload):
        request = self.factory.post(
            f"/api/organizations/{organization.organization_id}/onboarding/admin-invites/",
            payload,
            format="json",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingAdminInviteListCreateView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _review_get(self, user, organization):
        request = self.factory.get(
            f"/api/organizations/{organization.organization_id}/onboarding/review/",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingReviewView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _checklist_get(self, user, organization):
        request = self.factory.get(
            f"/api/organizations/{organization.organization_id}/onboarding/launch-checklist/",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingLaunchChecklistView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _launch_post(self, user, organization):
        request = self.factory.post(
            f"/api/organizations/{organization.organization_id}/onboarding/launch/",
            {},
            format="json",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingLaunchView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _onboarding_detail_get(self, user, organization):
        request = self.factory.get(
            f"/api/organizations/{organization.organization_id}/onboarding/",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingDetailView.as_view()(
            request,
            organization_id=organization.organization_id,
        )

    def _accept_invitation(self, payload):
        request = self.factory.post(
            "/api/invitations/accept/",
            payload,
            format="json",
        )
        return InvitationViewSet.as_view({"post": "accept"})(request)

    def _complete_review_step(self, organization, user):
        request = self.factory.post(
            f"/api/organizations/{organization.organization_id}/onboarding/steps/review_details/complete/",
            {},
            format="json",
        )
        force_authenticate(request, user=user)
        return OrganizationOnboardingCompleteStepView.as_view()(
            request,
            organization_id=organization.organization_id,
            step_key="review_details",
        )

    def test_registration_returns_context_and_provisions_modules(self):
        response, organization, owner = self._register_organization()

        self.assertEqual(
            response.data["organization"]["organization_id"],
            organization.organization_id,
        )
        self.assertEqual(response.data["organization"]["status"], "trial")
        self.assertEqual(response.data["onboarding"]["status"], "in_progress")
        self.assertTrue(
            OrganizationModules.objects.filter(
                organization=organization,
                module=self.user_management_module,
                is_enabled=True,
            ).exists()
        )
        self.assertTrue(
            OrganizationUserRole.objects.filter(
                organization=organization,
                user=owner,
                role__name="Super Admin",
            ).exists()
        )

    def test_full_successful_onboarding_journey(self):
        _, organization, owner = self._register_organization()

        profile_response = self._profile_patch(
            owner,
            organization,
            {
                "phone": "+2348000000000",
                "address": "1 Marina Road",
                "timezone": "Africa/Lagos",
            },
        )
        self.assertEqual(profile_response.status_code, status.HTTP_200_OK)

        unit_response = self._unit_create(
            owner,
            organization,
            {"name": "HQ", "type": "Campus"},
        )
        self.assertEqual(unit_response.status_code, status.HTTP_201_CREATED)
        unit_id = unit_response.data["unit_id"]

        invite_response = self._admin_invite_create(
            owner,
            organization,
            {
                "invited_email": "aud-admin@example.com",
                "invited_role_id": OrganizationRole.objects.get(
                    organization=organization,
                    name="Read-Only Admin",
                ).pk,
            },
        )
        self.assertEqual(invite_response.status_code, status.HTTP_201_CREATED)
        invitation = Invitations.objects.get(
            organization=organization,
            invited_email="aud-admin@example.com",
        )

        accept_response = self._accept_invitation(
            {
                "token": invitation.token,
                "first_name": "Audience",
                "last_name": "Admin",
                "password": "InvitePass123!",
                "password_confirm": "InvitePass123!",
            },
        )
        self.assertEqual(accept_response.status_code, status.HTTP_200_OK)

        audience_response = self._audience_create(
            owner,
            organization,
            {
                "name": "First Audience",
                "audience_type": "team",
                "unit_id": unit_id,
            },
        )
        self.assertEqual(audience_response.status_code, status.HTTP_201_CREATED)

        review_response = self._review_get(owner, organization)
        self.assertEqual(review_response.status_code, status.HTTP_200_OK)
        self.assertFalse(review_response.data["can_launch"])

        complete_review_response = self._complete_review_step(organization, owner)
        self.assertEqual(complete_review_response.status_code, status.HTTP_200_OK)

        checklist_response = self._checklist_get(owner, organization)
        self.assertEqual(checklist_response.status_code, status.HTTP_200_OK)
        self.assertTrue(checklist_response.data["can_launch"])

        launch_response = self._launch_post(owner, organization)
        self.assertEqual(launch_response.status_code, status.HTTP_200_OK)
        self.assertFalse(launch_response.data["already_launched"])

        onboarding = OrganizationOnboarding.objects.get(organization=organization)
        self.assertEqual(onboarding.status, "completed")
        audit_actions = set(
            TenantAuditLog.objects.filter(organization=organization).values_list("action", flat=True)
        )
        self.assertIn("Updated organization onboarding profile", audit_actions)
        self.assertIn("Completed onboarding step 'review_details'", audit_actions)
        self.assertIn(f"Created onboarding unit 'HQ'", audit_actions)
        self.assertIn(f"Created onboarding audience 'First Audience'", audit_actions)
        self.assertIn("Invited aud-admin@example.com", audit_actions)
        self.assertIn("Accepted invitation for aud-admin@example.com", audit_actions)
        self.assertIn(f"Launched organization '{organization.name}'", audit_actions)

    def test_tenant_member_cannot_mutate_onboarding(self):
        _, organization, owner = self._register_organization()
        member = Users.objects.create_user(
            email="member@example.com",
            password="MemberPass123!",
            username="member.user",
        )
        member_role = OrganizationRole.objects.get(organization=organization, name="Member")
        OrganizationUsers.objects.create(
            organization=organization,
            user=member,
            membership_status="active",
            membership_type="member",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=organization,
            user=member,
            role=member_role,
        )

        response = self._profile_patch(
            member,
            organization,
            {"phone": "+2348111111111"},
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_system_admin_is_read_only_on_tenant_onboarding_routes(self):
        _, organization, owner = self._register_organization()

        system_role, _ = PlatformRole.objects.get_or_create(name="System Admin")
        PlatformUserRole.objects.get_or_create(user=self.platform_admin, role=system_role)
        OrganizationUsers.objects.create(
            organization=organization,
            user=self.platform_admin,
            membership_status="active",
            membership_type="admin",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        OrganizationUserRole.objects.create(
            organization=organization,
            user=self.platform_admin,
            role=OrganizationRole.objects.get(organization=organization, name="Super Admin"),
        )

        checklist_response = self._checklist_get(self.platform_admin, organization)
        self.assertEqual(checklist_response.status_code, status.HTTP_200_OK)

        patch_response = self._profile_patch(
            self.platform_admin,
            organization,
            {"phone": "+2348222222222"},
        )
        self.assertEqual(patch_response.status_code, status.HTTP_403_FORBIDDEN)

        launch_response = self._launch_post(self.platform_admin, organization)
        self.assertEqual(launch_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cross_tenant_access_is_denied(self):
        _, organization_a, owner_a = self._register_organization(suffix="a")
        _, organization_b, _ = self._register_organization(suffix="b")

        request = self.factory.get(
            f"/api/organizations/{organization_b.organization_id}/onboarding/",
        )
        force_authenticate(request, user=owner_a)
        response = OrganizationOnboardingDetailView.as_view()(
            request,
            organization_id=organization_b.organization_id,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_expired_subscription_blocks_launch(self):
        _, organization, owner = self._register_organization()
        unit_response = self._unit_create(
            owner,
            organization,
            {"name": "HQ", "type": "Campus"},
        )
        unit_id = unit_response.data["unit_id"]
        self._audience_create(
            owner,
            organization,
            {"name": "First Audience", "audience_type": "team", "unit_id": unit_id},
        )
        self._complete_review_step(organization, owner)

        subscription = OrganizationSubscription.objects.get(organization=organization)
        subscription.status = "subscription_expired"
        subscription.save(update_fields=["status"])

        response = self._launch_post(owner, organization)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        codes = {issue["code"] for issue in response.data["blocking_issues"]}
        self.assertIn("INVALID_SUBSCRIPTION_STATUS", codes)


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class TenantLoginFlowTests(APITestCase):
    def setUp(self):
        from api.models import OrganizationPermission

        self.organization = Organizations.objects.create(
            name="Tenant Org",
            slug="tenant-org",
            subdomain="tenant-org",
            official_email="hello@tenant.test",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="trial",
        )
        self.other_organization = Organizations.objects.create(
            name="Other Tenant Org",
            slug="other-tenant-org",
            subdomain="other-tenant-org",
            official_email="other@tenant.test",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Abuja",
            status="active",
        )
        self.user = Users.objects.create_user(
            email="admin@acme.test",
            password="Secret123!",
            username="tenant.admin",
            first_name="Ada",
            last_name="Okafor",
        )
        self.membership = OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.user,
            membership_status="active",
            membership_type="admin",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        self.backup_admin = Users.objects.create_user(
            email="backup-admin@acme.test",
            password="Secret123!",
            username="backup.admin",
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.backup_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        self.super_admin_role = OrganizationRole.objects.create(
            organization=self.organization,
            name="Super Admin",
        )
        self.manage_users_permission = OrganizationPermission.objects.create(
            code="manage_users",
            description="Can manage users",
        )
        self.view_reports_permission = OrganizationPermission.objects.create(
            code="view_reports",
            description="Can view reports",
        )
        self.super_admin_role.role_permissions.create(permission=self.manage_users_permission)
        self.super_admin_role.role_permissions.create(permission=self.view_reports_permission)
        OrganizationUserRole.objects.create(
            organization=self.organization,
            user=self.user,
            role=self.super_admin_role,
        )
        self.platform_only_user = Users.objects.create_user(
            email="platform@example.com",
            password="Secret123!",
            username="platform.only",
        )
        platform_role, _ = PlatformRole.objects.get_or_create(name="Operations")
        PlatformUserRole.objects.create(user=self.platform_only_user, role=platform_role)

    def _tenant_login_payload(self, **overrides):
        payload = {
            "organization_hint": {"subdomain": self.organization.subdomain},
            "email": self.user.email,
            "password": "Secret123!",
            "remember": True,
        }
        payload.update(overrides)
        return payload

    def _tenant_login(self, **overrides):
        return self.client.post(
            "/api/auth/tenant/login/",
            self._tenant_login_payload(**overrides),
            format="json",
        )

    def _tenant_verify(self, challenge_id, code="123456"):
        return self.client.post(
            "/api/auth/tenant/login/verify-otp/",
            {"challenge_id": challenge_id, "code": code},
            format="json",
        )

    def _tenant_resend(self, challenge_id):
        return self.client.post(
            "/api/auth/tenant/login/resend-otp/",
            {"challenge_id": challenge_id},
            format="json",
        )

    def _mark_org_launched(self, organization):
        onboarding = get_onboarding_status(organization)
        for step in onboarding.steps.all():
            step.status = OrganizationOnboardingStep.STATUS_COMPLETED
            step.completed_at = timezone.now()
            step.save(update_fields=["status", "completed_at", "updated_at"])
        onboarding.status = OrganizationOnboarding.STATUS_COMPLETED
        onboarding.current_step = "launch"
        onboarding.completed_at = timezone.now()
        onboarding.save(update_fields=["status", "current_step", "completed_at", "updated_at"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_active_tenant_member_can_start_login(self, _mocked_generate, _mocked_send):
        response = self._tenant_login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["requires_otp"])
        self.assertIn("challenge_id", response.data)
        self.assertEqual(response.data["user"]["email"], self.user.email)
        self.assertEqual(response.data["organization"]["organization_id"], self.organization.organization_id)
        self.assertEqual(response.data["membership"]["membership_id"], self.membership.pk)
        self.assertEqual(response.data["access"]["roles"], ["Super Admin"])
        self.assertEqual(response.data["redirect_target"], "onboarding")
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Created tenant login challenge",
                actor_user=self.user,
            ).exists()
        )

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_invalid_password_rejected(self, _mocked_generate, _mocked_send):
        response = self._tenant_login(password="WrongPass123!")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["error"], "Invalid credentials")
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Denied tenant login",
                reason="Invalid password",
            ).exists()
        )

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_expired_admin_password_requires_change(self, _mocked_generate, _mocked_send):
        self.user.password_changed_at = timezone.now() - timedelta(days=31)
        self.user.save(update_fields=["password_changed_at"])

        response = self._tenant_login()

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "password_change_required")
        self.assertTrue(response.data["reset_required"])
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Denied tenant login",
                reason="Tenant administrator password has expired.",
                actor_user=self.user,
            ).exists()
        )

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_member_password_age_does_not_block_login(self, _mocked_generate, _mocked_send):
        member = Users.objects.create_user(
            email="member@acme.test",
            password="Secret123!",
            username="tenant.member",
        )
        member.password_changed_at = timezone.now() - timedelta(days=45)
        member.save(update_fields=["password_changed_at"])
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=member,
            membership_status="active",
            membership_type="member",
            is_primary_admin=False,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

        response = self.client.post(
            "/api/auth/tenant/login/",
            {
                "organization_hint": {"subdomain": self.organization.subdomain},
                "email": member.email,
                "password": "Secret123!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["requires_otp"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_tenant_otp_verify_survives_cache_clear(self, _mocked_generate, _mocked_send):
        login_response = self._tenant_login()
        self.assertEqual(login_response.status_code, status.HTTP_200_OK)

        cache.clear()

        verify_response = self._tenant_verify(login_response.data["challenge_id"])

        self.assertEqual(verify_response.status_code, status.HTTP_200_OK)
        self.assertEqual(verify_response.data["message"], "Login successful")
        self.assertIn("tokens", verify_response.data)

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_non_member_rejected(self, _mocked_generate, _mocked_send):
        outsider = Users.objects.create_user(
            email="outsider@example.com",
            password="Secret123!",
            username="outsider.user",
        )
        response = self.client.post(
            "/api/auth/tenant/login/",
            {
                "organization_hint": {"subdomain": self.organization.subdomain},
                "email": outsider.email,
                "password": "Secret123!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("do not belong", response.data["error"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_pending_membership_rejected(self, _mocked_generate, _mocked_send):
        self.membership.is_primary_admin = False
        self.membership.membership_status = "pending"
        self.membership.save()

        response = self._tenant_login()

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("pending", response.data["error"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_suspended_membership_rejected(self, _mocked_generate, _mocked_send):
        self.membership.is_primary_admin = False
        self.membership.membership_status = "suspended"
        self.membership.save()

        response = self._tenant_login()

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("suspended", response.data["error"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_removed_membership_rejected(self, _mocked_generate, _mocked_send):
        self.membership.is_primary_admin = False
        self.membership.membership_status = "removed"
        self.membership.save()

        response = self._tenant_login()

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("removed", response.data["error"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_platform_only_user_rejected(self, _mocked_generate, _mocked_send):
        response = self.client.post(
            "/api/auth/tenant/login/",
            {
                "organization_hint": {"subdomain": self.organization.subdomain},
                "email": self.platform_only_user.email,
                "password": "Secret123!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Platform users cannot use tenant login", response.data["error"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_multi_org_user_without_org_hint_returns_organization_selection_required(self, _mocked_generate, _mocked_send):
        OrganizationUsers.objects.create(
            organization=self.other_organization,
            user=self.user,
            membership_status="active",
            membership_type="admin",
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

        response = self._tenant_login(organization_hint=None)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["code"], "organization_selection_required")

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_otp_verify_issues_jwt_with_organization_claims(self, _mocked_generate, _mocked_send):
        start = self._tenant_login()
        challenge_id = start.data["challenge_id"]

        response = self._tenant_verify(challenge_id)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        claims = AccessToken(response.data["tokens"]["access"])
        self.assertEqual(claims["organization_id"], self.organization.organization_id)
        self.assertEqual(claims["current_organization_id"], self.organization.organization_id)
        self.assertEqual(claims["membership_id"], self.membership.pk)
        self.assertEqual(claims["tenant_roles"], ["Super Admin"])
        self.assertEqual(claims["tenant_permissions"], ["manage_users", "view_reports"])
        self.assertEqual(claims["unit_scope"], [])
        self.assertEqual(claims["audience_scope"], [])
        self.assertEqual(response.data["redirect_target"], "onboarding")

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_redirect_target_dashboard_after_launch(self, _mocked_generate, _mocked_send):
        self._mark_org_launched(self.organization)
        start = self._tenant_login()
        response = self._tenant_verify(start.data["challenge_id"])

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["redirect_target"], "dashboard")
        self.assertTrue(response.data["onboarding"]["launched"])

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_tenant_audit_log_created_for_success_and_failure(self, _mocked_generate, _mocked_send):
        start = self._tenant_login()
        challenge_id = start.data["challenge_id"]

        failed = self._tenant_verify(challenge_id, code="654321")
        success = self._tenant_verify(challenge_id)

        self.assertEqual(failed.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(success.status_code, status.HTTP_200_OK)
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Failed tenant login OTP verification",
            ).exists()
        )
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Verified tenant login OTP",
            ).exists()
        )

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_resend_otp_works(self, _mocked_generate, _mocked_send):
        start = self._tenant_login()
        challenge_id = start.data["challenge_id"]

        response = self._tenant_resend(challenge_id)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["message"], "OTP sent successfully")
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Resent tenant login OTP",
            ).exists()
        )

    def test_invalid_challenge_rejected(self):
        verify = self._tenant_verify("invalid-challenge")
        resend = self._tenant_resend("invalid-challenge")

        self.assertEqual(verify.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resend.status_code, status.HTTP_400_BAD_REQUEST)

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_challenge_cannot_be_reused(self, _mocked_generate, _mocked_send):
        start = self._tenant_login()
        challenge_id = start.data["challenge_id"]

        first = self._tenant_verify(challenge_id)
        second = self._tenant_verify(challenge_id)

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    @patch("api.utils.otp_utils.send_html_email", return_value=True)
    @patch("api.utils.otp_utils.generate_otp", return_value="123456")
    def test_public_registration_completion_returns_tenant_aware_tokens(self, _mocked_generate, _mocked_send):
        call_command("seed_initial_setup")
        verification = OrganizationRegistrationVerification.objects.create(
            email="new-owner@example.com",
            organization_name="Tenant Signup Org",
            subdomain="tenant-signup-org",
            code_hash="unused",
            code_expires_at=timezone.now() + timedelta(minutes=10),
            code_used=True,
            code_verified_at=timezone.now(),
            verification_token_hash="token",
            verification_token_expires_at=timezone.now() + timedelta(minutes=10),
            token_used=False,
        )

        with patch(
            "api.views.onboarding_registration_view.validate_registration_verification_token",
            return_value=(verification, None, "raw-token"),
        ):
            response = self.client.post(
                "/api/onboarding/registration/create-organization/",
                {
                    "name": "Tenant Signup Org",
                    "official_email": "hello@signup.test",
                    "organization_type": "Business",
                    "industry_sector": "Technology",
                    "city": "Lagos",
                    "country": "Nigeria",
                    "subdomain": "tenant-signup-org",
                    "first_name": "New",
                    "last_name": "Owner",
                    "email": "new-owner@example.com",
                    "password": "Secret123!",
                    "password_confirm": "Secret123!",
                    "verification_token": "raw-token",
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        claims = AccessToken(response.data["tokens"]["access"])
        self.assertEqual(
            claims["organization_id"],
            response.data["organization"]["organization_id"],
        )
        self.assertEqual(
            claims["current_organization_id"],
            response.data["organization"]["organization_id"],
        )


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class TenantPasswordResetFlowTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Reset Tenant Org",
            slug="reset-tenant-org",
            subdomain="reset-tenant-org",
            official_email="hello@reset.test",
            organization_type="Business",
            industry_sector="Technology",
            country="Nigeria",
            city="Lagos",
            status="active",
        )
        self.user = Users.objects.create_user(
            email="reset-admin@example.com",
            password="SecurePass123!",
            username="reset.admin",
        )
        self.membership = OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.user,
            membership_status="active",
            membership_type="admin",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )
        self.backup_admin = Users.objects.create_user(
            email="reset-backup@example.com",
            password="SecurePass123!",
            username="reset.backup",
        )
        OrganizationUsers.objects.create(
            organization=self.organization,
            user=self.backup_admin,
            membership_status="active",
            membership_type="owner",
            is_primary_admin=True,
            joined_at=timezone.now(),
            invited_at=timezone.now(),
            accepted_at=timezone.now(),
        )

    def _request_payload(self, **overrides):
        payload = {
            "organization_hint": {"subdomain": self.organization.subdomain},
            "email": self.user.email,
        }
        payload.update(overrides)
        return payload

    def _confirm_payload(self, **overrides):
        uid = urlsafe_b64encode(force_bytes(self.user.pk)).decode("utf-8")
        token = PasswordResetTokenGenerator().make_token(self.user)
        payload = {
            "organization_hint": {"subdomain": self.organization.subdomain},
            "uid": uid,
            "token": token,
            "new_password": "NewSecurePass123!",
        }
        payload.update(overrides)
        return payload

    @override_settings(
        FRONTEND_URL="http://localhost:3000",
        FRONTEND_RESET_PASSWORD_PATH="/reset-password",
    )
    @patch("api.services.auth_service.send_html_email", return_value=True)
    def test_active_tenant_member_can_request_password_reset(self, _mocked_send):
        response = self.client.post(
            "/api/auth/tenant/password-reset/request/",
            self._request_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["message"],
            "If the account exists, a reset link will be sent.",
        )
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Requested tenant password reset",
                actor_user=self.user,
            ).exists()
        )
        self.assertIn(
            "http://localhost:3000/reset-password?uid=",
            _mocked_send.call_args.args[3],
        )
        self.assertIn(
            f"subdomain={self.organization.subdomain}",
            _mocked_send.call_args.args[3],
        )
        self.assertNotIn(
            "/tenant-reset-password",
            _mocked_send.call_args.args[3],
        )

    @patch("api.services.auth_service.send_html_email", return_value=True)
    def test_non_member_password_reset_request_returns_generic_message(self, _mocked_send):
        response = self.client.post(
            "/api/auth/tenant/password-reset/request/",
            {
                "organization_hint": {"subdomain": self.organization.subdomain},
                "email": "outsider@example.com",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["message"],
            "If the account exists, a reset link will be sent.",
        )

    @patch("api.services.auth_service.send_html_email", return_value=True)
    def test_active_tenant_member_can_resend_password_reset(self, _mocked_send):
        response = self.client.post(
            "/api/auth/tenant/password-reset/resend/",
            self._request_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["message"],
            "If the account exists, a reset link will be sent.",
        )
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Resent tenant password reset",
                actor_user=self.user,
            ).exists()
        )

    @patch("api.services.auth_service.send_html_email", return_value=True)
    def test_non_member_password_reset_resend_returns_generic_message(self, _mocked_send):
        response = self.client.post(
            "/api/auth/tenant/password-reset/resend/",
            {
                "organization_hint": {"subdomain": self.organization.subdomain},
                "email": "outsider@example.com",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["message"],
            "If the account exists, a reset link will be sent.",
        )

    def test_tenant_password_reset_confirm_updates_password(self):
        response = self.client.post(
            "/api/auth/tenant/password-reset/confirm/",
            self._confirm_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewSecurePass123!"))
        self.assertTrue(
            TenantAuditLog.objects.filter(
                organization=self.organization,
                action="Completed tenant password reset",
                actor_user=self.user,
            ).exists()
        )

    def test_tenant_password_reset_confirm_rejects_inactive_membership(self):
        self.membership.is_primary_admin = False
        self.membership.membership_status = "suspended"
        self.membership.save()

        response = self.client.post(
            "/api/auth/tenant/password-reset/confirm/",
            self._confirm_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["error"], "Tenant membership is not active.")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("SecurePass123!"))

    def test_tenant_password_reset_endpoints_define_throttle_scopes(self):
        self.assertEqual(
            request_tenant_password_reset_view.throttle_scope,
            "tenant_password_reset_request",
        )
        self.assertEqual(
            resend_tenant_password_reset_view.throttle_scope,
            "tenant_password_reset_resend",
        )
        self.assertEqual(
            reset_tenant_password_view.throttle_scope,
            "tenant_password_reset_confirm",
        )


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class TenantDiscoveryFlowTests(APITestCase):
    def setUp(self):
        self.organization = Organizations.objects.create(
            name="Benson Idahosa University",
            slug="benson-idahosa-university",
            subdomain="biu",
            official_email="hello@biu.test",
            organization_type="School",
            industry_sector="Education",
            country="Nigeria",
            city="Benin",
            status="active",
        )

    def _discover(self, subdomain):
        return self.client.post(
            "/api/auth/tenant/find-organization/",
            {"subdomain": subdomain},
            format="json",
        )

    def test_organization_found(self):
        response = self._discover("biu")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["success"])
        self.assertEqual(response.data["organization"]["organization_id"], self.organization.organization_id)
        self.assertEqual(response.data["organization"]["name"], self.organization.name)
        self.assertEqual(response.data["organization"]["subdomain"], "biu")
        self.assertEqual(response.data["organization"]["domain"], "biu.synkup.app")
        self.assertEqual(response.data["authentication"]["email_password"], True)
        self.assertEqual(response.data["authentication"]["google_sso"], False)
        self.assertEqual(response.data["authentication"]["microsoft_sso"], False)
        self.assertEqual(response.data["next_step"], "login")

    def test_organization_not_found(self):
        response = self._discover("unknown")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.data["code"], "organization_not_found")

    def test_suspended_organization(self):
        self.organization.status = "suspended"
        self.organization.save(update_fields=["status"])

        response = self._discover("biu")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["code"], "organization_suspended")

    def test_deleted_organization_returns_not_found(self):
        self.organization.status = "deleted"
        self.organization.save(update_fields=["status"])

        response = self._discover("biu")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.data["code"], "organization_not_found")

    def test_uppercase_normalization(self):
        response = self._discover("BIU")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["organization"]["subdomain"], "biu")

    def test_synkup_app_normalization(self):
        response = self._discover("biu.synkup.app")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["organization"]["subdomain"], "biu")

    def test_invalid_subdomain(self):
        response = self._discover("bad!slug")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["code"], "VALIDATION_ERROR")
        self.assertIn("subdomain", response.data["details"])

    def test_whitespace_trimming(self):
        response = self._discover("   biu   ")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["organization"]["subdomain"], "biu")

    def test_throttle(self):
        original_rates = ScopedRateThrottle.THROTTLE_RATES
        ScopedRateThrottle.THROTTLE_RATES = {
            **original_rates,
            "tenant_discovery": "2/minute",
        }
        try:
            from django.core.cache import cache

            cache.clear()
            first = self._discover("biu")
            second = self._discover("biu")
            third = self._discover("biu")
        finally:
            ScopedRateThrottle.THROTTLE_RATES = original_rates

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(third.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_response_does_not_leak_sensitive_organization_information(self):
        subscription = OrganizationSubscription.objects.create(
            organization=self.organization,
            status="active",
        )
        response = self._discover("biu")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn("plan", response.data["organization"])
        self.assertNotIn("subscription", response.data)
        self.assertNotIn("admins", response.data)
        self.assertNotIn("users", response.data)
        self.assertNotIn("onboarding", response.data)
        self.assertNotIn("billing", response.data)
        self.assertNotIn("permissions", response.data)
        self.assertNotIn("modules", response.data)
        self.assertEqual(subscription.status, "active")

    def test_logo_uses_absolute_backend_url(self):
        self.organization.logo = "organization_logos/test-logo.jpg"
        self.organization.save(update_fields=["logo", "updated_at"])

        response = self._discover("biu")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["organization"]["logo"],
            "https://synkup-backend.onrender.com/media/organization_logos/test-logo.jpg",
        )

    def test_endpoint_is_allow_any(self):
        self.assertEqual(TenantDiscoveryView.permission_classes, [AllowAny])

    @patch("api.views.tenant_discovery_view.find_organization", side_effect=OperationalError("db down"))
    def test_database_errors_return_safe_service_unavailable_response(self, _mocked_find):
        response = self._discover("biu")

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(
            response.data["message"],
            "We’re unable to complete this request right now. Please try again.",
        )


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class PublicAuthSecurityTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = Users.objects.create_user(
            email="security-user@example.com",
            password="SecurePass123!",
            username="security.user",
        )

    def test_verify_login_otp_masks_unknown_user(self):
        request = self.factory.post("/api/auth/verify-otp/", {}, format="json")

        result, status_code = verify_otp_and_login(
            "missing@example.com",
            "123456",
            request,
        )

        self.assertEqual(status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(result["error"], "Invalid or expired OTP.")

    def test_verify_login_otp_masks_invalid_code_details(self):
        EmailOTPCodes.objects.create(
            user=self.user,
            code_hash=make_password("123456"),
            purpose="login",
            expires_at=timezone.now() + timedelta(minutes=5),
            attempts=0,
            max_attempts=5,
            used=False,
        )
        request = self.factory.post("/api/auth/verify-otp/", {}, format="json")

        result, status_code = verify_otp_and_login(
            self.user.email,
            "000000",
            request,
        )

        self.assertEqual(status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(result["error"], "Invalid or expired OTP.")

    def test_reset_password_rejects_weak_password(self):
        request = self.factory.post("/api/auth/reset-password/", {}, format="json")
        uidb64 = urlsafe_b64encode(force_bytes(self.user.pk)).decode("utf-8")
        token = PasswordResetTokenGenerator().make_token(self.user)

        result, status_code = reset_password_service(
            uidb64,
            token,
            "123",
            request,
        )

        self.assertEqual(status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIsInstance(result["error"], list)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("SecurePass123!"))

    def test_public_auth_endpoints_define_throttle_scopes(self):
        self.assertEqual(login_user.throttle_scope, "auth_login")
        self.assertEqual(verify_login_otp.throttle_scope, "auth_verify_otp")
        self.assertEqual(resend_login_otp.throttle_scope, "resend_otp")
        self.assertEqual(request_password_reset.throttle_scope, "password_reset_request")
        self.assertEqual(reset_password.throttle_scope, "password_reset_confirm")

    def test_public_registration_endpoints_define_throttle_scopes(self):
        self.assertEqual(
            RegistrationVerificationSendView.throttle_scope,
            "registration_verification_send",
        )
        self.assertEqual(
            RegistrationVerificationResendView.throttle_scope,
            "registration_verification_resend",
        )
        self.assertEqual(
            RegistrationVerificationCodeView.throttle_scope,
            "registration_verification_verify",
        )
        self.assertEqual(
            RegistrationCreateOrganizationView.throttle_scope,
            "registration_create_organization",
        )


@override_settings(MIDDLEWARE=TEST_MIDDLEWARE)
class LogoutFlowTests(APITestCase):
    def setUp(self):
        self.user = Users.objects.create_user(
            email="logout-user@example.com",
            password="SecurePass123!",
            username="logout.user",
        )
        self.refresh = RefreshToken.for_user(self.user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.refresh.access_token}"
        )

    def test_logout_closes_active_session_and_logs_activity(self):
        session = LoginSessions.objects.create(
            user=self.user,
            ip_address="127.0.0.1",
            device_info="pytest",
            login_time=timezone.now().isoformat(),
        )

        response = self.client.post(
            "/api/auth/logout/",
            {"refresh": str(self.refresh)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["message"], "Logout successful")
        session.refresh_from_db()
        self.assertIsNotNone(session.logout_time)
        self.assertTrue(
            ActivityLogs.objects.filter(
                user=self.user,
                action="User logged out",
                log_type="logout",
            ).exists()
        )

    def test_logout_succeeds_without_active_session(self):
        response = self.client.post("/api/auth/logout/", format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["message"], "Logout successful")

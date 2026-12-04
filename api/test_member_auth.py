from datetime import timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from api.models import (
    LoginSessions,
    OrganizationRole,
    OrganizationUserRole,
    OrganizationUsers,
    Organizations,
    Users,
)
from api.services.auth_service import build_tenant_token_pair


class MemberAuthenticationTests(APITestCase):
    def setUp(self):
        self.organization = Organizations.objects.create(
            name="Member Test Organization", subdomain="member-test"
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization, name="Member", permissions={}
        )
        self.admin_role = OrganizationRole.objects.create(
            organization=self.organization, name="Super Admin", permissions={}
        )
        self.member = self._user("member@example.com", "member")
        self.admin = self._user("admin@example.com", "admin")
        self.member_membership = self._membership(self.member, "member")
        self.admin_membership = self._membership(self.admin, "admin")
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.member, role=self.member_role
        )
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.admin, role=self.admin_role
        )

    def _user(self, email, username):
        return Users.objects.create_user(email=email, username=username, password="ValidPass123!")

    def _membership(self, user, membership_type):
        return OrganizationUsers.objects.create(
            organization=self.organization, user=user, membership_type=membership_type,
            membership_status="active", access_status="active", is_active=True,
            is_primary_admin=membership_type == 'admin',
        )

    def _access_token(self, user, membership):
        return build_tenant_token_pair(user, self.organization, membership)["access"]

    def test_member_can_fetch_member_profile(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + self._access_token(
            self.member, self.member_membership
        ))
        response = self.client.get("/api/member/auth/me/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["user"]["email"], self.member.email)

    def test_tenant_admin_can_use_mobile_profile(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + self._access_token(
            self.admin, self.admin_membership
        ))
        response = self.client.get("/api/member/auth/me/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_member_cannot_start_tenant_admin_login(self):
        response = self.client.post("/api/auth/tenant/login/", {
            "email": self.member.email,
            "password": "ValidPass123!",
            "organization_hint": {"subdomain": self.organization.subdomain},
        }, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response.data)

    def test_mobile_refresh_accepts_member_and_admin_tokens(self):
        member_refresh = build_tenant_token_pair(
            self.member, self.organization, self.member_membership
        )["refresh"]
        response = self.client.post("/api/member/auth/refresh/", {"refresh": member_refresh})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIn("access", response.data)

        admin_refresh = build_tenant_token_pair(
            self.admin, self.organization, self.admin_membership
        )["refresh"]
        response = self.client.post("/api/member/auth/refresh/", {"refresh": admin_refresh})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def _authenticate_member(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + self._access_token(
            self.member, self.member_membership
        ))

    def test_member_can_change_password_and_active_sessions_are_closed(self):
        LoginSessions.objects.create(user=self.member, login_time=timezone.now().isoformat())
        self._authenticate_member()
        response = self.client.post("/api/member/profile/change-password/", {
            "current_password": "ValidPass123!",
            "new_password": "UpdatedPass456!",
            "new_password_confirm": "UpdatedPass456!",
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data, {"message": "Password updated successfully."})
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password("UpdatedPass456!"))
        self.assertFalse(LoginSessions.objects.filter(
            user=self.member, logout_time__isnull=True
        ).exists())

    def test_change_password_rejects_incorrect_current_password(self):
        self._authenticate_member()
        response = self.client.post("/api/member/profile/change-password/", {
            "current_password": "WrongPass123!",
            "new_password": "UpdatedPass456!",
            "new_password_confirm": "UpdatedPass456!",
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password("ValidPass123!"))

    def test_change_password_rejects_weak_and_mismatched_passwords(self):
        self._authenticate_member()
        weak = self.client.post("/api/member/profile/change-password/", {
            "current_password": "ValidPass123!",
            "new_password": "lowercase1",
            "new_password_confirm": "lowercase1",
        })
        self.assertEqual(weak.status_code, status.HTTP_400_BAD_REQUEST, weak.data)
        mismatch = self.client.post("/api/member/profile/change-password/", {
            "current_password": "ValidPass123!",
            "new_password": "UpdatedPass456!",
            "new_password_confirm": "DifferentPass456!",
        })
        self.assertEqual(mismatch.status_code, status.HTTP_400_BAD_REQUEST, mismatch.data)

    def test_change_password_requires_authentication_and_active_membership(self):
        unauthenticated = self.client.post("/api/member/profile/change-password/", {})
        self.assertEqual(unauthenticated.status_code, status.HTTP_401_UNAUTHORIZED)

        self._authenticate_member()
        self.member_membership.membership_status = "suspended"
        self.member_membership.save(update_fields=["membership_status"])
        inactive = self.client.post("/api/member/profile/change-password/", {
            "current_password": "ValidPass123!",
            "new_password": "UpdatedPass456!",
            "new_password_confirm": "UpdatedPass456!",
        })
        self.assertEqual(inactive.status_code, status.HTTP_403_FORBIDDEN, inactive.data)

    def test_password_change_invalidates_old_mobile_refresh_token(self):
        # Build a valid refresh token whose issue time predates the password change.
        refresh = RefreshToken.for_user(self.member)
        refresh["organization_id"] = self.organization.organization_id
        refresh.set_iat(at_time=timezone.now() - timedelta(seconds=2))
        self._authenticate_member()
        changed = self.client.post("/api/member/profile/change-password/", {
            "current_password": "ValidPass123!",
            "new_password": "UpdatedPass456!",
            "new_password_confirm": "UpdatedPass456!",
        })
        self.assertEqual(changed.status_code, status.HTTP_200_OK, changed.data)
        response = self.client.post("/api/member/auth/refresh/", {"refresh": str(refresh)})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED, response.data)

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIRequestFactory, APITestCase, force_authenticate

from api.models import (
    AudienceMember,
    Invitations,
    OrganizationAudience,
    OrganizationRole,
    OrganizationUserIdentifier,
    OrganizationUserRole,
    Organizations,
    OrganizationUsers,
    TenantAuditLog,
    Unit,
    Users,
)
from api.views.user_view import UserAccountSetupView, UserViewSet
from api.services.audit_service import log_tenant_action
from api.services.auth_service import complete_authenticated_login, start_tenant_login


class TenantUserManagementTests(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.organization = Organizations.objects.create(
            name="Users Test Org",
            slug="users-test-org",
            subdomain="users-test",
            organization_type="School",
            country="Nigeria",
            status="active",
        )
        self.unit_a = Unit.objects.create(organization=self.organization, name="Engineering")
        self.unit_b = Unit.objects.create(organization=self.organization, name="Business")
        self.audience_a = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit_a,
            name="Year One",
            audience_type="class",
        )
        self.super_role = OrganizationRole.objects.create(
            organization=self.organization, name="Super Admin", permissions={},
        )
        self.unit_role = OrganizationRole.objects.create(
            organization=self.organization, name="Unit Admin", permissions={},
        )
        self.member_role = OrganizationRole.objects.create(
            organization=self.organization, name="Member", permissions={},
        )
        self.super_admin = self._member("admin@example.com", "Admin User", self.unit_a, "ADM-1")
        self.super_membership = OrganizationUsers.objects.get(
            organization=self.organization, user=self.super_admin,
        )
        self.super_membership.membership_type = "owner"
        self.super_membership.is_primary_admin = True
        self.super_membership.save(update_fields=["membership_type", "is_primary_admin"])
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.super_admin, role=self.super_role,
        )
        self.unit_admin = self._member("unitadmin@example.com", "Unit Admin", self.unit_a, "ADM-2")
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.unit_admin,
            role=self.unit_role, unit=self.unit_a,
        )
        self.user_a = self._member("usera@example.com", "User A", self.unit_a, "STU-1")
        self.user_b = self._member("userb@example.com", "User B", self.unit_b, "STU-2")
        AudienceMember.objects.create(audience=self.audience_a, user=self.user_a)

    def _member(self, email, name, unit, identifier):
        user = Users.objects.create_user(
            email=email, password="TestPass123!", username=email.split("@")[0],
        )
        OrganizationUsers.objects.create(
            organization=self.organization, user=user, unit=unit,
            display_name=name, contact_email=email, is_active=True,
            membership_status="active", membership_type="member",
            joined_at=timezone.now(),
        )
        OrganizationUserIdentifier.objects.create(
            organization=self.organization, user=user,
            identifier_type="matric_or_staff_id", identifier_value=identifier,
            is_primary=True, is_active=True,
        )
        return user

    def _request(self, method, path, user, data=None, format="json"):
        request = getattr(self.factory, method)(
            path, data=data or {}, format=format,
            HTTP_HOST=f"{self.organization.subdomain}.example.com",
        )
        force_authenticate(request, user=user)
        return request

    def test_list_is_tenant_scoped_and_unit_admin_is_unit_scoped(self):
        request = self._request("get", "/api/users/", self.unit_admin)
        response = UserViewSet.as_view({"get": "list"})(request)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row["id"] for row in response.data["results"]}
        self.assertIn(self.user_a.user_id, ids)
        self.assertNotIn(self.user_b.user_id, ids)

    @patch("api.views.user_view.enforce_plan_limit_or_raise")
    def test_manual_create_persists_tenant_identity_audience_and_audit(self, _limit):
        request = self._request(
            "post", "/api/users/", self.super_admin,
            {
                "full_name": "New User",
                "email": "",
                "matric_or_staff_id": "STU-NEW",
                "unit_id": self.unit_a.unit_id,
                "initial_audience_ids": [self.audience_a.audience_id],
                "role": "user",
                "status": "Active",
            },
        )
        response = UserViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        membership = OrganizationUsers.objects.get(user_id=response.data["id"])
        self.assertIsNone(membership.contact_email)
        self.assertEqual(membership.display_name, "New User")
        self.assertEqual(response.data["role"], "user")
        self.assertEqual(response.data["access_status"], "no_email")
        self.assertFalse(response.data["login_enabled"])
        self.assertEqual(response.data["status"], "active")
        self.assertEqual(response.data["unit"], {
            "id": self.unit_a.unit_id, "name": self.unit_a.name,
        })
        self.assertTrue(AudienceMember.objects.filter(
            user=membership.user, audience=self.audience_a, is_active=True,
        ).exists())
        self.assertTrue(TenantAuditLog.objects.filter(
            organization=self.organization,
            target_entity_type="user",
            target_entity_id=str(membership.user_id),
            action="user.created",
        ).exists())

    @patch("api.views.user_view.enforce_plan_limit_or_raise")
    def test_duplicate_identifier_is_rejected(self, _limit):
        request = self._request(
            "post", "/api/users/", self.super_admin,
            {
                "full_name": "Duplicate",
                "email": "different@example.com",
                "matric_or_staff_id": "stu-1",
                "unit_id": self.unit_a.unit_id,
            },
        )
        response = UserViewSet.as_view({"post": "create"})(request)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @patch("api.views.user_view.enforce_plan_limit_or_raise")
    def test_csv_preview_and_confirm_are_insert_only(self, _limit):
        uploaded = SimpleUploadedFile(
            "users.csv",
            (
                "Name,Matric/Staff ID,Unit,Email,Audience\n"
                "CSV User,CSV-1,Engineering,csv@example.com,Year One\n"
                "Duplicate,STU-1,Engineering,other@example.com,Year One\n"
            ).encode(),
            content_type="text/csv",
        )
        request = self._request(
            "post", "/api/users/import/preview/", self.super_admin,
            {"file": uploaded}, format="multipart",
        )
        preview = UserViewSet.as_view({"post": "import_preview"})(request)
        self.assertEqual(preview.status_code, status.HTTP_200_OK, preview.data)
        self.assertEqual(preview.data["total_rows"], 2)
        self.assertEqual(preview.data["valid_count"], 1)
        self.assertEqual(preview.data["flagged_count"], 1)
        confirm_request = self._request(
            "post", "/api/users/import/confirm/", self.super_admin,
            {"import_id": preview.data["import_id"]},
        )
        confirmed = UserViewSet.as_view({"post": "import_confirm"})(confirm_request)
        self.assertEqual(confirmed.status_code, status.HTTP_200_OK, confirmed.data)
        self.assertEqual(confirmed.data["created_count"], 1)
        self.assertEqual(confirmed.data["skipped_count"], 1)
        self.assertTrue(OrganizationUserIdentifier.objects.filter(
            organization=self.organization, identifier_value="CSV-1",
        ).exists())

    def test_deactivation_reassigns_last_admin_scope_and_preserves_user(self):
        replacement = self.user_a
        request = self._request(
            "post", f"/api/users/{self.unit_admin.user_id}/deactivate/",
            self.super_admin,
            {"reason": "Role change", "replacement_admin_id": replacement.user_id},
        )
        response = UserViewSet.as_view({"post": "deactivate"})(request, pk=self.unit_admin.user_id)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        membership = OrganizationUsers.objects.get(
            organization=self.organization, user=self.unit_admin,
        )
        self.assertFalse(membership.is_active)
        self.assertTrue(Users.objects.filter(pk=self.unit_admin.user_id).exists())
        self.assertTrue(OrganizationUserRole.objects.filter(
            organization=self.organization, user=replacement,
            role=self.unit_role, unit=self.unit_a,
        ).exists())

    def test_deactivation_block_returns_scopes_and_eligible_replacements(self):
        request = self._request(
            "post", f"/api/users/{self.unit_admin.user_id}/deactivate/",
            self.super_admin, {"reason": "Role change"},
        )
        response = UserViewSet.as_view({"post": "deactivate"})(
            request, pk=self.unit_admin.user_id,
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertTrue(response.data["requires_reassignment"])
        self.assertEqual(response.data["admin_scopes"][0], {
            "type": "unit", "id": self.unit_a.unit_id, "name": self.unit_a.name,
        })
        eligible_ids = {item["id"] for item in response.data["eligible_replacements"]}
        self.assertIn(self.user_a.user_id, eligible_ids)

    def test_overview_and_duplicate_check_contracts(self):
        overview_request = self._request(
            "get", f"/api/users/overview/?unit_id={self.unit_a.unit_id}",
            self.super_admin,
        )
        overview = UserViewSet.as_view({"get": "overview"})(overview_request)
        self.assertEqual(overview.status_code, status.HTTP_200_OK)
        self.assertEqual(overview.data["total_users"], 3)
        self.assertEqual(overview.data["active_users"], 3)
        self.assertEqual(overview.data["pending_access"], 0)
        self.assertEqual(overview.data["no_email"], 0)
        self.assertEqual(overview.data["plan_usage"]["used"], 3)
        self.assertIsNone(overview.data["plan_usage"]["limit"])
        self.assertTrue(overview.data["plan_usage"]["is_unlimited"])
        self.assertIn("new_registrations_this_week", overview.data)
        self.assertIn("user_count", overview.data["unit_distribution"][0])
        duplicate_request = self._request(
            "get", "/api/users/duplicate-check/?matric_or_staff_id=STU-1",
            self.super_admin,
        )
        duplicate = UserViewSet.as_view({"get": "duplicate_check"})(duplicate_request)
        self.assertFalse(duplicate.data["matric_or_staff_id_available"])
        self.assertEqual(duplicate.data["conflicts"][0]["user_id"], self.user_a.user_id)

    def test_access_status_filters_list_and_overview(self):
        membership_a = OrganizationUsers.objects.get(
            organization=self.organization, user=self.user_a,
        )
        membership_a.access_status = "pending_setup"
        membership_a.save(update_fields=["access_status"])

        list_request = self._request(
            "get",
            (
                f"/api/users/?unit_id={self.unit_a.unit_id}"
                "&role=user&status=active&access_status=pending_setup"
            ),
            self.super_admin,
        )
        listed = UserViewSet.as_view({"get": "list"})(list_request)
        self.assertEqual(listed.status_code, status.HTTP_200_OK, listed.data)
        self.assertEqual(
            [item["id"] for item in listed.data["results"]],
            [self.user_a.user_id],
        )

        overview_request = self._request(
            "get",
            f"/api/users/overview/?access_status=pending_setup",
            self.super_admin,
        )
        overview = UserViewSet.as_view({"get": "overview"})(overview_request)
        self.assertEqual(overview.status_code, status.HTTP_200_OK, overview.data)
        self.assertEqual(overview.data["total_users"], 1)
        self.assertEqual(overview.data["pending_access"], 1)
        self.assertEqual(overview.data["active_users"], 0)

        invalid_request = self._request(
            "get", "/api/users/?access_status=unknown", self.super_admin,
        )
        invalid = UserViewSet.as_view({"get": "list"})(invalid_request)
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)

    def test_successful_login_updates_last_login_and_detail_limits_recent_activity(self):
        self.assertIsNone(self.user_a.last_login)
        login_request = self._request(
            "post", "/api/auth/tenant/login/verify-otp/", self.user_a,
        )
        complete_authenticated_login(
            self.user_a,
            login_request,
            organization=self.organization,
            membership=OrganizationUsers.objects.get(
                organization=self.organization,
                user=self.user_a,
            ),
        )
        self.user_a.refresh_from_db()
        self.assertIsNotNone(self.user_a.last_login)

        for index in range(7):
            log_tenant_action(
                organization=self.organization,
                actor_user=self.super_admin,
                action=f"user.test_activity_{index}",
                action_category="user_management",
                target_entity_type="user",
                target_entity_id=self.user_a.user_id,
                target_display="User A",
                result="success",
            )

        detail_request = self._request(
            "get", f"/api/users/{self.user_a.user_id}/", self.super_admin,
        )
        detail = UserViewSet.as_view({"get": "retrieve"})(
            detail_request, pk=self.user_a.user_id,
        )
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        self.assertIsNotNone(detail.data["last_login"])
        self.assertEqual(len(detail.data["recent_activity"]), 5)
        self.assertEqual(
            detail.data["recent_activity"][0]["title"],
            "user.test_activity_6",
        )

    def test_bulk_deactivate_is_partial_and_blocks_self(self):
        request = self._request(
            "post", "/api/users/bulk/deactivate/", self.super_admin,
            {
                "user_ids": [self.super_admin.user_id, self.user_a.user_id, 999999],
                "reason": "Bulk cleanup",
            },
        )
        response = UserViewSet.as_view({"post": "bulk_deactivate"})(request)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["requested_count"], 3)
        self.assertEqual(response.data["succeeded_count"], 1)
        self.assertEqual(response.data["failed_count"], 2)
        self.assertTrue(response.data["partial_success"])
        codes = {item["user_id"]: item["code"] for item in response.data["results"]}
        self.assertEqual(
            codes[self.super_admin.user_id], "SELF_DEACTIVATION_NOT_ALLOWED",
        )
        self.assertEqual(codes[self.user_a.user_id], "USER_DEACTIVATED")
        membership_a = OrganizationUsers.objects.get(
            organization=self.organization, user=self.user_a,
        )
        self.assertEqual(membership_a.access_status, "disabled")

    @patch("api.services.user_access_service._safe_deliver_access_invitation")
    def test_bulk_send_and_resend_invitations_return_per_user_results(self, _delivery):
        membership_a = OrganizationUsers.objects.get(
            organization=self.organization, user=self.user_a,
        )
        membership_a.access_status = "pending_setup"
        membership_a.save(update_fields=["access_status"])
        send_request = self._request(
            "post", "/api/users/bulk/send-invitations/", self.super_admin,
            {"user_ids": [self.user_a.user_id, self.user_b.user_id, 999999]},
        )
        sent = UserViewSet.as_view({"post": "bulk_send_invitations"})(
            send_request,
        )
        self.assertEqual(sent.status_code, status.HTTP_200_OK, sent.data)
        send_codes = {item["user_id"]: item["code"] for item in sent.data["results"]}
        self.assertEqual(send_codes[self.user_a.user_id], "INVITATION_SENT")
        self.assertEqual(send_codes[self.user_b.user_id], "ACCESS_ALREADY_ACTIVE")
        self.assertEqual(send_codes[999999], "NOT_FOUND_OR_OUT_OF_SCOPE")

        resend_request = self._request(
            "post", "/api/users/bulk/resend-invitations/", self.super_admin,
            {"user_ids": [self.user_a.user_id]},
        )
        resent = UserViewSet.as_view({"post": "bulk_resend_invitations"})(
            resend_request,
        )
        self.assertEqual(resent.status_code, status.HTTP_200_OK, resent.data)
        self.assertEqual(resent.data["results"][0]["code"], "INVITATION_RESENT")

    def test_bulk_assign_audience_and_export_are_scope_safe(self):
        assign_request = self._request(
            "post", "/api/users/bulk/assign-audience/", self.super_admin,
            {
                "user_ids": [self.user_a.user_id, self.user_b.user_id],
                "audience_id": self.audience_a.audience_id,
            },
        )
        assigned = UserViewSet.as_view({"post": "bulk_assign_audience"})(
            assign_request,
        )
        self.assertEqual(assigned.status_code, status.HTTP_200_OK, assigned.data)
        codes = {item["user_id"]: item["code"] for item in assigned.data["results"]}
        self.assertEqual(codes[self.user_a.user_id], "ALREADY_ASSIGNED")
        self.assertEqual(codes[self.user_b.user_id], "AUDIENCE_UNIT_MISMATCH")

        export_request = self._request(
            "post", "/api/users/bulk/export/", self.super_admin,
            {"user_ids": [self.user_a.user_id, 999999]},
        )
        exported = UserViewSet.as_view({"post": "bulk_export"})(export_request)
        self.assertEqual(exported.status_code, status.HTTP_200_OK)
        self.assertEqual(exported["X-Exported-Count"], "1")
        self.assertEqual(exported["X-Skipped-Count"], "1")
        self.assertIn(b"User A", exported.content)

    def test_update_transfer_and_audit_contracts(self):
        update_request = self._request(
            "patch", f"/api/users/{self.user_a.user_id}/", self.super_admin,
            {
                "full_name": "Updated User A",
                "email": "updated-a@example.com",
                "matric_or_staff_id": "STU-1",
                "unit_id": self.unit_a.unit_id,
                "audience_ids": [self.audience_a.audience_id],
                "role": "user",
                "status": "active",
                "reason": "Profile correction",
            },
        )
        updated = UserViewSet.as_view({"patch": "partial_update"})(
            update_request, pk=self.user_a.user_id,
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK, updated.data)
        self.assertEqual(updated.data["full_name"], "Updated User A")
        transfer_request = self._request(
            "post", f"/api/users/{self.user_a.user_id}/transfer/",
            self.super_admin,
            {"target_unit_id": self.unit_b.unit_id, "reason": "Programme change"},
        )
        transferred = UserViewSet.as_view({"post": "transfer"})(
            transfer_request, pk=self.user_a.user_id,
        )
        self.assertEqual(transferred.status_code, status.HTTP_200_OK, transferred.data)
        self.assertEqual(transferred.data["new_unit"]["id"], self.unit_b.unit_id)
        self.assertEqual(transferred.data["audiences_removed"][0]["id"], self.audience_a.audience_id)
        audit_request = self._request(
            "get", f"/api/users/{self.user_a.user_id}/audit-logs/",
            self.super_admin,
        )
        audit = UserViewSet.as_view({"get": "audit_logs"})(
            audit_request, pk=self.user_a.user_id,
        )
        actions = {item["action"] for item in audit.data["results"]}
        self.assertIn("user.updated", actions)
        self.assertIn("user.transferred", actions)
        self.assertIn("changes", audit.data["results"][0])

    def test_audience_admin_visibility_is_limited_to_assigned_audience(self):
        audience_role = OrganizationRole.objects.create(
            organization=self.organization, name="Audience Admin", permissions={},
        )
        audience_admin = self._member(
            "audienceadmin@example.com", "Audience Admin", self.unit_a, "ADM-3",
        )
        OrganizationUserRole.objects.create(
            organization=self.organization, user=audience_admin,
            role=audience_role, unit=self.unit_a, audience=self.audience_a,
        )
        request = self._request("get", "/api/users/", audience_admin)
        response = UserViewSet.as_view({"get": "list"})(request)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {item["id"] for item in response.data["results"]}
        self.assertIn(self.user_a.user_id, ids)
        self.assertNotIn(self.user_b.user_id, ids)

    @patch("api.views.user_view.enforce_plan_limit_or_raise")
    def test_new_user_receives_pending_setup_and_can_choose_password(self, _limit):
        request = self._request(
            "post", "/api/users/", self.super_admin,
            {
                "full_name": "Invited User",
                "email": "invited-user@example.com",
                "matric_or_staff_id": "INV-1",
                "unit_id": self.unit_a.unit_id,
                "role": "user",
                "status": "active",
            },
        )
        created = UserViewSet.as_view({"post": "create"})(request)
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertEqual(created.data["access_status"], "pending_setup")
        self.assertFalse(created.data["login_enabled"])
        membership = OrganizationUsers.objects.get(user_id=created.data["id"])
        self.assertFalse(membership.user.has_usable_password())
        invitation = Invitations.objects.get(
            provisioned_membership=membership,
            purpose=Invitations.PURPOSE_USER_ACCESS,
        )

        inspect_request = self.factory.get(
            f"/api/users/account-setup/{invitation.token}/",
        )
        inspected = UserAccountSetupView.as_view()(inspect_request, token=invitation.token)
        self.assertTrue(inspected.data["requires_password"])

        setup_request = self.factory.post(
            f"/api/users/account-setup/{invitation.token}/",
            {
                "password": "SecureAccountPass!2026",
                "password_confirm": "SecureAccountPass!2026",
            },
            format="json",
        )
        completed = UserAccountSetupView.as_view()(setup_request, token=invitation.token)
        self.assertEqual(completed.status_code, status.HTTP_200_OK, completed.data)
        membership.refresh_from_db()
        membership.user.refresh_from_db()
        invitation.refresh_from_db()
        self.assertEqual(membership.access_status, "active")
        self.assertTrue(membership.user.has_usable_password())
        self.assertEqual(invitation.status, Invitations.STATUS_ACCEPTED)
        self.assertTrue(TenantAuditLog.objects.filter(
            organization=self.organization,
            target_entity_id=str(membership.user_id),
            action="user.account_setup_completed",
        ).exists())

    @patch("api.views.user_view.enforce_plan_limit_or_raise")
    def test_existing_synkup_account_accepts_without_password_reset(self, _limit):
        existing = Users.objects.create_user(
            email="existing-global@example.com",
            password="ExistingPass!2026",
            username="existing.global",
        )
        old_password_hash = existing.password
        request = self._request(
            "post", "/api/users/", self.super_admin,
            {
                "full_name": "Existing Account",
                "email": existing.email,
                "matric_or_staff_id": "EXT-1",
                "unit_id": self.unit_a.unit_id,
                "role": "user",
            },
        )
        created = UserViewSet.as_view({"post": "create"})(request)
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertEqual(created.data["access_status"], "pending_invitation")
        membership = OrganizationUsers.objects.get(
            organization=self.organization, user=existing,
        )
        login_request = self.factory.post(
            "/api/auth/tenant/login/",
            HTTP_HOST=f"{self.organization.subdomain}.example.com",
        )
        denied_login, denied_status = start_tenant_login(
            existing.email,
            "ExistingPass!2026",
            login_request,
            subdomain=self.organization.subdomain,
        )
        self.assertEqual(denied_status, status.HTTP_403_FORBIDDEN)
        self.assertEqual(denied_login["code"], "account_setup_required")
        invitation = membership.access_invitations.get(
            purpose=Invitations.PURPOSE_USER_ACCESS,
        )
        setup_request = self.factory.post(
            f"/api/users/account-setup/{invitation.token}/", {}, format="json",
        )
        completed = UserAccountSetupView.as_view()(setup_request, token=invitation.token)
        self.assertEqual(completed.status_code, status.HTTP_200_OK, completed.data)
        existing.refresh_from_db()
        membership.refresh_from_db()
        self.assertEqual(existing.password, old_password_hash)
        self.assertEqual(membership.access_status, "active")

    @patch("api.views.user_view.enforce_plan_limit_or_raise")
    def test_invitation_can_be_revoked_and_resent(self, _limit):
        create_request = self._request(
            "post", "/api/users/", self.super_admin,
            {
                "full_name": "Reinvite User",
                "email": "reinvite@example.com",
                "matric_or_staff_id": "INV-2",
                "unit_id": self.unit_a.unit_id,
            },
        )
        created = UserViewSet.as_view({"post": "create"})(create_request)
        user_id = created.data["id"]
        revoke_request = self._request(
            "post", f"/api/users/{user_id}/revoke-invitation/", self.super_admin,
        )
        revoked = UserViewSet.as_view({"post": "revoke_invitation"})(
            revoke_request, pk=user_id,
        )
        self.assertEqual(revoked.status_code, status.HTTP_200_OK, revoked.data)
        self.assertEqual(revoked.data["access_status"], "invitation_revoked")
        resend_request = self._request(
            "post", f"/api/users/{user_id}/resend-invitation/", self.super_admin,
        )
        resent = UserViewSet.as_view({"post": "resend_invitation"})(
            resend_request, pk=user_id,
        )
        self.assertEqual(resent.status_code, status.HTTP_200_OK, resent.data)
        self.assertEqual(resent.data["access_status"], "pending_setup")
        self.assertEqual(
            OrganizationUsers.objects.get(user_id=user_id)
            .access_invitations.filter(status=Invitations.STATUS_PENDING).count(),
            1,
        )

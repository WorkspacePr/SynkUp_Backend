from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch
from api.models import Organizations, OrganizationUsers, OrganizationRole, OrganizationUserRole, Users, Unit, Invitations
from api.services.invitation_service import create_invitation


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locking")
class ConcurrentDirectoryInvitationTests(TransactionTestCase):
    def test_simultaneous_invites_have_one_directory_record_and_live_token(self):
        org = Organizations.objects.create(name="Race", slug="race", subdomain="race", status="active")
        owner = Users.objects.create_user(email="owner-race@example.com", username="owner-race", password="SafePass123!")
        OrganizationUsers.objects.create(organization=org, user=owner, membership_status="active",
                                         membership_type="owner", is_primary_admin=True)
        admin = OrganizationRole.objects.create(organization=org, name="Super Admin", permissions={})
        role = OrganizationRole.objects.create(organization=org, name="Unit Admin", permissions={})
        OrganizationUserRole.objects.create(organization=org, user=owner, role=admin)
        unit = Unit.objects.create(organization=org, name="Team")
        barrier = Barrier(2)

        def invite():
            close_old_connections()
            try:
                actor = Users.objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                return create_invitation(actor, {
                    "organization_id": org.pk, "invited_email": "race-user@example.com",
                    "invited_role_id": role.pk, "invited_unit_id": unit.pk,
                })[1]
            finally:
                close_old_connections()

        with patch("api.services.invitation_service.enforce_plan_limit_or_raise"), patch(
            "api.services.invitation_service.send_html_email", return_value=True
        ), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: invite(), range(2)))
        self.assertEqual(sorted(results), [201, 400])
        self.assertEqual(OrganizationUsers.objects.filter(organization=org, contact_email="race-user@example.com").count(), 1)
        self.assertEqual(Invitations.objects.filter(organization=org, invited_email="race-user@example.com", status="pending").count(), 1)

from django.test import TestCase
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.models import (AudienceMember, OrganizationAudience, OrganizationRole,
                        OrganizationUserRole, Organizations, OrganizationUsers, Unit, Users)
from api.services.audience_management_service import add_members, set_audience_admins, visible_audiences


class AudienceScopeServiceTests(TestCase):
    def setUp(self):
        self.org = Organizations.objects.create(name='Audience Org', slug='audience-org', subdomain='audience-org', organization_type='School')
        self.other_org = Organizations.objects.create(name='Other Org', slug='other-org', subdomain='other-org', organization_type='School')
        self.unit_a = Unit.objects.create(organization=self.org, name='A')
        self.unit_b = Unit.objects.create(organization=self.org, name='B')
        self.audience_a = OrganizationAudience.objects.create(organization=self.org, unit=self.unit_a, name='A1', audience_type='team')
        self.audience_b = OrganizationAudience.objects.create(organization=self.org, unit=self.unit_b, name='B1', audience_type='team')
        self.super_role = OrganizationRole.objects.create(organization=self.org, name='Super Admin')
        self.unit_role = OrganizationRole.objects.create(organization=self.org, name='Unit Admin')
        self.audience_role = OrganizationRole.objects.create(organization=self.org, name='Audience Admin')
        self.admin = self.member('admin@example.test', self.unit_a)
        OrganizationUserRole.objects.create(organization=self.org, user=self.admin, role=self.unit_role, unit=self.unit_a)
        self.member_a = self.member('membera@example.test', self.unit_a)
        self.member_b = self.member('memberb@example.test', self.unit_b)

    def member(self, email, unit):
        user = Users.objects.create_user(email=email, username=email, password='Pass1234!')
        OrganizationUsers.objects.create(organization=self.org, user=user, unit=unit, contact_email=email, membership_status='active', access_status='active')
        return user

    def test_unit_admin_visibility_and_mutation_are_unit_scoped(self):
        self.assertEqual(list(visible_audiences(self.admin, self.org).values_list('audience_id', flat=True)), [self.audience_a.audience_id])
        with self.assertRaises(PermissionDenied):
            add_members(audience=self.audience_b, actor=self.admin, user_ids=[self.member_b.user_id])

    def test_members_and_admins_must_be_same_unit_and_not_duplicate(self):
        with self.assertRaises(ValidationError):
            add_members(audience=self.audience_a, actor=self.admin, user_ids=[self.member_b.user_id])
        add_members(audience=self.audience_a, actor=self.admin, user_ids=[self.member_a.user_id])
        with self.assertRaises(ValidationError):
            add_members(audience=self.audience_a, actor=self.admin, user_ids=[self.member_a.user_id])
        set_audience_admins(audience=self.audience_a, actor=self.admin, user_ids=[self.member_a.user_id])
        with self.assertRaises(ValidationError):
            set_audience_admins(audience=self.audience_a, actor=self.admin, user_ids=[self.member_a.user_id])

    def test_archived_audience_rejects_writes(self):
        self.audience_a.is_archived = True; self.audience_a.save()
        with self.assertRaises(ValidationError):
            add_members(audience=self.audience_a, actor=self.admin, user_ids=[self.member_a.user_id])

from unittest.mock import patch

from rest_framework import status
from rest_framework.test import APITestCase

from api.models import (
    AudienceMember,
    OrganizationAudience,
    OrganizationRole,
    OrganizationUserRole,
    OrganizationUsers,
    Organizations,
    Unit,
    Users,
)


class V1AudienceManagementAPITests(APITestCase):
    list_url = '/api/v1/audiences/'

    def setUp(self):
        self.organization = Organizations.objects.create(
            name='Audience API Tenant', slug='audience-api-tenant',
            subdomain='audience-api-tenant', status='active',
        )
        self.other_organization = Organizations.objects.create(
            name='Foreign Tenant', slug='foreign-audience-tenant',
            subdomain='foreign-audience-tenant', status='active',
        )
        self.unit_one = Unit.objects.create(organization=self.organization, name='Computer Science')
        self.unit_two = Unit.objects.create(organization=self.organization, name='Law')
        self.foreign_unit = Unit.objects.create(organization=self.other_organization, name='Foreign Unit')
        self.super_role = OrganizationRole.objects.create(organization=self.organization, name='Super Admin')
        self.unit_role = OrganizationRole.objects.create(organization=self.organization, name='Unit Admin')
        self.audience_role = OrganizationRole.objects.create(
            organization=self.organization, name='Audience Admin',
            permissions={'manage_audience_members': True},
        )
        self.foreign_audience_role = OrganizationRole.objects.create(
            organization=self.other_organization, name='Audience Admin',
        )
        self.super_admin = self._user('super@audience.test', self.organization, None)
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.super_admin, role=self.super_role,
        )
        self.unit_admin = self._user('unit@audience.test', self.organization, self.unit_one)
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.unit_admin, role=self.unit_role, unit=self.unit_one,
        )
        self.member_one = self._user('member1@audience.test', self.organization, self.unit_one, 'Jane', 'Doe')
        self.member_two = self._user('member2@audience.test', self.organization, self.unit_one, 'John', 'User')
        self.other_unit_member = self._user('law@audience.test', self.organization, self.unit_two)
        self.foreign_member = self._user('foreign@audience.test', self.other_organization, self.foreign_unit)
        self.audience = OrganizationAudience.objects.create(
            organization=self.organization, unit=self.unit_one,
            name='Existing Audience', audience_type='class', expected_member_count=20,
        )

    def _user(self, email, organization, unit, first_name=None, last_name=None):
        user = Users.objects.create_user(
            email=email, username=email, password='pass',
            first_name=first_name, last_name=last_name,
        )
        OrganizationUsers.objects.create(
            organization=organization, user=user, unit=unit,
            display_name=' '.join(filter(None, [first_name, last_name])) or None,
            membership_status='active', access_status='active', is_active=True,
        )
        return user

    def _detail_url(self, audience=None):
        return f'/api/v1/audiences/{(audience or self.audience).audience_id}/'

    @patch('api.views.v1_audience_management_view.enforce_plan_limit_or_raise')
    def test_super_admin_atomic_create_assigns_existing_members_and_admins(self, _limit):
        self.client.force_authenticate(self.super_admin)
        response = self.client.post(self.list_url, {
            'name': 'CSC 201', 'audience_type': 'class', 'unit_id': self.unit_one.unit_id,
            'description': 'Second year', 'expected_member_count': 150,
            'initial_member_ids': [self.member_one.user_id, self.member_two.user_id],
            'admin_user_ids': [self.member_one.user_id],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        audience = OrganizationAudience.objects.get(name='CSC 201')
        self.assertEqual(AudienceMember.objects.filter(audience=audience, is_active=True).count(), 2)
        self.assertTrue(OrganizationUserRole.objects.filter(
            organization=self.organization, audience=audience,
            user=self.member_one, role=self.audience_role,
        ).exists())

    @patch('api.views.v1_audience_management_view.enforce_plan_limit_or_raise')
    def test_invalid_initial_user_rolls_back_entire_audience_creation(self, _limit):
        self.client.force_authenticate(self.super_admin)
        response = self.client.post(self.list_url, {
            'name': 'Atomic Failure', 'audience_type': 'team', 'unit_id': self.unit_one.unit_id,
            'initial_member_ids': [self.member_one.user_id, self.other_unit_member.user_id],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(OrganizationAudience.objects.filter(name='Atomic Failure').exists())

    @patch('api.views.v1_audience_management_view.enforce_plan_limit_or_raise')
    def test_unit_admin_scope_and_cross_unit_assignment_are_enforced(self, _limit):
        self.client.force_authenticate(self.unit_admin)
        allowed = self.client.post(self.list_url, {
            'name': 'Unit Audience', 'audience_type': 'team', 'unit_id': self.unit_one.unit_id,
        }, format='json')
        denied = self.client.post(self.list_url, {
            'name': 'Law Audience', 'audience_type': 'team', 'unit_id': self.unit_two.unit_id,
        }, format='json')
        rejected_user = self.client.post(
            f'/api/v1/audiences/{self.audience.audience_id}/members/',
            {'user_ids': [self.other_unit_member.user_id]}, format='json',
        )
        self.assertEqual(allowed.status_code, status.HTTP_201_CREATED)
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(rejected_user.status_code, status.HTTP_200_OK)
        self.assertEqual(rejected_user.data['rejected'][0]['user_id'], self.other_unit_member.user_id)

    def test_cross_organization_user_is_rejected(self):
        self.client.force_authenticate(self.super_admin)
        response = self.client.post(
            f'/api/v1/audiences/{self.audience.audience_id}/members/',
            {'user_ids': [self.foreign_member.user_id]}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['rejected'][0]['user_id'], self.foreign_member.user_id)
        self.assertFalse(AudienceMember.objects.filter(
            audience=self.audience, user=self.foreign_member
        ).exists())

    def test_idempotent_member_assignment_and_eligible_users_are_unit_scoped(self):
        self.client.force_authenticate(self.super_admin)
        url = f'/api/v1/audiences/{self.audience.audience_id}/members/'
        first = self.client.post(url, {'user_ids': [self.member_one.user_id]}, format='json')
        second = self.client.post(url, {'user_ids': [self.member_one.user_id]}, format='json')
        eligible = self.client.get(
            f'/api/v1/units/{self.unit_one.unit_id}/audience-eligible-users/',
            {'audience_id': self.audience.audience_id, 'assignment_type': 'member', 'exclude_assigned': 'true'},
        )
        self.assertEqual(first.data['assigned'], [self.member_one.user_id])
        self.assertEqual(second.data['already_assigned'], [self.member_one.user_id])
        returned_ids = {item['id'] for item in eligible.data['results']}
        self.assertIn(self.member_two.user_id, returned_ids)
        self.assertNotIn(self.member_one.user_id, returned_ids)
        self.assertNotIn(self.other_unit_member.user_id, returned_ids)

    def test_audience_admin_can_view_and_manage_members_but_not_admins_or_create(self):
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.member_one,
            role=self.audience_role, unit=self.unit_one, audience=self.audience,
        )
        self.client.force_authenticate(self.member_one)
        listing = self.client.get(self.list_url)
        member_add = self.client.post(
            f'/api/v1/audiences/{self.audience.audience_id}/members/',
            {'user_ids': [self.member_two.user_id]}, format='json',
        )
        admin_add = self.client.post(
            f'/api/v1/audiences/{self.audience.audience_id}/admins/',
            {'user_ids': [self.member_two.user_id]}, format='json',
        )
        create = self.client.post(self.list_url, {
            'name': 'Denied', 'audience_type': 'team', 'unit_id': self.unit_one.unit_id,
        }, format='json')
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(listing.data['count'], 1)
        self.assertEqual(member_add.status_code, status.HTTP_200_OK)
        self.assertEqual(admin_add.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(create.status_code, status.HTTP_403_FORBIDDEN)

    def test_promote_member_and_remove_one_admin_scope_without_losing_other_roles(self):
        other_audience = OrganizationAudience.objects.create(
            organization=self.organization, unit=self.unit_one,
            name='Other Audience', audience_type='team',
        )
        AudienceMember.objects.create(audience=self.audience, user=self.member_one)
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.member_one,
            role=self.unit_role, unit=self.unit_one,
        )
        OrganizationUserRole.objects.create(
            organization=self.organization, user=self.member_one,
            role=self.audience_role, unit=self.unit_one, audience=other_audience,
        )
        self.client.force_authenticate(self.super_admin)
        promote = self.client.post(
            f'/api/v1/audiences/{self.audience.audience_id}/admins/',
            {'user_ids': [self.member_one.user_id]}, format='json',
        )
        remove = self.client.delete(
            f'/api/v1/audiences/{self.audience.audience_id}/admins/{self.member_one.user_id}/'
        )
        self.assertEqual(promote.status_code, status.HTTP_200_OK)
        self.assertEqual(remove.status_code, status.HTTP_204_NO_CONTENT)
        self.assertTrue(OrganizationUserRole.objects.filter(
            organization=self.organization, user=self.member_one,
            role=self.audience_role, audience=other_audience,
        ).exists())
        self.assertTrue(OrganizationUserRole.objects.filter(
            organization=self.organization, user=self.member_one,
            role=self.unit_role, unit=self.unit_one,
        ).exists())

    def test_archived_audience_rejects_assignment_mutations(self):
        self.audience.is_archived = True
        self.audience.is_active = False
        self.audience.save()
        self.client.force_authenticate(self.super_admin)
        members = self.client.post(
            f'/api/v1/audiences/{self.audience.audience_id}/members/',
            {'user_ids': [self.member_one.user_id]}, format='json',
        )
        admins = self.client.post(
            f'/api/v1/audiences/{self.audience.audience_id}/admins/',
            {'user_ids': [self.member_one.user_id]}, format='json',
        )
        self.assertEqual(members.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(admins.status_code, status.HTTP_409_CONFLICT)

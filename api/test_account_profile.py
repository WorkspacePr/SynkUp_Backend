from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from api.models import OrganizationSubscription, Plan, OrganizationRole, OrganizationUserRole, OrganizationUsers, Organizations, Users


class AccountProfileTests(APITestCase):
    url = '/api/settings/account/profile/'

    def setUp(self):
        self.org = Organizations.objects.create(name='Profile tenant', slug='profile', subdomain='profile', organization_type='Business')
        plan, _ = Plan.objects.get_or_create(plan='profile-test', defaults={'amount_monthly': 0, 'amount_yearly': 0})
        OrganizationSubscription.objects.create(organization=self.org, plan=plan, status='active')
        self.user = Users.objects.create_user(email='profile@example.com', username='profile', first_name='Original', last_name='Name', password='Pass12345!')
        self.other = Users.objects.create_user(email='other@example.com', username='other', first_name='Other', last_name='Person')
        self.membership = OrganizationUsers.objects.create(organization=self.org, user=self.user, is_active=True, membership_status='active', access_status='active')
        self.authenticate()

    def authenticate(self):
        token = AccessToken.for_user(self.user)
        token['current_organization_id'] = self.org.pk
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def assign_role(self, name):
        OrganizationUserRole.objects.filter(user=self.user).delete()
        role, _ = OrganizationRole.objects.get_or_create(organization=self.org, name=name)
        OrganizationUserRole.objects.create(organization=self.org, user=self.user, role=role)

    def test_each_admin_can_edit_own_profile_and_settings_reflects_save(self):
        for role in ['Super Admin', 'Unit Admin', 'Audience Admin']:
            with self.subTest(role=role):
                self.assign_role(role)
                response = self.client.patch(self.url, {'first_name': '  Jane  ', 'last_name': ' Doe '}, format='json')
                self.assertEqual(response.status_code, 200, response.data)
                expected = {'user_id': self.user.pk, 'email': self.user.email, 'first_name': 'Jane', 'last_name': 'Doe', 'full_name': 'Jane Doe'}
                self.assertEqual(response.data, expected)
                self.user.refresh_from_db()
                self.assertEqual((self.user.first_name, self.user.last_name), ('Jane', 'Doe'))
                self.assertEqual(self.client.get('/api/settings/').data['current_user'], expected)
                self.other.refresh_from_db()
                self.assertEqual(self.other.first_name, 'Other')

    def test_partial_updates_preserve_unsupplied_fields(self):
        for field, value, full_name in [('first_name', 'Jane', 'Jane Name'), ('last_name', 'Doe', 'Jane Doe')]:
            response = self.client.patch(self.url, {field: value}, format='json')
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data['full_name'], full_name)
            self.assertEqual(self.client.get('/api/settings/').data['current_user'], response.data)

    def test_unauthenticated_rejected(self):
        self.client.credentials()
        self.assertEqual(self.client.patch(self.url, {'first_name': 'Jane'}, format='json').status_code, 401)

    def test_inactive_or_missing_membership_rejected(self):
        for changes in [{'is_active': False}, {'membership_status': 'inactive'}, {'access_status': 'suspended'}]:
            with self.subTest(changes=changes):
                OrganizationUsers.objects.filter(pk=self.membership.pk).update(is_active=True, membership_status='active', access_status='active')
                OrganizationUsers.objects.filter(pk=self.membership.pk).update(**changes)
                self.assertEqual(self.client.patch(self.url, {'first_name': 'Jane'}, format='json').status_code, 403)
        self.membership.delete()
        self.assertEqual(self.client.patch(self.url, {'first_name': 'Jane'}, format='json').status_code, 403)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Original')

    def test_invalid_names_are_field_specific_and_atomic(self):
        for field in ['first_name', 'last_name']:
            for value in ['', '   ', None, 123, 1.5, True, [], {}, 'x' * 151]:
                with self.subTest(field=field, value=value):
                    payload = {'first_name': 'Valid', 'last_name': 'Valid', field: value}
                    response = self.client.patch(self.url, payload, format='json')
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(field, str(response.data))
                    self.user.refresh_from_db()
                    self.assertEqual((self.user.first_name, self.user.last_name), ('Original', 'Name'))

    def test_empty_and_non_object_requests_rejected(self):
        for payload in [{}, [], ['Jane'], 'Jane']:
            response = self.client.patch(self.url, payload, format='json')
            self.assertEqual(response.status_code, 400, response.data)

    def test_names_at_limit_accepted_after_trimming(self):
        response = self.client.patch(self.url, {'first_name': ' ' + 'x' * 150 + ' ', 'last_name': 'y' * 150}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['first_name'], 'x' * 150)

    def test_target_and_privilege_fields_rejected_without_mutation(self):
        self.assign_role('Audience Admin')
        original_password = self.user.password
        for field in ['user_id', 'id', 'user', 'email', 'password', 'role', 'permissions', 'organization', 'organisation', 'organization_id', 'membership', 'unit_scope', 'audience_scope', 'is_active', 'account_status', 'is_superuser', 'is_staff']:
            with self.subTest(field=field):
                response = self.client.patch(self.url, {'first_name': 'Changed', field: self.other.pk}, format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, str(response.data))
        self.user.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Original')
        self.assertEqual(self.other.first_name, 'Other')
        self.assertEqual(self.user.email, 'profile@example.com')
        self.assertEqual(self.user.password, original_password)
        self.assertFalse(self.user.is_superuser)
        self.assertFalse(self.user.is_staff)
        self.assertEqual(list(OrganizationUserRole.objects.filter(user=self.user).values_list('role__name', flat=True)), ['Audience Admin'])

    def test_query_target_cannot_change_another_user(self):
        response = self.client.patch(f'{self.url}?user_id={self.other.pk}', {'first_name': 'Jane'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['user_id'], self.user.pk)
        self.other.refresh_from_db()
        self.assertEqual(self.other.first_name, 'Other')

    def test_organization_profile_still_requires_super_admin(self):
        for role in ['Unit Admin', 'Audience Admin']:
            self.assign_role(role)
            response = self.client.patch('/api/settings/organization/', {'name': 'Changed'}, format='json')
            self.assertEqual(response.status_code, 403, response.data)
        self.org.refresh_from_db()
        self.assertEqual(self.org.name, 'Profile tenant')
        self.assign_role('Super Admin')
        response = self.client.patch('/api/settings/organization/', {'name': 'Changed'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_profile_update_is_audited(self):
        from unittest.mock import patch
        with patch('api.views.tenant_settings_view.log_tenant_action') as logger:
            response = self.client.patch(self.url, {'first_name': 'Jane'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        details = logger.call_args.kwargs
        self.assertEqual(details['actor_user'].pk, self.user.pk)
        self.assertEqual(details['organization'], self.org)
        self.assertEqual(details['target_entity_type'], 'user')
        self.assertEqual(details['target_entity_id'], self.user.pk)
        self.assertEqual(details['before_data']['first_name'], 'Original')
        self.assertEqual(details['after_data'], response.data)

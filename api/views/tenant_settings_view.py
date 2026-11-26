"""Tenant Settings APIs.  Tenant identity always comes from request context."""
import secrets
from urllib.parse import quote

from django.contrib.auth import password_validation
from django.contrib.auth.hashers import check_password, make_password
from django.core.validators import validate_email
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from datetime import timedelta
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from api.permissions import IsActiveTenantMember, IsTenantSuperAdmin
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.response import Response

from api.models import LoginSessions, OrganizationUsers, PendingEmailChange, Users
from api.permissions import user_can_update_onboarding
from api.settings_serializers import AccountProfileUpdateSerializer
from api.services.audit_service import log_tenant_action
from api.services.auth_service import get_tenant_access_summary, request_tenant_password_reset
from api.services.tenant_context_service import require_tenant_context
from api.utils.emailing import send_html_email
from api.docs.settings_docs import (
    settings_bootstrap_docs, organization_settings_patch_docs, email_change_request_docs,
    email_change_confirm_docs, password_change_docs, password_reset_docs, account_profile_patch_docs,
)


def _mask(email):
    local, _, domain = email.partition('@')
    return (local[:1] + '***@' + domain) if domain else '***'


def _org_data(organization):
    primary = OrganizationUsers.objects.filter(organization=organization, is_primary_admin=True,
        is_active=True, membership_status='active').select_related('user').first()
    return {'organization_id': organization.organization_id, 'name': organization.name,
            'primary_admin_email': primary.user.email if primary else None,
            'subdomain': organization.subdomain, 'status': organization.status}


def _audit(request, organization, action, result='success', **kwargs):
    log_tenant_action(organization=organization, actor_user=request.user, action=action,
        action_category='settings', target_entity_type=kwargs.pop('target_entity_type', 'organization'),
        target_entity_id=kwargs.pop('target_entity_id', organization.organization_id),
        target_display=kwargs.pop('target_display', organization.name), result=result, request=request, **kwargs)


def _current_user_data(user):
    return {
        'user_id': user.user_id, 'email': user.email,
        'first_name': user.first_name, 'last_name': user.last_name,
        'full_name': ' '.join(x for x in [user.first_name, user.last_name] if x).strip(),
    }


class AccountProfileView(APIView):
    permission_classes = [IsAuthenticated, IsActiveTenantMember]

    @account_profile_patch_docs
    def patch(self, request):
        organization = require_tenant_context(request)
        serializer = AccountProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user = Users.objects.select_for_update().get(pk=request.user.pk)
            before = _current_user_data(user)
            for field, value in serializer.validated_data.items():
                setattr(user, field, value)
            user.save(update_fields=[*serializer.validated_data, 'updated_at'])
            user.refresh_from_db()
            after = _current_user_data(user)
            _audit(request, organization, 'Updated account profile',
                   target_entity_type='user', target_entity_id=user.user_id,
                   target_display=user.email, before_data=before, after_data=after)
        return Response(after)


class TenantSettingsView(APIView):
    permission_classes = [IsAuthenticated, IsActiveTenantMember]

    @settings_bootstrap_docs
    def get(self, request):
        organization = require_tenant_context(request)
        membership = request.organization_membership
        access = get_tenant_access_summary(request.user, organization, membership)
        roles = access['roles']
        return Response({'organization': _org_data(organization), 'current_user': _current_user_data(request.user), 'access': {**access, 'effective_role': roles[0] if roles else None},
        'attendance_policy': {'dynamic_qr_only': True, 'members_only_check_in': True,
                              'online_validation_only': True, 'configurable': False}})


class OrganizationSettingsView(APIView):
    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]

    @organization_settings_patch_docs
    def patch(self, request):
        organization = require_tenant_context(request)
        allowed = {'name', 'primary_admin_email'}
        unknown = set(request.data) - allowed
        if unknown: raise ValidationError({field: 'Unknown field.' for field in unknown})
        if not user_can_update_onboarding(request.user, organization):
            _audit(request, organization, 'Denied organization settings update', 'denied', reason='Organization-wide admin required')
            raise PermissionDenied('You do not have permission to update organization settings.')
        if not request.data: raise ValidationError({'non_field_errors': ['At least one field is required.']})
        with transaction.atomic():
            organization = type(organization).objects.select_for_update().get(pk=organization.pk)
            before = _org_data(organization)
            if 'name' in request.data:
                name = str(request.data['name']).strip()
                if not name: raise ValidationError({'name': ['This field may not be blank.']})
                if len(name) > 255: raise ValidationError({'name': ['Ensure this field has no more than 255 characters.']})
                organization.name = name
            if 'primary_admin_email' in request.data:
                email = request.data['primary_admin_email']
                if email is None or not str(email).strip():
                    raise ValidationError({'primary_admin_email': ['A primary administrator is required.']})
                email = str(email).strip().lower()
                try: validate_email(email)
                except Exception: raise ValidationError({'primary_admin_email': ['Enter a valid email address.']})
                primary = OrganizationUsers.objects.select_for_update().filter(organization=organization,
                    user__email__iexact=email, user__is_active=True, is_active=True, membership_status='active',
                    membership_type__in=['owner', 'admin']).first()
                if not primary: raise ValidationError({'primary_admin_email': ['Must belong to an active administrator in this organization.']})
                OrganizationUsers.objects.filter(organization=organization, is_primary_admin=True).update(is_primary_admin=False)
                primary.is_primary_admin = True
                primary.save(update_fields=['is_primary_admin'])
            organization.save()
            after = _org_data(organization)
        _audit(request, organization, 'Updated organization settings', before_data=before, after_data=after)
        return Response(after)


class EmailChangeView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'settings_email_change'

    @email_change_request_docs
    def post(self, request):
        organization = require_tenant_context(request)
        if set(request.data) - {'new_email', 'current_password'}: raise ValidationError({'non_field_errors': ['Unknown field.']})
        new_email = str(request.data.get('new_email') or '').strip().lower()
        try: validate_email(new_email)
        except Exception: raise ValidationError({'new_email': ['Enter a valid email address.']})
        if not request.user.check_password(request.data.get('current_password') or ''):
            raise ValidationError({'current_password': ['Unable to verify current password.']})
        token = secrets.token_urlsafe(32)
        now = timezone.now()
        with transaction.atomic():
            PendingEmailChange.objects.filter(user=request.user, organization=organization, used_at__isnull=True, cancelled_at__isnull=True).update(cancelled_at=now)
            # Generic response is retained for conflicts; never send a token in an API response.
            if not Users.objects.filter(email__iexact=new_email).exclude(pk=request.user.pk).exists() and new_email != request.user.email.lower():
                pending = PendingEmailChange.objects.create(user=request.user, organization=organization, old_email=request.user.email,
                    new_email=new_email, token_hash=make_password(token), expires_at=now + timedelta(minutes=30))
                base_url = getattr(settings, 'FRONTEND_URL', 'http://localhost:3000').rstrip('/')
                confirmation_url = base_url + '/settings/email-change/confirm?token=' + quote(token)
                send_html_email('Confirm your email address change', new_email,
                    '<p>Confirm your email change:</p><p><a href="%s">Confirm email change</a></p>' % confirmation_url,
                    'Confirm your email change: ' + confirmation_url)
                _audit(request, organization, 'Requested account email change', target_entity_type='user', target_entity_id=request.user.user_id,
                    target_display=request.user.email, metadata={'pending_email': _mask(new_email), 'email_change_id': pending.pk})
        return Response({'message': 'If the address can be used, we sent a verification link.', 'pending_email': _mask(new_email),
                         'expires_at': (now + timedelta(minutes=30)).isoformat()})


class EmailChangeConfirmView(APIView):
    permission_classes = [IsAuthenticated]

    @email_change_confirm_docs
    def post(self, request):
        organization = require_tenant_context(request)
        token = request.data.get('token')
        if not token or set(request.data) != {'token'}: raise ValidationError({'token': ['A verification token is required.']})
        with transaction.atomic():
            candidates = PendingEmailChange.objects.select_for_update().filter(user=request.user, organization=organization, used_at__isnull=True, cancelled_at__isnull=True)
            pending = next((item for item in candidates if item.expires_at > timezone.now() and check_password(token, item.token_hash)), None)
            if not pending: raise ValidationError({'token': ['Invalid or expired verification token.']})
            if Users.objects.filter(email__iexact=pending.new_email).exclude(pk=request.user.pk).exists():
                raise ValidationError({'token': ['This email address can no longer be used.']})
            request.user.email = pending.new_email
            request.user.save(update_fields=['email', 'updated_at'])
            pending.used_at = timezone.now(); pending.save(update_fields=['used_at'])
            LoginSessions.objects.filter(user=request.user, logout_time__isnull=True).update(logout_time=timezone.now().isoformat())
        _audit(request, organization, 'Confirmed account email change', target_entity_type='user', target_entity_id=request.user.user_id, metadata={'new_email': _mask(request.user.email)})
        return Response({'message': 'Email address updated successfully.'})


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]
    @password_change_docs
    def post(self, request):
        organization = require_tenant_context(request)
        required = {'current_password', 'new_password', 'new_password_confirm'}
        if set(request.data) != required: raise ValidationError({'non_field_errors': ['current_password, new_password and new_password_confirm are required.']})
        if not request.user.check_password(request.data['current_password']): raise ValidationError({'current_password': ['Unable to verify current password.']})
        if request.data['new_password'] != request.data['new_password_confirm']: raise ValidationError({'new_password_confirm': ['Passwords do not match.']})
        try: password_validation.validate_password(request.data['new_password'], request.user)
        except Exception as exc: raise ValidationError({'new_password': list(getattr(exc, 'messages', ['Password is not valid.']))})
        request.user.set_password(request.data['new_password']); request.user.save(update_fields=['password', 'password_changed_at', 'updated_at'])
        LoginSessions.objects.filter(user=request.user, logout_time__isnull=True).update(logout_time=timezone.now().isoformat())
        _audit(request, organization, 'Changed account password', target_entity_type='user', target_entity_id=request.user.user_id)
        return Response({'message': 'Password updated successfully.'})


class PasswordResetView(APIView):
    permission_classes = [IsAuthenticated]
    @password_reset_docs
    def post(self, request):
        organization = require_tenant_context(request)
        result = request_tenant_password_reset(request.user.email, organization.subdomain, request)
        _audit(request, organization, 'Requested account password reset', target_entity_type='user', target_entity_id=request.user.user_id)
        return Response(result)

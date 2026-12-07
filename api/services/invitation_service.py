import secrets
import logging
from datetime import timedelta
from html import escape
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from api.models import (
    ActivityLogs,
    Invitations,
    OrganizationAudience,
    OrganizationRole,
    OrganizationUserRole,
    OrganizationUsers,
    Organizations,
    Unit,
    Users,
)
from api.permissions import (
    TENANT_AUDIENCE_ADMIN,
    TENANT_MEMBER,
    TENANT_READ_ONLY_ADMIN,
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    can_assign_organization_role,
    ensure_active_membership,
    get_active_membership,
    user_has_organization_role,
)
from api.services.organization_service import build_unique_username
from api.services.audit_service import log_tenant_action
from api.services.plan_enforcement_service import (
    PlanEnforcementError,
    enforce_plan_limit_or_raise,
)
from api.utils.emailing import send_html_email

logger = logging.getLogger(__name__)


def deliver_invitation(invitation, actor, request=None):
    """Send a membership invite, preserving its token for safe retries."""
    base = settings.FRONTEND_URL.rstrip('/')
    path = getattr(settings, 'FRONTEND_INVITATION_PATH', '/invitations/accept').strip('/')
    link = f"{base}/{path}?token={quote(invitation.token, safe='')}"
    organization_name = invitation.organization.name
    text = (
        f"You have been invited to join {organization_name} on SynkUp as "
        f"{invitation.invited_role.name}.\n\nAccept your invitation: {link}\n\n"
        f"This link expires on {invitation.expires_at.isoformat()}."
    )
    html = (
        f"<p>You have been invited to join {escape(organization_name)} on SynkUp "
        f"as {escape(invitation.invited_role.name)}.</p>"
        f'<p><a href="{escape(link, quote=True)}">Accept invitation</a></p>'
        f"<p>This link expires on {escape(invitation.expires_at.isoformat())}.</p>"
    )
    try:
        delivered = send_html_email(
            f"Invitation to join {organization_name} on SynkUp",
            invitation.invited_email, html, text,
        )
    except Exception:
        logger.exception('Invitation email provider failed for invitation %s', invitation.pk)
        delivered = False
    invitation.delivery_status = 'sent' if delivered else 'failed'
    invitation.delivery_error = None if delivered else 'Email provider did not accept the message.'
    if delivered:
        invitation.sent_at = timezone.now()
    invitation.save(update_fields=['delivery_status', 'delivery_error', 'sent_at', 'updated_at'])
    log_tenant_action(
        organization=invitation.organization, actor_user=actor,
        action='invitation.sent' if delivered else 'invitation.delivery_failed',
        action_category='invitation', target_entity_type='invitation',
        target_entity_id=invitation.pk, target_display=invitation.invited_email,
        unit=invitation.invited_unit, audience=invitation.invited_audience,
        result='success' if delivered else 'failed',
        reason=invitation.delivery_error, request=request,
    )
    return delivered


def resend_invitation(invitation, actor, request=None):
    if invitation.purpose != Invitations.PURPOSE_MEMBERSHIP:
        return {'error': 'This invitation cannot be resent here.'}, 400
    if invitation.status != Invitations.STATUS_PENDING or invitation.is_expired:
        return {'error': 'Only unexpired pending invitations can be resent.'}, 400
    if not can_revoke_invitation(actor, invitation):
        return {'error': 'You do not have permission to resend this invitation.'}, 403
    if not deliver_invitation(invitation, actor, request=request):
        return {'error': 'Invitation email could not be sent. The pending invitation can be retried.', 'invite_id': invitation.pk}, 502
    return invitation, 200


def expire_stale_invitations():
    now = timezone.now()
    return Invitations.objects.filter(
        status=Invitations.STATUS_PENDING,
        expires_at__lte=now
    ).update(status=Invitations.STATUS_EXPIRED)


def get_user_invitation_queryset(user):
    expire_stale_invitations()
    user_orgs = OrganizationUsers.objects.filter(
        user=user,
        membership_status='active',
        is_active=True
    ).values_list('organization_id', flat=True)

    return Invitations.objects.filter(
        Q(organization_id__in=user_orgs) |
        Q(invited_by=user) |
        Q(invited_email__iexact=user.email)
    ).select_related(
        'organization',
        'invited_by',
        'invited_role',
        'invited_unit',
        'invited_audience',
        'revoked_by',
    )


def _resolve_invitation_targets(data):
    organization = Organizations.objects.filter(
        organization_id=data['organization_id']
    ).first()
    if not organization:
        return None, None, None, None, {"organization_id": "Organization not found."}

    invited_role = OrganizationRole.objects.filter(
        pk=data['invited_role_id']
    ).select_related('organization').first()
    if not invited_role:
        return None, None, None, None, {"invited_role_id": "Role not found."}

    invited_unit = None
    invited_unit_id = data.get('invited_unit_id')
    if invited_unit_id:
        invited_unit = Unit.objects.filter(unit_id=invited_unit_id).first()
        if not invited_unit:
            return None, None, None, None, {"invited_unit_id": "Unit not found."}

    invited_audience = None
    invited_audience_id = data.get('invited_audience_id')
    if invited_audience_id:
        invited_audience = OrganizationAudience.objects.filter(
            audience_id=invited_audience_id
        ).first()
        if not invited_audience:
            return None, None, None, None, {"invited_audience_id": "Audience not found."}

    return organization, invited_role, invited_unit, invited_audience, None


def _validate_inviter_scope(inviter, organization, invited_role, invited_unit, invited_audience):
    if invited_role.organization_id != organization.organization_id:
        return {"invited_role_id": "Invited role must belong to the same organization."}, 400

    if invited_unit and invited_unit.organization_id != organization.organization_id:
        return {"invited_unit_id": "Invited unit must belong to the same organization."}, 400

    if invited_audience and invited_audience.organization_id != organization.organization_id:
        return {"invited_audience_id": "Invited audience must belong to the same organization."}, 400

    if invited_audience and invited_unit and invited_audience.unit_id != invited_unit.unit_id:
        return {"invited_audience_id": "Invited audience must belong to the invited unit."}, 400

    if not ensure_active_membership(inviter, organization):
        return {"error": "You are not an active member of this organization."}, 403

    role_name = invited_role.name
    membership = get_active_membership(inviter, organization=organization)
    is_primary_admin = bool(getattr(membership, "is_primary_admin", False))

    if user_has_organization_role(inviter, organization, {TENANT_UNIT_ADMIN}, unit=invited_unit):
        if not invited_unit:
            return {"invited_unit_id": "Unit Admin invites must target a unit."}, 400
        if role_name not in {TENANT_AUDIENCE_ADMIN, TENANT_MEMBER}:
            return {"error": "Unit Admin can only invite Audience Admin or Member within their assigned unit."}, 403
        if role_name == TENANT_AUDIENCE_ADMIN and not invited_audience:
            return {"invited_audience_id": "Audience Admin invites must target an audience."}, 400
        if not can_assign_organization_role(
            inviter,
            organization,
            role_name,
            unit=invited_unit,
            audience=invited_audience
        ):
            return {"error": "You cannot invite users into that role."}, 403
        return None, None

    if user_has_organization_role(inviter, organization, {TENANT_AUDIENCE_ADMIN}, unit=invited_unit, audience=invited_audience):
        if not invited_unit or not invited_audience:
            return {"error": "Audience Admin invites must target a unit and audience."}, 400
        if role_name != TENANT_MEMBER:
            return {"error": "Audience Admin can only invite Members."}, 403
        return None, None

    if role_name == TENANT_SUPER_ADMIN and (invited_unit or invited_audience):
        return {"invited_role_id": "Super Admin invite must be organization-wide."}, 400

    if role_name == TENANT_UNIT_ADMIN and not invited_unit:
        return {"invited_unit_id": "Unit Admin invites must target a unit."}, 400

    if role_name == TENANT_AUDIENCE_ADMIN:
        if not invited_unit:
            return {"invited_unit_id": "Audience Admin invites must target a unit."}, 400
        if not invited_audience:
            return {"invited_audience_id": "Audience Admin invites must target an audience."}, 400

    if is_primary_admin:
        return None, None

    if user_has_organization_role(inviter, organization, {TENANT_SUPER_ADMIN}):
        if not can_assign_organization_role(
            inviter,
            organization,
            role_name,
            unit=invited_unit,
            audience=invited_audience
        ):
            return {"error": "You cannot invite users into that role."}, 403
        return None, None

    return {"error": "You do not have permission to invite users in this scope."}, 403


@transaction.atomic
def create_invitation(inviter, validated_data, request=None):
    organization, invited_role, invited_unit, invited_audience, lookup_error = _resolve_invitation_targets(validated_data)
    if lookup_error:
        return lookup_error, 400

    error, status_code = _validate_inviter_scope(
        inviter,
        organization,
        invited_role,
        invited_unit,
        invited_audience
    )
    if error:
        log_tenant_action(
            organization=organization,
            actor_user=inviter,
            action=f"Denied invitation for {validated_data.get('invited_email', '').strip().lower()}",
            action_category="invitation",
            target_entity_type="invitation",
            target_display=validated_data.get('invited_email'),
            unit=invited_unit,
            audience=invited_audience,
            result="denied",
            reason=next(iter(error.values())) if isinstance(error, dict) else str(error),
            request=request,
            metadata={"invited_role": getattr(invited_role, "name", None)},
        )
        return error, status_code

    try:
        enforce_plan_limit_or_raise(
            organization,
            "create_invitation",
            user=inviter,
            request=request,
            metadata={"invited_role": invited_role.name},
        )
    except PlanEnforcementError as exc:
        return exc.detail, exc.status_code

    invited_email = validated_data['invited_email'].strip().lower()
    duplicate_exists = Invitations.objects.filter(
        organization=organization,
        invited_email__iexact=invited_email,
        status=Invitations.STATUS_PENDING,
        expires_at__gt=timezone.now()
    ).exists()
    if duplicate_exists:
        log_tenant_action(
            organization=organization,
            actor_user=inviter,
            action=f"Failed duplicate invitation for {invited_email}",
            action_category="invitation",
            target_entity_type="invitation",
            target_display=invited_email,
            unit=invited_unit,
            audience=invited_audience,
            result="failed",
            reason="Duplicate pending invitation",
            request=request,
            metadata={"invited_role": invited_role.name},
        )
        return {"invited_email": "A pending invitation already exists for this email in this organization."}, 400

    invitation = Invitations.objects.create(
        organization=organization,
        invited_email=invited_email,
        invited_by=inviter,
        invited_role=invited_role,
        invited_unit=invited_unit,
        invited_audience=invited_audience,
        token=secrets.token_urlsafe(32),
        status=Invitations.STATUS_PENDING,
        expires_at=timezone.now() + timedelta(days=validated_data.get('expires_in_days', 7)),
    )

    ActivityLogs.objects.create(
        user=inviter,
        action=(
            f"Created invitation for {invited_email} to join "
            f"{organization.name} as {invited_role.name}"
        ),
        log_type='invitation',
        timestamp=timezone.now().isoformat()
    )
    log_tenant_action(
        organization=organization,
        actor_user=inviter,
        action=f"Invited {invited_email}",
        action_category="invitation",
        target_entity_type="invitation",
        target_entity_id=invitation.invite_id,
        target_display=invited_email,
        unit=invited_unit,
        audience=invited_audience,
        result="success",
        request=request,
        after_data={
            "status": invitation.status,
            "invited_role": invited_role.name,
        },
        metadata={"token_present": bool(invitation.token)},
    )
    if not deliver_invitation(invitation, inviter, request=request):
        return {'error': 'Invitation created, but the email could not be sent. Resend the pending invitation.', 'invite_id': invitation.pk}, 502
    return invitation, 201


def get_invitation_by_token(token):
    expire_stale_invitations()
    return Invitations.objects.filter(token=token).select_related(
        'organization',
        'invited_by',
        'invited_role',
        'invited_unit',
        'invited_audience'
    ).first()


def _build_user_from_invitation(invitation, validated_data):
    existing_user = Users.objects.filter(email__iexact=invitation.invited_email).first()
    if existing_user:
        if not existing_user.has_usable_password():
            password = validated_data.get('password')
            password_confirm = validated_data.get('password_confirm')
            if not password or not password_confirm:
                return None, {
                    "password": "Password and password_confirm are required to set up this account."
                }
            existing_user.set_password(password)
            existing_user.is_verified = True
            existing_user.save(update_fields=[
                'password', 'password_changed_at', 'is_verified', 'updated_at',
            ])
        return existing_user, None

    password = validated_data.get('password')
    password_confirm = validated_data.get('password_confirm')
    if not password or not password_confirm:
        return None, {"password": "Password and password_confirm are required for new users."}

    first_name = validated_data.get('first_name', '')
    last_name = validated_data.get('last_name', '')
    username = validated_data.get('username') or build_unique_username(
        first_name,
        last_name,
        invitation.invited_email
    )

    if Users.objects.filter(username=username).exists():
        username = build_unique_username(
            first_name,
            last_name,
            invitation.invited_email
        )

    user = Users.objects.create_user(
        email=invitation.invited_email,
        password=password,
        username=username,
        first_name=first_name or None,
        last_name=last_name or None,
        is_active=True,
        is_verified=True,
    )
    return user, None


def _build_accept_invitation_success_payload(invitation, user, *, created_user, already_accepted=False):
    return {
        "message": "Invitation already accepted." if already_accepted else "Invitation accepted successfully",
        "invitation_id": invitation.invite_id,
        "organization_id": invitation.organization_id,
        "user_id": user.user_id,
        "created_user": created_user,
        "already_accepted": already_accepted,
    }


@transaction.atomic
def accept_invitation(token, validated_data, acting_user=None, request=None):
    invitation = get_invitation_by_token(token)
    if not invitation:
        return {"error": "Invitation not found."}, 404

    if invitation.status == Invitations.STATUS_REVOKED:
        log_tenant_action(
            organization=invitation.organization,
            actor_user=acting_user if getattr(acting_user, "is_authenticated", False) else None,
            action=f"Rejected acceptance of revoked invitation for {invitation.invited_email}",
            action_category="invitation",
            target_entity_type="invitation",
            target_entity_id=invitation.invite_id,
            target_display=invitation.invited_email,
            unit=invitation.invited_unit,
            audience=invitation.invited_audience,
            result="failed",
            reason="Invitation revoked",
            request=request,
        )
        return {"error": "Invitation has been revoked."}, 400
    if invitation.status == Invitations.STATUS_EXPIRED or invitation.is_expired:
        newly_expired = invitation.status == Invitations.STATUS_PENDING
        if invitation.status == Invitations.STATUS_PENDING:
            invitation.status = Invitations.STATUS_EXPIRED
            invitation.save(update_fields=['status', 'updated_at'])
        if (
            invitation.purpose == Invitations.PURPOSE_USER_ACCESS
            and invitation.provisioned_membership_id
        ):
            invitation.provisioned_membership.access_status = "invitation_expired"
            invitation.provisioned_membership.save(update_fields=["access_status"])
            if newly_expired:
                log_tenant_action(
                    organization=invitation.organization,
                    action="user.invitation_expired",
                    action_category="user_access",
                    target_entity_type="user",
                    target_entity_id=invitation.provisioned_membership.user_id,
                    target_display=invitation.provisioned_membership.display_name,
                    unit=invitation.provisioned_membership.unit,
                    result="success",
                    request=request,
                    metadata={"invitation_id": invitation.invite_id},
                )
        log_tenant_action(
            organization=invitation.organization,
            actor_user=acting_user if getattr(acting_user, "is_authenticated", False) else None,
            action=f"Rejected acceptance of expired invitation for {invitation.invited_email}",
            action_category="invitation",
            target_entity_type="invitation",
            target_entity_id=invitation.invite_id,
            target_display=invitation.invited_email,
            unit=invitation.invited_unit,
            audience=invitation.invited_audience,
            result="failed",
            reason="Invitation expired",
            request=request,
        )
        return {"error": "Invitation has expired."}, 400
    if invitation.status == Invitations.STATUS_ACCEPTED:
        existing_user = Users.objects.filter(email__iexact=invitation.invited_email).first()
        if existing_user is not None:
            return _build_accept_invitation_success_payload(
                invitation,
                existing_user,
                created_user=False,
                already_accepted=True,
            ), 200
        return {"error": "Invitation is already accepted."}, 400
    if invitation.status != Invitations.STATUS_PENDING:
        return {"error": f"Invitation is already {invitation.status}."}, 400

    if acting_user and acting_user.is_authenticated and acting_user.email.lower() != invitation.invited_email.lower():
        log_tenant_action(
            organization=invitation.organization,
            actor_user=acting_user,
            action=f"Denied invitation acceptance for {invitation.invited_email}",
            action_category="invitation",
            target_entity_type="invitation",
            target_entity_id=invitation.invite_id,
            target_display=invitation.invited_email,
            unit=invitation.invited_unit,
            audience=invitation.invited_audience,
            result="denied",
            reason="Authenticated user email mismatch",
            request=request,
        )
        return {"error": "This invitation does not match the authenticated user."}, 403

    user, error = _build_user_from_invitation(invitation, validated_data)
    if error:
        return error, 400
    if invitation.purpose == Invitations.PURPOSE_USER_ACCESS and not user.is_verified:
        user.is_verified = True
        user.save(update_fields=['is_verified', 'updated_at'])

    now = timezone.now()
    existing_membership = OrganizationUsers.objects.filter(
        organization=invitation.organization,
        user=user,
    ).first()
    if not existing_membership:
        try:
            enforce_plan_limit_or_raise(
                invitation.organization,
                "accept_invitation",
                user=user,
                request=request,
                metadata={"invitation_id": invitation.invite_id},
            )
        except PlanEnforcementError as exc:
            return exc.detail, exc.status_code
    membership_defaults = {
        'unit': invitation.invited_unit,
        'membership_status': 'active',
        'membership_type': 'admin' if invitation.invited_role.name != TENANT_MEMBER else 'member',
        'invited_at': invitation.created_at,
        'accepted_at': now,
        'joined_at': now,
        'invited_by': invitation.invited_by,
        'removed_by': None,
        'removed_at': None,
    }
    if (
        invitation.purpose == Invitations.PURPOSE_USER_ACCESS
        and existing_membership is not None
    ):
        membership = existing_membership
        created = False
        membership.accepted_at = now
        membership.invited_at = membership.invited_at or invitation.created_at
        membership.invited_by = invitation.invited_by
        membership.access_status = "active"
        membership.save(update_fields=[
            "accepted_at", "invited_at", "invited_by", "access_status",
        ])
    else:
        membership, created = OrganizationUsers.objects.get_or_create(
            organization=invitation.organization,
            user=user,
            defaults=membership_defaults
        )
    if not created and invitation.purpose != Invitations.PURPOSE_USER_ACCESS:
        membership.unit = invitation.invited_unit
        membership.membership_status = 'active'
        membership.membership_type = membership_defaults['membership_type']
        membership.accepted_at = now
        membership.joined_at = membership.joined_at or now
        membership.invited_at = membership.invited_at or invitation.created_at
        membership.invited_by = invitation.invited_by
        membership.removed_by = None
        membership.removed_at = None
        membership.is_primary_admin = membership.is_primary_admin and membership.membership_status == 'active'
        membership.save()

    if invitation.purpose == Invitations.PURPOSE_USER_ACCESS:
        membership.display_name = membership.display_name or (
            f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username
        )
        membership.contact_email = membership.contact_email or invitation.invited_email
        membership.access_status = "active"
        membership.save(update_fields=[
            "display_name", "contact_email", "access_status",
        ])

    if invitation.purpose != Invitations.PURPOSE_USER_ACCESS:
        OrganizationUserRole.objects.update_or_create(
            organization=invitation.organization,
            user=user,
            role=invitation.invited_role,
            unit=invitation.invited_unit,
            audience=invitation.invited_audience,
            defaults={}
        )

    invitation.status = Invitations.STATUS_ACCEPTED
    invitation.accepted_at = now
    invitation.save(update_fields=['status', 'accepted_at', 'updated_at'])

    ActivityLogs.objects.create(
        user=user,
        action=(
            f"Accepted invitation to join {invitation.organization.name} "
            f"as {invitation.invited_role.name}"
        ),
        log_type='invitation',
        timestamp=now.isoformat()
    )
    log_tenant_action(
        organization=invitation.organization,
        actor_user=user,
        action=f"Accepted invitation for {invitation.invited_email}",
        action_category="invitation",
        target_entity_type="invitation",
        target_entity_id=invitation.invite_id,
        target_display=invitation.invited_email,
        unit=invitation.invited_unit,
        audience=invitation.invited_audience,
        result="success",
        request=request,
        before_data={"status": Invitations.STATUS_PENDING},
        after_data={
            "status": invitation.status,
            "membership_status": membership.membership_status,
            "role": invitation.invited_role.name,
        },
    )
    log_tenant_action(
        organization=invitation.organization,
        actor_user=user,
        action=f"Assigned role '{invitation.invited_role.name}' during invitation acceptance",
        action_category="organization_role_assignment",
        target_entity_type="organization_user_role",
        target_display=invitation.invited_email,
        unit=invitation.invited_unit,
        audience=invitation.invited_audience,
        result="success",
        request=request,
        after_data={"role": invitation.invited_role.name},
    )
    if invitation.purpose == Invitations.PURPOSE_USER_ACCESS:
        log_tenant_action(
            organization=invitation.organization,
            actor_user=user,
            action="user.account_setup_completed",
            action_category="user_access",
            target_entity_type="user",
            target_entity_id=user.user_id,
            target_display=membership.display_name,
            unit=membership.unit,
            audience=invitation.invited_audience,
            result="success",
            request=request,
            after_data={"access_status": "active"},
            metadata={"invitation_id": invitation.invite_id},
        )

    return _build_accept_invitation_success_payload(
        invitation,
        user,
        created_user=created,
    ), 200


@transaction.atomic
def decline_invitation(token, acting_user=None):
    invitation = get_invitation_by_token(token)
    if not invitation:
        return {"error": "Invitation not found."}, 404

    if acting_user and acting_user.is_authenticated and acting_user.email.lower() != invitation.invited_email.lower():
        return {"error": "This invitation does not match the authenticated user."}, 403

    if invitation.status == Invitations.STATUS_REVOKED:
        return {"error": "Invitation has been revoked."}, 400
    if invitation.status == Invitations.STATUS_EXPIRED or invitation.is_expired:
        if invitation.status == Invitations.STATUS_PENDING:
            invitation.status = Invitations.STATUS_EXPIRED
            invitation.save(update_fields=['status', 'updated_at'])
        return {"error": "Invitation has expired."}, 400
    if invitation.status != Invitations.STATUS_PENDING:
        return {"error": f"Invitation is already {invitation.status}."}, 400

    invitation.status = Invitations.STATUS_DECLINED
    invitation.declined_at = timezone.now()
    invitation.save(update_fields=['status', 'declined_at', 'updated_at'])
    return {"message": "Invitation declined successfully"}, 200


def can_revoke_invitation(user, invitation):
    organization = invitation.organization
    membership = get_active_membership(user, organization=organization)

    if getattr(membership, "is_primary_admin", False):
        return True

    if user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN}):
        return True

    if invitation.invited_unit and user_has_organization_role(
        user,
        organization,
        {TENANT_UNIT_ADMIN},
        unit=invitation.invited_unit
    ):
        return True

    if invitation.invited_audience and user_has_organization_role(
        user,
        organization,
        {TENANT_AUDIENCE_ADMIN},
        unit=invitation.invited_unit,
        audience=invitation.invited_audience
    ):
        return True

    return invitation.invited_by_id == getattr(user, 'user_id', None)


@transaction.atomic
def revoke_invitation(invitation, revoked_by, request=None):
    expire_stale_invitations()

    if invitation.status != Invitations.STATUS_PENDING:
        return {"error": f"Only pending invitations can be revoked. Current status: {invitation.status}."}, 400

    if invitation.is_expired:
        invitation.status = Invitations.STATUS_EXPIRED
        invitation.save(update_fields=['status', 'updated_at'])
        return {"error": "Invitation has already expired."}, 400

    if not can_revoke_invitation(revoked_by, invitation):
        log_tenant_action(
            organization=invitation.organization,
            actor_user=revoked_by,
            action=f"Denied invitation revoke for {invitation.invited_email}",
            action_category="invitation",
            target_entity_type="invitation",
            target_entity_id=invitation.invite_id,
            target_display=invitation.invited_email,
            unit=invitation.invited_unit,
            audience=invitation.invited_audience,
            result="denied",
            reason="Insufficient invitation revoke scope",
            request=request,
        )
        return {"error": "You do not have permission to revoke this invitation."}, 403

    invitation.status = Invitations.STATUS_REVOKED
    invitation.revoked_at = timezone.now()
    invitation.revoked_by = revoked_by
    invitation.save(update_fields=['status', 'revoked_at', 'revoked_by', 'updated_at'])

    ActivityLogs.objects.create(
        user=revoked_by,
        action=f"Revoked invitation for {invitation.invited_email} in {invitation.organization.name}",
        log_type='invitation',
        timestamp=timezone.now().isoformat()
    )
    log_tenant_action(
        organization=invitation.organization,
        actor_user=revoked_by,
        action=f"Revoked invitation for {invitation.invited_email}",
        action_category="invitation",
        target_entity_type="invitation",
        target_entity_id=invitation.invite_id,
        target_display=invitation.invited_email,
        unit=invitation.invited_unit,
        audience=invitation.invited_audience,
        result="success",
        request=request,
        before_data={"status": Invitations.STATUS_PENDING},
        after_data={"status": invitation.status},
    )

    return {"message": "Invitation revoked successfully"}, 200

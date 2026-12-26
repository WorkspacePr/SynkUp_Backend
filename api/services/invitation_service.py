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
from rest_framework.exceptions import ValidationError
from api.services.user_access_service import (
    lock_invitation_organization, provision_invitation_membership,
    issue_directory_invitation, sync_linked_invitation_status,
)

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


@transaction.atomic
def resend_invitation(invitation, actor, request=None):
    lock_invitation_organization(invitation.organization_id)
    invitation.refresh_from_db()
    if invitation.purpose != Invitations.PURPOSE_MEMBERSHIP:
        return {'error': 'This invitation cannot be resent here.'}, 400
    if invitation.status != Invitations.STATUS_PENDING or invitation.is_expired:
        return {'error': 'Only unexpired pending invitations can be resent.'}, 400
    if not can_revoke_invitation(actor, invitation):
        return {'error': 'You do not have permission to resend this invitation.'}, 403
    invitation.token = secrets.token_urlsafe(32)
    invitation.save(update_fields=["token", "updated_at"])
    if not deliver_invitation(invitation, actor, request=request):
        return {'error': 'Invitation email could not be sent. The pending invitation can be retried.', 'invite_id': invitation.pk}, 502
    return invitation, 200


def expire_stale_invitations(organization=None):
    queryset = Invitations.objects.filter(status=Invitations.STATUS_PENDING, expires_at__lte=timezone.now())
    if organization is not None:
        queryset = queryset.filter(organization=organization)
    count = 0
    for organization_id in queryset.order_by().values_list("organization_id", flat=True).distinct():
        with transaction.atomic():
            lock_invitation_organization(organization_id)
            for invitation in queryset.filter(organization_id=organization_id).select_related("provisioned_membership"):
                if Invitations.objects.filter(pk=invitation.pk, status=Invitations.STATUS_PENDING, expires_at__lte=timezone.now()).update(status=Invitations.STATUS_EXPIRED):
                    invitation.status = Invitations.STATUS_EXPIRED
                    sync_linked_invitation_status(invitation)
                    count += 1
    return count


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
    if invited_role.name not in {TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN, TENANT_AUDIENCE_ADMIN, TENANT_READ_ONLY_ADMIN, TENANT_MEMBER}:
        return {"invited_role_id": "Unsupported invitation role."}, 400
    if invited_unit and invited_unit.is_archived:
        return {"invited_unit_id": "Unit is archived."}, 400
    if invited_audience and (invited_audience.is_archived or not invited_audience.is_active):
        return {"invited_audience_id": "Audience is inactive."}, 400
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

    lock_invitation_organization(organization.pk)
    expire_stale_invitations(organization=organization)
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

    try:
        with transaction.atomic():
            membership = provision_invitation_membership(
                organization, invited_email, invited_role, invited_unit, inviter,
            )
            if membership.membership_status != "pending" or membership.access_status in {"active", "disabled"}:
                return {"invited_email": "This user already has a directory membership; manage it in Users."}, 400
            membership.contact_email = invited_email
            membership.access_status = "pending_invitation" if membership.user.has_usable_password() else "pending_setup"
            membership.save(update_fields=["contact_email", "access_status"])
            invitation = issue_directory_invitation(
                membership, inviter, role=invited_role, unit=invited_unit,
                audience=invited_audience, purpose=Invitations.PURPOSE_MEMBERSHIP,
                ttl=timedelta(days=validated_data.get("expires_in_days", 7)),
            )
    except ValidationError as exc:
        return exc.detail, 400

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
            if not existing_user.first_name and not existing_user.organization_memberships.exclude(membership_status="pending").exists():
                existing_user.first_name = validated_data.get("first_name") or None
            if not existing_user.last_name and not existing_user.organization_memberships.exclude(membership_status="pending").exists():
                existing_user.last_name = validated_data.get("last_name") or None
            existing_user.is_verified = True
            existing_user.save(update_fields=[
                'password', 'password_changed_at', 'is_verified', 'updated_at', 'first_name', 'last_name',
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
    invitation = Invitations.objects.filter(token=token).first()
    if invitation:
        lock_invitation_organization(invitation.organization_id)
        invitation = Invitations.objects.filter(token=token).first()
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
    if invitation.status == Invitations.STATUS_EXPIRED or (invitation.status == Invitations.STATUS_PENDING and invitation.is_expired):
        if invitation.status == Invitations.STATUS_PENDING:
            invitation.status = Invitations.STATUS_EXPIRED
            invitation.save(update_fields=['status', 'updated_at'])
        sync_linked_invitation_status(invitation)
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
        if acting_user and acting_user.is_authenticated and acting_user.email.lower() != invitation.invited_email.lower():
            return {"error": "This invitation does not match the authenticated user."}, 403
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

    matches = list(Users.objects.select_for_update().filter(email__iexact=invitation.invited_email)[:2])
    if len(matches) > 1:
        return {"error": "Ambiguous account identity."}, 400
    user = matches[0] if matches else None
    existing_membership = OrganizationUsers.objects.filter(
        organization=invitation.organization, user=user,
    ).first() if user else None
    if existing_membership and (
        existing_membership.access_status == "disabled"
        or existing_membership.membership_status in {"removed", "suspended"}
    ):
        return {"error": "The directory membership is not eligible for invitation acceptance."}, 400
    if invitation.provisioned_membership_id and (
        not existing_membership or existing_membership.pk != invitation.provisioned_membership_id
        or (existing_membership.contact_email or "").lower() != invitation.invited_email.lower()
    ):
        return {"error": "Invitation no longer matches an eligible directory record."}, 400
    if Invitations.objects.filter(
        organization=invitation.organization, invited_email__iexact=invitation.invited_email,
        status=Invitations.STATUS_PENDING, expires_at__gt=timezone.now(),
    ).exclude(pk=invitation.pk).exists():
        return {"error": "Multiple live invitations exist; ask your administrator to reconcile them."}, 400
    if invitation.purpose == Invitations.PURPOSE_MEMBERSHIP and (
        not invitation.invited_role or invitation.invited_role.organization_id != invitation.organization_id
        or (invitation.invited_unit and invitation.invited_unit.is_archived)
        or (invitation.invited_audience and (invitation.invited_audience.is_archived or not invitation.invited_audience.is_active))
    ):
        return {"error": "The invitation scope is no longer eligible."}, 400
    now = timezone.now()
    if not existing_membership or not existing_membership.is_active or existing_membership.membership_status != 'active':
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
    elif invitation.purpose != Invitations.PURPOSE_USER_ACCESS:
        if existing_membership.access_status == "active":
            return {"error": "An independently active membership must be managed through Users."}, 400
        # Account/password setup for an already active member is recovery.
        # Ordinary role/scope invitations still require operational write access.
        from api.services.plan_enforcement_service import check_subscription_can_write
        allowed, error = check_subscription_can_write(invitation.organization, 'accept_invitation')
        if not allowed:
            return error, 403
    user, error = _build_user_from_invitation(invitation, validated_data)
    if error:
        return error, 400
    membership_defaults = {
        'unit': invitation.invited_unit,
        'membership_status': 'active',
        'is_active': True,
        'access_status': 'active',
        'contact_email': invitation.invited_email,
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
        membership.is_active = True
        membership.access_status = 'active'
        membership.membership_type = membership_defaults['membership_type']
        membership.accepted_at = now
        membership.joined_at = membership.joined_at or now
        membership.invited_at = membership.invited_at or invitation.created_at
        membership.invited_by = invitation.invited_by
        membership.removed_by = None
        membership.removed_at = None
        membership.is_primary_admin = membership.is_primary_admin and membership.membership_status == 'active'
        membership.save()

    if membership:
        membership.display_name = membership.display_name or (
            f"{user.first_name or ''} {user.last_name or ''}".strip() or None
        )
        membership.contact_email = membership.contact_email or invitation.invited_email
        membership.access_status = "active"
        membership.save(update_fields=[
            "display_name", "contact_email", "access_status",
        ])

    if invitation.purpose != Invitations.PURPOSE_USER_ACCESS:
        OrganizationUserRole.objects.get_or_create(
            organization=invitation.organization,
            user=user,
            role=invitation.invited_role,
            unit=invitation.invited_unit,
            audience=invitation.invited_audience,
            defaults={}
        )

    invitation.provisioned_membership = membership
    if invitation.invited_audience_id and invitation.purpose == Invitations.PURPOSE_MEMBERSHIP:
        from api.models import AudienceMember
        AudienceMember.objects.get_or_create(user=user, audience=invitation.invited_audience,
                                              defaults={"is_active": True})
    invitation.status = Invitations.STATUS_ACCEPTED
    invitation.accepted_at = now
    invitation.save(update_fields=['status', 'accepted_at', 'updated_at', 'provisioned_membership'])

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
    invitation = Invitations.objects.filter(token=token).first()
    if invitation:
        lock_invitation_organization(invitation.organization_id)
        invitation = Invitations.objects.filter(token=token).first()
    if not invitation:
        return {"error": "Invitation not found."}, 404

    if acting_user and acting_user.is_authenticated and acting_user.email.lower() != invitation.invited_email.lower():
        return {"error": "This invitation does not match the authenticated user."}, 403

    if invitation.status == Invitations.STATUS_REVOKED:
        return {"error": "Invitation has been revoked."}, 400
    if invitation.status == Invitations.STATUS_EXPIRED or (invitation.status == Invitations.STATUS_PENDING and invitation.is_expired):
        if invitation.status == Invitations.STATUS_PENDING:
            invitation.status = Invitations.STATUS_EXPIRED
            invitation.save(update_fields=['status', 'updated_at'])
        sync_linked_invitation_status(invitation)
        return {"error": "Invitation has expired."}, 400
    if invitation.status != Invitations.STATUS_PENDING:
        return {"error": f"Invitation is already {invitation.status}."}, 400

    invitation.status = Invitations.STATUS_DECLINED
    invitation.declined_at = timezone.now()
    invitation.save(update_fields=['status', 'declined_at', 'updated_at'])
    sync_linked_invitation_status(invitation)
    return {"message": "Invitation declined successfully"}, 200


def can_revoke_invitation(user, invitation):
    error, _ = _validate_inviter_scope(
        user, invitation.organization, invitation.invited_role,
        invitation.invited_unit, invitation.invited_audience,
    )
    return error is None


@transaction.atomic
def revoke_invitation(invitation, revoked_by, request=None):
    lock_invitation_organization(invitation.organization_id)
    invitation.refresh_from_db()

    if invitation.status != Invitations.STATUS_PENDING:
        return {"error": f"Only pending invitations can be revoked. Current status: {invitation.status}."}, 400

    if invitation.is_expired:
        invitation.status = Invitations.STATUS_EXPIRED
        invitation.save(update_fields=['status', 'updated_at'])
        sync_linked_invitation_status(invitation)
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
    sync_linked_invitation_status(invitation)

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

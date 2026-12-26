import secrets
import logging
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone

from api.models import Invitations, OrganizationRole, OrganizationUserRole, OrganizationUsers, Organizations, Users
from rest_framework.exceptions import ValidationError, PermissionDenied
from api.services.organization_service import build_unique_username
from api.services.audit_service import log_tenant_action
from api.services.user_management_service import primary_role
from api.utils.email_branding import build_email_brand_context
from api.utils.emailing import send_html_email


ACCESS_INVITATION_TTL = timedelta(days=3)
logger = logging.getLogger(__name__)


def _setup_url(invitation):
    frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:3000").rstrip("/")
    path = getattr(
        settings,
        "FRONTEND_ACCOUNT_SETUP_PATH",
        "/users/account-setup",
    ).strip("/")
    return f"{frontend_url}/{path}/{quote(invitation.token, safe='')}"


def lock_invitation_organization(organization_id):
    """Serialize directory provisioning and lifecycle changes in one tenant."""
    return Organizations.objects.select_for_update().get(pk=organization_id)


def directory_identity(email, first_name=None, last_name=None):
    email = email.strip().lower()
    matches = list(Users.objects.filter(email__iexact=email)[:2])
    if len(matches) > 1:
        raise ValidationError({"email": ["Ambiguous account email."]})
    if matches:
        return matches[0]
    # Random suffix avoids cross-tenant races for unrelated emails with the same local part.
    user, _ = Users.objects.get_or_create(
        email=email,
        defaults={
            "username": build_unique_username(first_name, last_name, email)[:230] + "-" + secrets.token_hex(8),
            "first_name": first_name, "last_name": last_name,
            "password": "!" + secrets.token_urlsafe(32),
            "is_active": True, "is_verified": False,
        },
    )
    return user


def provision_invitation_membership(organization, email, role, unit, actor, *, invited_at=None,
                                    access_status=None, existing_only=False):
    """Reserve a directory identity without assigning any permissions."""
    matches = list(OrganizationUsers.objects.filter(
        organization=organization,
    ).filter(Q(contact_email__iexact=email) | Q(user__email__iexact=email)).select_related("user")[:2])
    if len(matches) > 1 or (matches and matches[0].user.email.lower() != email.lower()):
        raise ValidationError({"email": ["Ambiguous tenant identity; review required."]})
    if matches:
        membership = matches[0]
        if membership.unit_id != getattr(unit, "pk", None):
            raise ValidationError({"email": ["Existing directory record has a different unit."]})
        return membership
    if existing_only:
        raise ValidationError({"email": ["Accepted invitation has no matching directory record."]})
    user = directory_identity(email)
    return OrganizationUsers.objects.create(
        organization=organization, user=user, unit=unit, contact_email=email,
        display_name=" ".join(filter(None, [user.first_name, user.last_name])) or None,
        membership_status="pending", is_active=False,
        membership_type="member" if role.name == "Member" else "admin",
        access_status=access_status or ("pending_invitation" if user.has_usable_password() else "pending_setup"),
        invited_at=invited_at or timezone.now(), invited_by=actor,
    )


def issue_directory_invitation(membership, actor, *, role, unit, audience=None,
                               purpose, ttl):
    """Common token issuance for both entry points; caller holds tenant lock."""
    return Invitations.objects.create(
        organization=membership.organization, invited_email=membership.contact_email,
        invited_by=actor, invited_role=role, invited_unit=unit, invited_audience=audience,
        purpose=purpose, provisioned_membership=membership,
        token=secrets.token_urlsafe(32), status=Invitations.STATUS_PENDING,
        expires_at=timezone.now() + ttl, delivery_status="queued",
    )


def sync_linked_invitation_status(invitation):
    membership = invitation.provisioned_membership
    if not membership or membership.access_status == "active":
        return
    if membership.access_invitations.exclude(pk=invitation.pk).filter(
        created_at__gte=invitation.created_at
    ).exists():
        return
    state = {"expired": "invitation_expired", "revoked": "invitation_revoked",
             "declined": "invitation_revoked"}.get(invitation.status)
    if state and membership.access_status in ("pending_setup", "pending_invitation"):
        OrganizationUsers.objects.filter(pk=membership.pk, access_status__in=(
            "pending_setup", "pending_invitation")).update(access_status=state)
        membership.access_status = state


def latest_access_invitation(membership):
    invitation = membership.access_invitations.order_by("-created_at", "-pk").first()
    if invitation and (
        (invitation.status == Invitations.STATUS_PENDING and invitation.is_expired)
        or (invitation.status in ("expired", "revoked", "declined")
            and membership.access_status in ("pending_setup", "pending_invitation"))
    ):
        with transaction.atomic():
            lock_invitation_organization(membership.organization_id)
            invitation = membership.access_invitations.order_by("-created_at", "-pk").first()
            if invitation and invitation.status == Invitations.STATUS_PENDING and invitation.is_expired:
                Invitations.objects.filter(pk=invitation.pk, status=Invitations.STATUS_PENDING).update(
                    status=Invitations.STATUS_EXPIRED)
                invitation.refresh_from_db()
            if invitation:
                sync_linked_invitation_status(invitation)
    membership.refresh_from_db(fields=["access_status"])
    return invitation


def access_invitation_payload(membership):
    invitation = latest_access_invitation(membership)
    return {
        "access_status": membership.access_status,
        "login_enabled": membership.access_status == "active" and membership.is_active and membership.membership_status == "active",
        "invitation": (
            {
                "id": invitation.invite_id,
                "status": invitation.status,
                "delivery_status": invitation.delivery_status,
                "sent_at": invitation.sent_at.isoformat() if invitation.sent_at else None,
                "expires_at": invitation.expires_at.isoformat() if invitation.expires_at else None,
                "accepted_at": invitation.accepted_at.isoformat() if invitation.accepted_at else None,
            }
            if invitation else None
        ),
    }


def _deliver_access_invitation(invitation_id, request=None):
    invitation = Invitations.objects.select_related(
        "organization", "invited_by", "provisioned_membership__user",
    ).get(pk=invitation_id)
    membership = invitation.provisioned_membership
    context = {
        **build_email_brand_context(),
        "organization": invitation.organization,
        "membership": membership,
        "invited_by": invitation.invited_by,
        "setup_url": _setup_url(invitation),
        "expires_at": invitation.expires_at,
        "requires_password": not membership.user.has_usable_password(),
        "role_name": primary_role(membership),
        "support_email": "support@synkup.app",
        "year": timezone.now().year,
    }
    html = render_to_string("emails/user_access_invitation.html", context)
    text = (
        f"You have been invited to join {invitation.organization.name} on SynkUp.\n\n"
        f"Set up or accept access: {context['setup_url']}\n\n"
        f"This single-use link expires on {invitation.expires_at.isoformat()}."
    )
    delivered = send_html_email(
        f"You've been invited to join {invitation.organization.name} on SynkUp",
        invitation.invited_email,
        html,
        text,
    )
    invitation.sent_at = timezone.now()
    invitation.delivery_status = "sent" if delivered else "failed"
    invitation.delivery_error = None if delivered else "Email provider did not accept the message."
    invitation.save(update_fields=[
        "sent_at", "delivery_status", "delivery_error", "updated_at",
    ])
    log_tenant_action(
        organization=invitation.organization,
        actor_user=invitation.invited_by,
        action="user.invitation_sent" if delivered else "user.invitation_delivery_failed",
        action_category="user_access",
        target_entity_type="user",
        target_entity_id=membership.user_id,
        target_display=membership.display_name,
        unit=membership.unit,
        result="success" if delivered else "failed",
        reason=invitation.delivery_error,
        request=request,
        metadata={"invitation_id": invitation.invite_id},
    )


def _safe_deliver_access_invitation(invitation_id, request=None):
    try:
        _deliver_access_invitation(invitation_id, request=request)
    except Exception as exc:
        logger.exception("Unexpected user access invitation delivery failure.")
        invitation = Invitations.objects.select_related(
            "organization", "provisioned_membership",
        ).filter(pk=invitation_id).first()
        if not invitation:
            return
        invitation.sent_at = timezone.now()
        invitation.delivery_status = "failed"
        invitation.delivery_error = "Unexpected email delivery failure."
        invitation.save(update_fields=[
            "sent_at", "delivery_status", "delivery_error", "updated_at",
        ])
        log_tenant_action(
            organization=invitation.organization,
            actor_user=invitation.invited_by,
            action="user.invitation_delivery_failed",
            action_category="user_access",
            target_entity_type="user",
            target_entity_id=invitation.provisioned_membership.user_id,
            target_display=invitation.provisioned_membership.display_name,
            unit=invitation.provisioned_membership.unit,
            result="failed",
            reason="Unexpected email delivery failure.",
            request=request,
            metadata={
                "invitation_id": invitation.invite_id,
                "error_type": type(exc).__name__,
            },
        )


@transaction.atomic
def create_user_access_invitation(membership, actor, *, request=None, resend=False):
    lock_invitation_organization(membership.organization_id)
    membership.refresh_from_db()
    if membership.access_status in ("active", "disabled"):
        raise ValidationError({"user": ["This user cannot be invited in its current access state."]})
    current = latest_access_invitation(membership)
    if Invitations.objects.filter(
        organization=membership.organization, invited_email__iexact=membership.contact_email or "",
        status=Invitations.STATUS_PENDING, expires_at__gt=timezone.now(),
    ).exclude(provisioned_membership=membership).exists():
        raise ValidationError({"invitation": ["Another live invitation exists; reconcile it first."]})
    if current and current.purpose == Invitations.PURPOSE_MEMBERSHIP:
        from api.services.invitation_service import _validate_inviter_scope, deliver_invitation
        error, _ = _validate_inviter_scope(actor, membership.organization, current.invited_role, current.invited_unit, current.invited_audience)
        if error:
            raise PermissionDenied(error)
        if current.status == Invitations.STATUS_PENDING and not resend:
            return current
        if current.status == Invitations.STATUS_ACCEPTED:
            raise ValidationError({"invitation": ["Invitation already accepted."]})
        if current.status == Invitations.STATUS_PENDING:
            current.status = Invitations.STATUS_REVOKED
            current.revoked_at = timezone.now()
            current.revoked_by = actor
            current.save(update_fields=["status", "revoked_at", "revoked_by", "updated_at"])
        invitation = issue_directory_invitation(membership, actor, role=current.invited_role, unit=current.invited_unit, audience=current.invited_audience, purpose=current.purpose, ttl=timedelta(days=7))
        membership.access_status = "pending_invitation" if membership.user.has_usable_password() else "pending_setup"
        membership.save(update_fields=["access_status"])
        log_tenant_action(
            organization=membership.organization, actor_user=actor,
            action="user.invitation_resent" if resend else "user.invitation_created",
            action_category="user_access", target_entity_type="user",
            target_entity_id=membership.user_id, target_display=membership.display_name,
            unit=membership.unit, request=request, metadata={"invitation_id": invitation.pk},
        )
        transaction.on_commit(lambda: deliver_invitation(invitation, actor, request=request))
        return invitation
    if current and current.status == Invitations.STATUS_PENDING and not resend:
        return current
    if not membership.contact_email:
        membership.access_status = "no_email"
        membership.save(update_fields=["access_status"])
        return None

    pending = membership.access_invitations.filter(
        status=Invitations.STATUS_PENDING,
    )
    for invitation in pending:
        invitation.status = Invitations.STATUS_REVOKED
        invitation.revoked_at = timezone.now()
        invitation.revoked_by = actor
        invitation.save(update_fields=[
            "status", "revoked_at", "revoked_by", "updated_at",
        ])

    role_assignment = OrganizationUserRole.objects.filter(
        organization=membership.organization,
        user=membership.user,
    ).select_related("role").first()
    invited_role = (
        role_assignment.role
        if role_assignment
        else OrganizationRole.objects.get_or_create(
            organization=membership.organization,
            name="Member",
            defaults={"permissions": {}},
        )[0]
    )
    from api.permissions import TENANT_SUPER_ADMIN, user_has_organization_role
    if invited_role.name != "Member" and not user_has_organization_role(actor, membership.organization, {TENANT_SUPER_ADMIN}):
        raise PermissionDenied("Only Super Admin can manage administrator access invitations.")
    invitation = issue_directory_invitation(
        membership, actor, role=invited_role, unit=None if invited_role.name == "Super Admin" else membership.unit,
        audience=role_assignment.audience if role_assignment else None,
        purpose=Invitations.PURPOSE_USER_ACCESS, ttl=ACCESS_INVITATION_TTL,
    )
    membership.access_status = (
        "pending_invitation"
        if membership.user.has_usable_password()
        else "pending_setup"
    )
    membership.save(update_fields=["access_status"])
    action = "user.invitation_resent" if resend else "user.invitation_created"
    log_tenant_action(
        organization=membership.organization,
        actor_user=actor,
        action=action,
        action_category="user_access",
        target_entity_type="user",
        target_entity_id=membership.user_id,
        target_display=membership.display_name,
        unit=membership.unit,
        request=request,
        after_data=access_invitation_payload(membership),
        metadata={"invitation_id": invitation.invite_id},
    )
    transaction.on_commit(
        lambda: _safe_deliver_access_invitation(invitation.invite_id, request=request)
    )
    return invitation


@transaction.atomic
def revoke_user_access_invitation(membership, actor, *, request=None):
    lock_invitation_organization(membership.organization_id)
    membership.refresh_from_db()
    invitation = latest_access_invitation(membership)
    if not invitation or invitation.status != Invitations.STATUS_PENDING:
        return None
    if invitation.purpose == Invitations.PURPOSE_MEMBERSHIP:
        from api.services.invitation_service import can_revoke_invitation
        if not can_revoke_invitation(actor, invitation):
            raise PermissionDenied("You cannot revoke this invitation.")
    invitation.status = Invitations.STATUS_REVOKED
    invitation.revoked_at = timezone.now()
    invitation.revoked_by = actor
    invitation.save(update_fields=["status", "revoked_at", "revoked_by", "updated_at"])
    sync_linked_invitation_status(invitation)
    membership.refresh_from_db(fields=["access_status"])
    log_tenant_action(
        organization=membership.organization,
        actor_user=actor,
        action="user.invitation_revoked",
        action_category="user_access",
        target_entity_type="user",
        target_entity_id=membership.user_id,
        target_display=membership.display_name,
        unit=membership.unit,
        request=request,
        before_data={"invitation_status": "pending"},
        after_data={"invitation_status": "revoked"},
        metadata={"invitation_id": invitation.invite_id},
    )
    return invitation

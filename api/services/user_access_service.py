import secrets
import logging
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from api.models import Invitations, OrganizationRole, OrganizationUserRole, OrganizationUsers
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


def latest_access_invitation(membership):
    invitation = membership.access_invitations.order_by("-created_at").first()
    if invitation and invitation.status == Invitations.STATUS_PENDING and invitation.is_expired:
        invitation.status = Invitations.STATUS_EXPIRED
        invitation.save(update_fields=["status", "updated_at"])
        membership.access_status = "invitation_expired"
        membership.save(update_fields=["access_status"])
        log_tenant_action(
            organization=membership.organization,
            action="user.invitation_expired",
            action_category="user_access",
            target_entity_type="user",
            target_entity_id=membership.user_id,
            target_display=membership.display_name,
            unit=membership.unit,
            result="success",
            metadata={"invitation_id": invitation.invite_id},
        )
    return invitation


def access_invitation_payload(membership):
    invitation = latest_access_invitation(membership)
    return {
        "access_status": membership.access_status,
        "login_enabled": membership.access_status == "active",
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


def create_user_access_invitation(membership, actor, *, request=None, resend=False):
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
    invitation = Invitations.objects.create(
        organization=membership.organization,
        invited_email=membership.contact_email,
        invited_by=actor,
        invited_role=invited_role,
        invited_unit=membership.unit,
        purpose=Invitations.PURPOSE_USER_ACCESS,
        provisioned_membership=membership,
        token=secrets.token_urlsafe(32),
        status=Invitations.STATUS_PENDING,
        expires_at=timezone.now() + ACCESS_INVITATION_TTL,
        delivery_status="queued",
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


def revoke_user_access_invitation(membership, actor, *, request=None):
    invitation = latest_access_invitation(membership)
    if not invitation or invitation.status != Invitations.STATUS_PENDING:
        return None
    invitation.status = Invitations.STATUS_REVOKED
    invitation.revoked_at = timezone.now()
    invitation.revoked_by = actor
    invitation.save(update_fields=["status", "revoked_at", "revoked_by", "updated_at"])
    membership.access_status = "invitation_revoked"
    membership.save(update_fields=["access_status"])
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

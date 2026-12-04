"""
Authentication Service Layer

Handles:
- Login via OTP
- OTP resend
- Logout
- Password reset (request + confirm)

This file contains business logic only.
Views should call these functions and return responses.
"""

import logging
import secrets
from base64 import urlsafe_b64encode, urlsafe_b64decode
from datetime import datetime
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core import signing
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str

from rest_framework_simplejwt.tokens import RefreshToken

from api.models import (
    Users,
    EmailOTPCodes,
    LoginSessions,
    ActivityLogs,
    OrganizationRolePermission,
    OrganizationUserRole,
    OrganizationUsers,
    OrganizationUserIdentifier,
    Organizations,
    TenantLoginChallenge,
)
from api.permissions import (
    is_tenant_admin_membership,
    user_has_platform_role,
)
from api.services.audit_service import log_tenant_action
from api.services.onboarding_service import get_onboarding_status
from api.services.platform_audit_service import log_platform_action
from api.services.registration_verification_service import normalize_subdomain

from api.utils.otp_utils import create_email_otp
from api.utils.email_branding import build_email_brand_context
from api.utils.emailing import send_html_email


logger = logging.getLogger(__name__)
token_generator = PasswordResetTokenGenerator()
GENERIC_LOGIN_OTP_ERROR = "Invalid or expired OTP."
GENERIC_PASSWORD_RESET_MESSAGE = "If the account exists, a reset link will be sent."
ADMIN_PASSWORD_MAX_AGE_DAYS = 30
TENANT_CLAIM_KEYS = (
    "organization_id",
    "current_organization_id",
    "membership_id",
    "tenant_roles",
    "tenant_permissions",
    "unit_scope",
    "audience_scope",
    "email",
)


def get_remember_me_refresh_lifetime():
    """
    Lifetime for remember-me refresh tokens.
    Defaults to 21 days unless overridden in settings.
    """
    return getattr(
        settings,
        "REMEMBER_ME_REFRESH_LIFETIME",
        timedelta(days=21)
    )


def get_admin_password_max_age():
    return getattr(
        settings,
        "ADMIN_PASSWORD_MAX_AGE",
        timedelta(days=ADMIN_PASSWORD_MAX_AGE_DAYS),
    )


def get_tenant_login_challenge_ttl():
    return getattr(
        settings,
        "TENANT_LOGIN_CHALLENGE_TTL",
        timedelta(minutes=10),
    )


def _tenant_login_otp_purpose(challenge_id):
    return f"tlogin_{challenge_id[:16]}"


def _build_frontend_reset_url(*, uidb64, token, subdomain=None):
    frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:3000").rstrip("/")
    reset_path = getattr(settings, "FRONTEND_RESET_PASSWORD_PATH", "/reset-password")
    if not str(reset_path).startswith("/"):
        reset_path = f"/{reset_path}"

    query = {
        "uid": uidb64,
        "token": token,
    }
    if subdomain:
        query["subdomain"] = subdomain

    return f"{frontend_url}{reset_path}?{urlencode(query)}"


def build_token_pair(user, remember=False):
    """
    Build access/refresh tokens, extending refresh lifetime when remember-me is enabled.
    """
    refresh = RefreshToken.for_user(user)

    if remember:
        refresh["remember"] = True
        refresh.set_exp(lifetime=get_remember_me_refresh_lifetime())

    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }


def _get_org_role_assignments(user, organization):
    return list(
        OrganizationUserRole.objects.filter(
            user=user,
            organization=organization,
        ).select_related("role", "unit", "audience")
    )


def _get_org_permission_codes(role_assignments):
    role_ids = {assignment.role_id for assignment in role_assignments}
    if not role_ids:
        return []
    return sorted(
        set(
            OrganizationRolePermission.objects.filter(
                role_id__in=role_ids
            ).values_list("permission__code", flat=True)
        )
    )


def _get_membership_summary(membership):
    return {
        "membership_id": membership.pk,
        "membership_status": membership.membership_status,
        "membership_type": membership.membership_type,
        "is_primary_admin": bool(membership.is_primary_admin),
        "unit_id": membership.unit_id,
    }


def _get_user_summary(user):
    return {
        "user_id": user.user_id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
    }


def _get_organization_summary(organization):
    return {
        "organization_id": organization.organization_id,
        "name": organization.name,
        "subdomain": organization.subdomain,
        "status": organization.status,
    }


def get_tenant_access_summary(user, organization, membership=None):
    role_assignments = _get_org_role_assignments(user, organization)
    permission_codes = _get_org_permission_codes(role_assignments)

    role_names = sorted({assignment.role.name for assignment in role_assignments})
    unit_scope = {assignment.unit_id for assignment in role_assignments if assignment.unit_id}
    if membership and membership.unit_id:
        unit_scope.add(membership.unit_id)
    audience_scope = sorted(
        {assignment.audience_id for assignment in role_assignments if assignment.audience_id}
    )

    return {
        "roles": role_names,
        "permissions": permission_codes,
        "unit_scope": sorted(unit_scope),
        "audience_scope": audience_scope,
        "has_org_wide_role": any(
            assignment.unit_id is None and assignment.audience_id is None
            for assignment in role_assignments
        ),
    }


def _get_onboarding_summary(organization):
    onboarding = get_onboarding_status(organization)
    return {
        "status": onboarding.status,
        "current_step": onboarding.current_step,
        "launched": onboarding.status == "completed",
    }


def get_tenant_redirect_target(organization, onboarding_summary=None):
    summary = onboarding_summary or _get_onboarding_summary(organization)
    return "dashboard" if summary["launched"] else "onboarding"


def get_tenant_login_context(user, organization, membership=None):
    if membership is None:
        membership = OrganizationUsers.objects.filter(
            organization=organization,
            user=user,
        ).select_related("organization", "unit").first()
    if membership is None:
        raise ValueError("Active tenant membership is required.")

    access_summary = get_tenant_access_summary(user, organization, membership)
    onboarding_summary = _get_onboarding_summary(organization)
    return {
        "user": _get_user_summary(user),
        "organization": _get_organization_summary(organization),
        "membership": _get_membership_summary(membership),
        "access": access_summary,
        "onboarding": onboarding_summary,
        "redirect_target": get_tenant_redirect_target(organization, onboarding_summary),
    }


def build_tenant_token_pair(
    user,
    organization,
    membership,
    *,
    access_summary=None,
    remember=False,
):
    refresh = RefreshToken.for_user(user)
    access_summary = access_summary or get_tenant_access_summary(
        user,
        organization,
        membership,
    )

    if remember:
        refresh["remember"] = True
        refresh.set_exp(lifetime=get_remember_me_refresh_lifetime())

    refresh["email"] = user.email
    refresh["organization_id"] = organization.organization_id
    refresh["current_organization_id"] = organization.organization_id
    refresh["membership_id"] = membership.pk
    refresh["tenant_roles"] = access_summary["roles"]
    from rest_framework_simplejwt.utils import get_md5_hash_password
    refresh['member_password_hash'] = get_md5_hash_password(user.password)
    refresh["tenant_permissions"] = access_summary["permissions"]
    refresh["unit_scope"] = access_summary["unit_scope"]
    refresh["audience_scope"] = access_summary["audience_scope"]

    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }


def create_tenant_login_challenge(user, organization, membership, *, remember=False):
    challenge_id = secrets.token_urlsafe(24)
    now = timezone.now()
    expires_at = now + get_tenant_login_challenge_ttl()
    otp_purpose = _tenant_login_otp_purpose(challenge_id)
    TenantLoginChallenge.objects.filter(
        user=user,
        organization=organization,
    ).delete()
    TenantLoginChallenge.objects.create(
        challenge_id=challenge_id,
        user=user,
        organization=organization,
        membership=membership,
        email=user.email,
        remember=bool(remember),
        otp_purpose=otp_purpose,
        expires_at=expires_at,
    )
    return {
        "challenge_id": challenge_id,
        "user_id": user.user_id,
        "email": user.email,
        "organization_id": organization.organization_id,
        "membership_id": membership.pk,
        "remember": bool(remember),
        "otp_purpose": otp_purpose,
        "created_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
    }


def validate_tenant_login_challenge(challenge_id):
    if not challenge_id:
        return None
    challenge = TenantLoginChallenge.objects.filter(
        challenge_id=challenge_id
    ).first()
    if not challenge:
        return None

    if timezone.now() >= challenge.expires_at:
        challenge.delete()
        return None
    return {
        "challenge_id": challenge.challenge_id,
        "user_id": challenge.user_id,
        "email": challenge.email,
        "organization_id": challenge.organization_id,
        "membership_id": challenge.membership_id,
        "remember": bool(challenge.remember),
        "otp_purpose": challenge.otp_purpose,
        "created_at": challenge.created_at.isoformat(),
        "expires_at": challenge.expires_at.isoformat(),
    }


def consume_tenant_login_challenge(challenge_id):
    TenantLoginChallenge.objects.filter(challenge_id=challenge_id).delete()


def complete_authenticated_login(
    user,
    request,
    *,
    remember=False,
    activity_action="User logged in",
    activity_log_type="login",
    organization=None,
    membership=None,
    access_summary=None,
):
    """
    Records a login session and returns JWT tokens for an already-authenticated user.
    Reused by OTP login and public organization registration auto sign-in.
    """
    login_at = timezone.now()
    user.last_login = login_at
    user.save(update_fields=["last_login"])

    LoginSessions.objects.create(
        user=user,
        ip_address=request.META.get("REMOTE_ADDR"),
        device_info=request.META.get("HTTP_USER_AGENT", "")[:255],
        login_time=login_at.isoformat()
    )

    ActivityLogs.objects.create(
        user=user,
        action=activity_action,
        log_type=activity_log_type,
        timestamp=login_at.isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )

    if user_has_platform_role(user):
        log_platform_action(
            actor_user=user,
            action=activity_action,
            action_category="auth",
            target_entity_type="login_session",
            result="success",
            request=request,
        )

    tokens = (
        build_tenant_token_pair(
            user,
            organization,
            membership,
            access_summary=access_summary,
            remember=remember,
        )
        if organization is not None and membership is not None else
        build_token_pair(user, remember=remember)
    )

    return {
        "user": user,
        "tokens": tokens,
    }


# ============================================================
# LOGIN STEP 1 — SEND OTP
# ============================================================

def send_login_otp(user, request):
    """
    Generates and sends an email OTP for login.

    Also logs the security event.
    """

    # Create OTP for login purpose
    create_email_otp(user, "login")

    # Log activity
    ActivityLogs.objects.create(
        user=user,
        action="OTP sent for login",
        log_type="security",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )


# ============================================================
# LOGIN STEP 2 — VERIFY OTP & ISSUE TOKENS
# ============================================================

def verify_otp_and_login(email, code, request, remember=False):
    """
    Verifies login OTP and authenticates user.
    Creates login session and returns JWT tokens.
    """

    # Fetch user by email
    try:
        user = Users.objects.get(email=email)
    except Users.DoesNotExist:
        return {"error": GENERIC_LOGIN_OTP_ERROR}, 400

    # Get valid, unused, non-expired OTP
    otp = EmailOTPCodes.objects.filter(
        user=user,
        purpose="login",
        used=False,
        expires_at__gt=timezone.now()
    ).first()

    if not otp:
        return {"error": GENERIC_LOGIN_OTP_ERROR}, 400

    # Prevent brute-force attempts
    if otp.attempts >= otp.max_attempts:
        return {"error": GENERIC_LOGIN_OTP_ERROR}, 400

    # Verify OTP code
    if not check_password(code, otp.code_hash):
        otp.attempts += 1
        otp.save()
        return {"error": GENERIC_LOGIN_OTP_ERROR}, 400

    # Mark OTP as used
    otp.used = True
    otp.save()

    login_result = complete_authenticated_login(
        user,
        request,
        remember=remember,
        activity_action="User logged in via OTP",
        activity_log_type="login",
    )

    return {
        "message": "Login successful",
        "user": login_result["user"],
        "tokens": login_result["tokens"],
    }, 200


# ============================================================
# RESEND LOGIN OTP
# ============================================================

def resend_login_otp(email, request):
    """
    Resends login OTP.
    Invalidates previous unused OTPs for security.
    """

    try:
        user = Users.objects.get(email=email)
    except Users.DoesNotExist:
        # Prevent email enumeration
        return {"message": "If email exists, OTP will be sent"}, 200

    # Invalidate previous unused OTPs
    EmailOTPCodes.objects.filter(
        user=user,
        purpose="login",
        used=False
    ).update(used=True)

    # Create new OTP
    create_email_otp(user, "login")

    # Log security activity
    ActivityLogs.objects.create(
        user=user,
        action="OTP resent for login",
        log_type="security",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )

    return {"message": "OTP sent successfully"}, 200


def _log_tenant_login_denied(
    *,
    organization,
    request,
    action,
    reason,
    actor_user=None,
    metadata=None,
):
    log_tenant_action(
        organization=organization,
        actor_user=actor_user,
        action=action,
        action_category="auth",
        target_entity_type="tenant_login",
        target_entity_id=organization.organization_id,
        target_display=organization.name,
        result="denied",
        reason=reason,
        request=request,
        metadata=metadata or {},
    )


def _resolve_tenant_login_membership(user, organization):
    return OrganizationUsers.objects.filter(
        user=user,
        organization=organization,
    ).select_related("organization", "unit").first()


def _resolve_active_tenant_membership(user, organization):
    return OrganizationUsers.objects.filter(
        user=user,
        organization=organization,
        membership_status="active",
        is_active=True,
        access_status="active",
    ).select_related("organization", "unit").first()


def _membership_requires_admin_password_rotation(membership):
    return bool(
        membership
        and (
            getattr(membership, "is_primary_admin", False)
            or getattr(membership, "membership_type", None) in {"owner", "admin"}
        )
    )


def _tenant_admin_password_is_expired(user, membership):
    if not _membership_requires_admin_password_rotation(membership):
        return False

    password_changed_at = getattr(user, "password_changed_at", None) or getattr(
        user,
        "created_at",
        None,
    )
    if password_changed_at is None:
        return False

    return password_changed_at <= timezone.now() - get_admin_password_max_age()


def _resolve_tenant_login_organization(user, subdomain=None):
    if subdomain:
        organization = Organizations.objects.filter(subdomain=subdomain).first()
        return organization, None

    memberships = list(
        OrganizationUsers.objects.filter(user=user)
        .select_related("organization", "unit")
        .order_by("organization_id", "pk")
    )
    if not memberships:
        return None, None
    if len(memberships) > 1:
        return None, "organization_selection_required"
    return memberships[0].organization, memberships[0]


def _is_membership_active(membership):
    return (
        membership.membership_status == "active"
        and bool(membership.is_active)
        and membership.access_status == "active"
    )


def start_tenant_login(email, password, request, *, subdomain=None, remember=False,
                       admin_only=False, require_otp=True):
    normalized_email = (email or "").strip().lower()
    normalized_subdomain = normalize_subdomain(subdomain)

    try:
        user = Users.objects.get(email=normalized_email)
    except Users.DoesNotExist:
        return {"error": "Invalid credentials"}, 400

    organization, resolved_membership = _resolve_tenant_login_organization(
        user,
        normalized_subdomain or None,
    )
    if organization is None:
        if normalized_subdomain:
            return {"error": "Organization not found."}, 404
        if resolved_membership == "organization_selection_required":
            return {
                "code": "organization_selection_required",
                "message": "Organization context is required for this account.",
            }, 400
        if user_has_platform_role(user):
            return {
                "error": "Platform users cannot use tenant login without tenant membership."
            }, 403
        return {"error": "You do not belong to any organization."}, 403

    membership = (
        resolved_membership
        if isinstance(resolved_membership, OrganizationUsers)
        else _resolve_tenant_login_membership(user, organization)
    )

    if not check_password(password, user.password):
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason="Invalid password",
            actor_user=user,
            metadata={"email": normalized_email},
        )
        return {"error": "Invalid credentials"}, 400

    if not user.is_active:
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason="User account is disabled",
            actor_user=user,
            metadata={"email": normalized_email},
        )
        return {"error": "User account is disabled."}, 403

    if membership is None:
        reason = (
            "Platform users cannot use tenant login without tenant membership."
            if user_has_platform_role(user) else
            "You do not belong to this organization."
        )
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason=reason,
            actor_user=user,
            metadata={"email": normalized_email},
        )
        return {"error": reason}, 403

    if membership.membership_status != "active":
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason=f"Membership status '{membership.membership_status}' is not allowed.",
            actor_user=user,
            metadata={"membership_id": membership.pk},
        )
        return {
            "error": f"Membership status '{membership.membership_status}' is not allowed."
        }, 403

    if not membership.is_active:
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason="Membership is inactive.",
            actor_user=user,
            metadata={"membership_id": membership.pk},
        )
        return {"error": "Membership is inactive."}, 403

    if membership.access_status != "active":
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason=f"Login access status '{membership.access_status}' is not active.",
            actor_user=user,
            metadata={"membership_id": membership.pk},
        )
        return {
            "code": "account_setup_required",
            "message": "Complete or request a new account invitation before signing in.",
            "access_status": membership.access_status,
        }, 403

    if admin_only and not is_tenant_admin_membership(
        user, organization=organization, membership=membership
    ):
        return {"error": "This account is not authorized for tenant administration."}, 403

    if _tenant_admin_password_is_expired(user, membership):
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason="Tenant administrator password has expired.",
            actor_user=user,
            metadata={"membership_id": membership.pk},
        )
        return {
            "code": "password_change_required",
            "message": "Your administrator password has expired and must be changed before you can sign in.",
            "reset_required": True,
            "password_expires_in_days": 0,
        }, 403

    if not require_otp:
        access_summary = get_tenant_access_summary(user, organization, membership)
        login_result = complete_authenticated_login(
            user, request, remember=remember,
            activity_action="User logged in via mobile app",
            activity_log_type="login", organization=organization,
            membership=membership, access_summary=access_summary,
        )
        context = get_tenant_login_context(user, organization, membership)
        return {"message": "Login successful", "tokens": login_result["tokens"], **context}, 200

    challenge = create_tenant_login_challenge(
        user,
        organization,
        membership,
        remember=remember,
    )
    create_email_otp(user, challenge["otp_purpose"])

    context = get_tenant_login_context(user, organization, membership)
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action="Created tenant login challenge",
        action_category="auth",
        target_entity_type="tenant_login_challenge",
        target_entity_id=challenge["challenge_id"],
        target_display=organization.name,
        result="success",
        request=request,
        metadata={
            "membership_id": membership.pk,
            "remember": bool(remember),
        },
    )

    return {
        "message": "OTP required",
        "requires_otp": True,
        "challenge_id": challenge["challenge_id"],
        **context,
    }, 200


def start_member_mobile_login(login_identifier, password, request, *, subdomain, remember=False):
    """Resolve an email or tenant-scoped staff/matric identifier and issue tokens directly."""
    identifier = (login_identifier or "").strip()
    organization = Organizations.objects.filter(subdomain=normalize_subdomain(subdomain)).first()
    if not organization:
        return {"error": "Invalid credentials"}, 400

    user = Users.objects.filter(email__iexact=identifier).first()
    if user is None:
        identifier_record = OrganizationUserIdentifier.objects.filter(
            organization=organization,
            identifier_value__iexact=identifier,
            is_active=True,
        ).select_related("user").first()
        user = identifier_record.user if identifier_record else None
    if user is None:
        return {"error": "Invalid credentials"}, 400
    return start_tenant_login(
        user.email, password, request, subdomain=organization.subdomain,
        remember=remember, require_otp=False,
    )


def verify_tenant_login_otp(challenge_id, code, request, *, admin_only=False):
    challenge = validate_tenant_login_challenge(challenge_id)
    if not challenge:
        return {"error": "Invalid or expired challenge."}, 400

    user = Users.objects.filter(user_id=challenge["user_id"]).first()
    organization = Organizations.objects.filter(
        organization_id=challenge["organization_id"]
    ).first()
    membership = OrganizationUsers.objects.filter(
        pk=challenge["membership_id"],
        user_id=challenge["user_id"],
        organization_id=challenge["organization_id"],
    ).select_related("organization", "unit").first()

    if not user or not organization or membership is None:
        consume_tenant_login_challenge(challenge_id)
        return {"error": "Tenant login context is no longer valid."}, 403

    if not user.is_active or not _is_membership_active(membership):
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant login",
            reason="Tenant membership is no longer active.",
            actor_user=user,
            metadata={"membership_id": membership.pk},
        )
        consume_tenant_login_challenge(challenge_id)
        return {"error": "Tenant membership is no longer active."}, 403

    if admin_only and not is_tenant_admin_membership(
        user, organization=organization, membership=membership
    ):
        consume_tenant_login_challenge(challenge_id)
        return {"error": "This account is not authorized for tenant administration."}, 403

    otp = EmailOTPCodes.objects.filter(
        user=user,
        purpose=challenge["otp_purpose"],
        used=False,
        expires_at__gt=timezone.now(),
    ).first()
    if not otp:
        log_tenant_action(
            organization=organization,
            actor_user=user,
            action="Failed tenant login OTP verification",
            action_category="auth",
            target_entity_type="tenant_login_challenge",
            target_entity_id=challenge_id,
            target_display=organization.name,
            result="failed",
            reason="OTP expired or not found",
            request=request,
            metadata={"membership_id": membership.pk},
        )
        return {"error": "OTP expired or not found"}, 400

    if otp.attempts >= otp.max_attempts:
        log_tenant_action(
            organization=organization,
            actor_user=user,
            action="Failed tenant login OTP verification",
            action_category="auth",
            target_entity_type="tenant_login_challenge",
            target_entity_id=challenge_id,
            target_display=organization.name,
            result="failed",
            reason="Maximum OTP attempts exceeded",
            request=request,
            metadata={"membership_id": membership.pk},
        )
        return {"error": "Maximum OTP attempts exceeded"}, 400

    if not check_password(code, otp.code_hash):
        otp.attempts += 1
        otp.save(update_fields=["attempts"])
        log_tenant_action(
            organization=organization,
            actor_user=user,
            action="Failed tenant login OTP verification",
            action_category="auth",
            target_entity_type="tenant_login_challenge",
            target_entity_id=challenge_id,
            target_display=organization.name,
            result="failed",
            reason="Invalid OTP",
            request=request,
            metadata={
                "membership_id": membership.pk,
                "attempts_remaining": max(otp.max_attempts - otp.attempts, 0),
            },
        )
        return {
            "error": f"Invalid OTP. {otp.max_attempts - otp.attempts} attempts remaining"
        }, 400

    otp.used = True
    otp.save(update_fields=["used"])

    access_summary = get_tenant_access_summary(user, organization, membership)
    login_result = complete_authenticated_login(
        user,
        request,
        remember=bool(challenge.get("remember")),
        activity_action="User logged in via tenant OTP",
        activity_log_type="login",
        organization=organization,
        membership=membership,
        access_summary=access_summary,
    )
    consume_tenant_login_challenge(challenge_id)

    context = get_tenant_login_context(user, organization, membership)
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action="Verified tenant login OTP",
        action_category="auth",
        target_entity_type="tenant_login_challenge",
        target_entity_id=challenge_id,
        target_display=organization.name,
        result="success",
        request=request,
        metadata={"membership_id": membership.pk},
    )

    return {
        "message": "Login successful",
        "tokens": login_result["tokens"],
        **context,
    }, 200


def resend_tenant_login_otp(challenge_id, request, *, admin_only=False):
    challenge = validate_tenant_login_challenge(challenge_id)
    if not challenge:
        return {"error": "Invalid or expired challenge."}, 400

    user = Users.objects.filter(user_id=challenge["user_id"]).first()
    organization = Organizations.objects.filter(
        organization_id=challenge["organization_id"]
    ).first()
    membership = OrganizationUsers.objects.filter(
        pk=challenge["membership_id"],
        user_id=challenge["user_id"],
        organization_id=challenge["organization_id"],
    ).first()

    if not user or not organization or membership is None:
        consume_tenant_login_challenge(challenge_id)
        return {"error": "Tenant login context is no longer valid."}, 403

    if not user.is_active or not _is_membership_active(membership):
        consume_tenant_login_challenge(challenge_id)
        return {"error": "Tenant membership is no longer active."}, 403

    if admin_only and not is_tenant_admin_membership(
        user, organization=organization, membership=membership
    ):
        consume_tenant_login_challenge(challenge_id)
        return {"error": "This account is not authorized for tenant administration."}, 403

    create_email_otp(user, challenge["otp_purpose"])
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action="Resent tenant login OTP",
        action_category="auth",
        target_entity_type="tenant_login_challenge",
        target_entity_id=challenge_id,
        target_display=organization.name,
        result="success",
        request=request,
        metadata={"membership_id": membership.pk},
    )
    return {"message": "OTP sent successfully"}, 200


# ============================================================
# LOGOUT USER SESSION
# ============================================================

def logout_user_session(user, request):
    """
    Logs out the most recent active login session.
    Records logout time and logs activity.
    """

    session = LoginSessions.objects.filter(
        user=user,
        logout_time__isnull=True
    ).order_by("-session_id").first()

    if session:
        session.logout_time = timezone.now().isoformat()
        session.save()

    # Log logout activity
    ActivityLogs.objects.create(
        user=user,
        action="User logged out",
        log_type="logout",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )

    return {"message": "Logout successful"}


def logout_user_session_with_refresh(user, request, refresh_token=None):
    """
    Logs out the user session and attempts to blacklist the supplied refresh
    token when SimpleJWT's blacklist app is enabled.
    """

    result = logout_user_session(user, request)

    if refresh_token:
        try:
            token = RefreshToken(refresh_token)
            blacklist = getattr(token, "blacklist", None)
            if callable(blacklist):
                blacklist()
        except Exception:
            logger.debug(
                "Unable to blacklist refresh token during logout.",
                exc_info=True,
            )

    return result


def change_authenticated_user_password(user, new_password, request):
    """Update a verified user's password and revoke their active sessions."""
    changed_at = timezone.now()
    user.set_password(new_password)
    user.updated_at = changed_at.isoformat()
    user.save(update_fields=["password", "password_changed_at", "updated_at"])

    LoginSessions.objects.filter(user=user, logout_time__isnull=True).update(
        logout_time=changed_at.isoformat()
    )
    ActivityLogs.objects.create(
        user=user,
        action="User password changed from mobile profile",
        log_type="security",
        timestamp=changed_at.isoformat(),
        ip_address=request.META.get("REMOTE_ADDR"),
    )
    return {"message": "Password updated successfully."}


# ============================================================
# PASSWORD RESET REQUEST
# ============================================================

def request_password_reset(email):
    """
    Sends password reset email if user exists.
    Uses Django's built-in PasswordResetTokenGenerator.
    """

    try:
        user = Users.objects.get(email=email)
    except Users.DoesNotExist:
        # Prevent user enumeration
        return {"message": GENERIC_PASSWORD_RESET_MESSAGE}

    # Encode user ID
    uidb64 = urlsafe_b64encode(force_bytes(user.pk)).decode("utf-8")

    # Generate secure token
    token = token_generator.make_token(user)

    # Build reset URL
    reset_url = _build_frontend_reset_url(
        uidb64=uidb64,
        token=token,
    )

    context = {
        "reset_link": reset_url,
        "expires_minutes": 15,
        "support_email": "support@synkup.app",
        "year": timezone.now().year,
    }
    context.update(build_email_brand_context())
    html = render_to_string("emails/password_reset.html", context)
    text = (
        "We received a password reset request.\n\n"
        f"Use this link within {context['expires_minutes']} minutes:\n"
        f"{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )
    send_html_email("Reset your password", user.email, html, text)

    return {"message": GENERIC_PASSWORD_RESET_MESSAGE}


def _send_tenant_password_reset_email(
    email,
    subdomain,
    request,
    *,
    success_action,
    admin_only=False,
    bind_organization=False,
):
    normalized_email = (email or "").strip().lower()
    normalized_subdomain = normalize_subdomain(subdomain)

    organization = Organizations.objects.filter(subdomain=normalized_subdomain).first()
    if not organization:
        return {"message": GENERIC_PASSWORD_RESET_MESSAGE}
    if bind_organization and organization.status not in {'active', 'trial'}:
        return {"message": GENERIC_PASSWORD_RESET_MESSAGE}

    try:
        user = Users.objects.get(email=normalized_email)
    except Users.DoesNotExist:
        return {"message": GENERIC_PASSWORD_RESET_MESSAGE}

    membership = _resolve_active_tenant_membership(user, organization)
    if membership is None:
        candidate_membership = _resolve_tenant_login_membership(user, organization)
        if candidate_membership is not None:
            _log_tenant_login_denied(
                organization=organization,
                request=request,
                action="Denied tenant password reset request",
                reason="Tenant membership is not active for password reset.",
                actor_user=user,
                metadata={"membership_id": candidate_membership.pk},
            )
        return {"message": GENERIC_PASSWORD_RESET_MESSAGE}

    if admin_only and not is_tenant_admin_membership(
        user, organization=organization, membership=membership
    ):
        return {"message": GENERIC_PASSWORD_RESET_MESSAGE}

    uidb64 = urlsafe_b64encode(force_bytes(user.pk)).decode("utf-8")
    token = token_generator.make_token(user)
    if bind_organization:
        token = signing.dumps({'token': token, 'subdomain': organization.subdomain, 'uid': uidb64}, salt='member-password-reset')
    reset_url = _build_frontend_reset_url(
        uidb64=uidb64,
        token=token,
        subdomain=organization.subdomain,
    )

    context = {
        "reset_link": reset_url,
        "expires_minutes": 15,
        "support_email": "support@synkup.app",
        "year": timezone.now().year,
    }
    context.update(build_email_brand_context())
    html = render_to_string("emails/password_reset.html", context)
    text = (
        "We received a password reset request.\n\n"
        f"Use this link within {context['expires_minutes']} minutes:\n"
        f"{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )
    send_html_email("Reset your password", user.email, html, text)

    log_tenant_action(
        organization=organization,
        actor_user=user,
        action=success_action,
        action_category="auth",
        target_entity_type="password_reset",
        target_entity_id=membership.pk,
        target_display=organization.name,
        result="success",
        request=request,
        metadata={"membership_id": membership.pk},
    )

    return {"message": GENERIC_PASSWORD_RESET_MESSAGE}


def request_tenant_password_reset(email, subdomain, request, *, admin_only=False, bind_organization=False):
    """
    Sends a tenant-scoped password reset email when the user has active
    membership in the resolved organization. Returns a generic success
    message regardless of whether the account could be resolved.
    """

    return _send_tenant_password_reset_email(
        email,
        subdomain,
        request,
        success_action="Requested tenant password reset",
        admin_only=admin_only,
        bind_organization=bind_organization,
    )


def resend_tenant_password_reset(email, subdomain, request, *, admin_only=False):
    """
    Resends a tenant-scoped password reset email when the user still has
    active membership in the resolved organization. Returns a generic
    success message regardless of whether the account could be resolved.
    """

    return _send_tenant_password_reset_email(
        email,
        subdomain,
        request,
        success_action="Resent tenant password reset",
        admin_only=admin_only,
    )


# ============================================================
# PASSWORD RESET CONFIRM
# ============================================================

def reset_password(uidb64, token, new_password, request):
    """
    Validates reset token and updates user password.
    """

    try:
        uid = force_str(urlsafe_b64decode(uidb64))
        user = Users.objects.get(pk=uid)
    except Exception:
        return {"error": "Invalid link"}, 400

    # Validate token
    if not token_generator.check_token(user, token):
        return {"error": "Invalid or expired token"}, 400

    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        return {"error": list(exc.messages)}, 400

    # Set new password
    user.set_password(new_password)
    user.updated_at = timezone.now().isoformat()
    user.save(update_fields=["password", "password_changed_at", "updated_at"])

    # Log security event
    ActivityLogs.objects.create(
        user=user,
        action="User password changed via reset link",
        log_type="security",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )

    return {"message": "Password reset successful"}, 200


def reset_member_password(uidb64, token, new_password, subdomain, request):
    try:
        wrapped = signing.loads(token, salt='member-password-reset', max_age=900)
        if wrapped['subdomain'] != subdomain or wrapped['uid'] != uidb64:
            raise signing.BadSignature
        reset_token = wrapped['token']
    except (signing.BadSignature, KeyError, TypeError):
        return {"error": "Invalid or expired tenant reset link"}, 400

    if not Organizations.objects.filter(subdomain=subdomain, status__in=['active', 'trial']).exists():
        return {"detail": "Organisation access is restricted."}, 403
    return reset_tenant_password(uidb64, reset_token, new_password, subdomain, request)


@transaction.atomic
def reset_tenant_password(uidb64, token, new_password, subdomain, request,
                          *, admin_only=False):
    """
    Validates a tenant-scoped reset token, rechecks active membership in the
    resolved organization, and updates the user's password.
    """

    organization = Organizations.objects.filter(
        subdomain=normalize_subdomain(subdomain)
    ).first()
    if not organization:
        return {"error": "Invalid tenant reset link"}, 400

    try:
        uid = force_str(urlsafe_b64decode(uidb64))
        user = Users.objects.select_for_update().get(pk=uid)
    except Exception:
        return {"error": "Invalid tenant reset link"}, 400

    membership = _resolve_active_tenant_membership(user, organization)
    if membership is None:
        candidate_membership = _resolve_tenant_login_membership(user, organization)
        _log_tenant_login_denied(
            organization=organization,
            request=request,
            action="Denied tenant password reset confirmation",
            reason="Tenant membership is not active for password reset.",
            actor_user=user,
            metadata={"membership_id": getattr(candidate_membership, "pk", None)},
        )
        return {"error": "Tenant membership is not active."}, 403

    if admin_only and not is_tenant_admin_membership(
        user, organization=organization, membership=membership
    ):
        return {"error": "This account is not authorized for tenant administration."}, 403

    if not token_generator.check_token(user, token):
        log_tenant_action(
            organization=organization,
            actor_user=user,
            action="Failed tenant password reset confirmation",
            action_category="auth",
            target_entity_type="password_reset",
            target_entity_id=membership.pk,
            target_display=organization.name,
            result="failed",
            reason="Invalid or expired tenant password reset token.",
            request=request,
            metadata={"membership_id": membership.pk},
        )
        return {"error": "Invalid or expired token"}, 400

    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        return {"error": list(exc.messages)}, 400

    user.set_password(new_password)
    user.updated_at = timezone.now().isoformat()
    user.save(update_fields=["password", "password_changed_at", "updated_at"])

    ActivityLogs.objects.create(
        user=user,
        action="User password changed via tenant reset link",
        log_type="security",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action="Completed tenant password reset",
        action_category="auth",
        target_entity_type="password_reset",
        target_entity_id=membership.pk,
        target_display=organization.name,
        result="success",
        request=request,
        metadata={"membership_id": membership.pk},
    )

    return {"message": "Password reset successful"}, 200

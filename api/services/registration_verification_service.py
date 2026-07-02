import logging
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from api.models import OrganizationRegistrationVerification, Organizations
from api.utils.otp_utils import generate_otp, send_otp_email


logger = logging.getLogger(__name__)

RESERVED_SUBDOMAINS = {
    "admin",
    "api",
    "app",
    "www",
    "dashboard",
    "system",
    "support",
    "billing",
    "auth",
    "login",
    "signup",
    "register",
    "onboarding",
    "synkup",
    "root",
    "superadmin",
}
SUBDOMAIN_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])?$")


def _code_ttl_minutes():
    return getattr(settings, "REGISTRATION_VERIFICATION_CODE_TTL_MINUTES", 10)


def _token_ttl_minutes():
    return getattr(settings, "REGISTRATION_VERIFICATION_TOKEN_TTL_MINUTES", 15)


def _resend_seconds():
    return getattr(settings, "REGISTRATION_VERIFICATION_RESEND_SECONDS", 60)


def registration_verification_skip_allowed():
    return bool(
        getattr(settings, "DEBUG", False) and
        getattr(settings, "ALLOW_UNVERIFIED_ORGANIZATION_REGISTRATION", False)
    )


def normalize_subdomain(value):
    return (value or "").strip().lower()


def validate_subdomain_format(value):
    normalized = normalize_subdomain(value)
    if not normalized:
        return "Subdomain is required."
    if len(normalized) < 3 or len(normalized) > 63:
        return "Subdomain must be between 3 and 63 characters."
    if "--" in normalized:
        return "Subdomain cannot contain consecutive hyphens."
    if not SUBDOMAIN_PATTERN.match(normalized):
        return "Subdomain can only contain lowercase letters, numbers, and hyphens."
    return None


def is_reserved_subdomain(value):
    return normalize_subdomain(value) in RESERVED_SUBDOMAINS


def suggest_available_subdomains(base, limit=3):
    normalized_base = normalize_subdomain(base)
    sanitized_base = slugify(normalized_base).replace("_", "-")
    sanitized_base = re.sub(r"[^a-z0-9-]", "", sanitized_base)
    sanitized_base = re.sub(r"-{2,}", "-", sanitized_base).strip("-")
    if not sanitized_base:
        sanitized_base = "organization"
    if len(sanitized_base) < 3:
        sanitized_base = f"{sanitized_base}org"

    current_year = timezone.now().year
    candidates = [
        sanitized_base,
        f"{sanitized_base}-hq",
        f"{sanitized_base}-app",
        f"{sanitized_base}-{current_year}",
        f"{sanitized_base}-team",
        f"{sanitized_base}-ng",
    ]

    suggestions = []
    seen = set()
    for candidate in candidates:
        candidate = candidate[:63].strip("-")
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)

        if validate_subdomain_format(candidate):
            continue
        if is_reserved_subdomain(candidate):
            continue
        if Organizations.objects.filter(subdomain=candidate).exists():
            continue

        suggestions.append(candidate)
        if len(suggestions) >= limit:
            break

    return suggestions


def get_subdomain_availability_result(value):
    normalized = normalize_subdomain(value)
    format_error = validate_subdomain_format(normalized)
    if format_error:
        return {
            "subdomain": normalized,
            "available": False,
            "reason": "invalid_format",
            "message": format_error,
            "suggestions": suggest_available_subdomains(normalized),
        }

    if is_reserved_subdomain(normalized):
        return {
            "subdomain": normalized,
            "available": False,
            "reason": "reserved",
            "message": "This subdomain is reserved and cannot be used.",
            "suggestions": suggest_available_subdomains(normalized),
        }

    if Organizations.objects.filter(subdomain=normalized).exists():
        return {
            "subdomain": normalized,
            "available": False,
            "reason": "taken",
            "message": "This subdomain is already taken.",
            "suggestions": suggest_available_subdomains(normalized),
        }

    return {
        "subdomain": normalized,
        "available": True,
        "message": "Subdomain is available.",
        "suggestions": [],
    }


def normalize_registration_identity(email, organization_name, subdomain):
    return {
        "email": (email or "").strip().lower(),
        "organization_name": (organization_name or "").strip(),
        "subdomain": normalize_subdomain(subdomain),
    }


def validate_registration_availability(*, organization_name, subdomain):
    errors = {}
    if Organizations.objects.filter(name__iexact=organization_name).exists():
        errors["organization_name"] = "An organization with this name already exists."
    subdomain_result = get_subdomain_availability_result(subdomain)
    if not subdomain_result["available"]:
        reason = subdomain_result.get("reason")
        if reason == "taken":
            errors["subdomain"] = "An organization with this subdomain already exists."
        else:
            errors["subdomain"] = subdomain_result["message"]
    return errors


def _latest_verification_for_email(email):
    return OrganizationRegistrationVerification.objects.filter(
        email=email
    ).order_by("-created_at", "-verification_id").first()


def _create_registration_verification(*, email, organization_name, subdomain, success_message):
    identity = normalize_registration_identity(email, organization_name, subdomain)
    errors = validate_registration_availability(
        organization_name=identity["organization_name"],
        subdomain=identity["subdomain"],
    )
    if errors:
        return errors, 400

    latest = _latest_verification_for_email(identity["email"])
    now = timezone.now()
    if latest and (now - latest.last_sent_at).total_seconds() < _resend_seconds():
        return {
            "error": "Please wait before requesting another verification code."
        }, 429

    OrganizationRegistrationVerification.objects.filter(
        email=identity["email"],
        code_used=False,
        token_used=False,
    ).update(
        code_used=True,
        token_used=True,
        updated_at=now,
    )

    code = generate_otp()
    expires_at = now + timedelta(minutes=_code_ttl_minutes())
    verification = OrganizationRegistrationVerification.objects.create(
        email=identity["email"],
        organization_name=identity["organization_name"],
        subdomain=identity["subdomain"],
        code_hash=make_password(code),
        code_expires_at=expires_at,
    )

    email_sent = send_otp_email(
        identity["email"],
        code,
        "organization registration",
        expires_at,
        expires_minutes=_code_ttl_minutes(),
    )
    if not email_sent:
        verification.delete()
        return {"error": "Verification email could not be sent at this time."}, 503
    logger.info(
        "Organization registration verification sent email=%s subdomain=%s",
        identity["email"],
        identity["subdomain"],
    )
    return {
        "message": success_message
    }, 200


def send_registration_verification(*, email, organization_name, subdomain, request=None):
    return _create_registration_verification(
        email=email,
        organization_name=organization_name,
        subdomain=subdomain,
        success_message="Verification code sent successfully.",
    )


def resend_registration_verification(*, email, organization_name, subdomain, request=None):
    return _create_registration_verification(
        email=email,
        organization_name=organization_name,
        subdomain=subdomain,
        success_message="Verification code resent successfully.",
    )


def verify_registration_code(*, email, code, request=None):
    normalized_email = (email or "").strip().lower()
    verification = OrganizationRegistrationVerification.objects.filter(
        email=normalized_email,
        code_used=False,
    ).order_by("-created_at", "-verification_id").first()

    if not verification:
        return {"error": "Verification code not found."}, 400

    if verification.is_code_expired:
        return {"error": "Verification code has expired."}, 400

    if verification.attempts >= verification.max_attempts:
        return {"error": "Maximum verification attempts exceeded."}, 400

    verification.attempts += 1

    if not check_password(code, verification.code_hash):
        verification.save(update_fields=["attempts", "updated_at"])
        return {"error": "Invalid verification code."}, 400

    verification_token = secrets.token_urlsafe(32)
    verification.code_used = True
    verification.code_verified_at = timezone.now()
    verification.verification_token_hash = make_password(verification_token)
    verification.verification_token_expires_at = timezone.now() + timedelta(minutes=_token_ttl_minutes())
    verification.save(update_fields=[
        "attempts",
        "code_used",
        "code_verified_at",
        "verification_token_hash",
        "verification_token_expires_at",
        "updated_at",
    ])
    logger.info(
        "Organization registration verification confirmed email=%s subdomain=%s",
        verification.email,
        verification.subdomain,
    )
    return {
        "message": "Verification successful.",
        "verification_token": verification_token,
        "expires_in_seconds": _token_ttl_minutes() * 60,
    }, 200


def validate_registration_verification_token(*, email, organization_name, subdomain, verification_token):
    identity = normalize_registration_identity(email, organization_name, subdomain)
    if not verification_token:
        return None, {"verification_token": "Verification token is required."}, 400
    errors = validate_registration_availability(
        organization_name=identity["organization_name"],
        subdomain=identity["subdomain"],
    )
    if errors:
        return None, errors, 400

    verification = OrganizationRegistrationVerification.objects.filter(
        email=identity["email"],
        organization_name__iexact=identity["organization_name"],
        subdomain=identity["subdomain"],
        code_verified_at__isnull=False,
        token_used=False,
    ).order_by("-created_at", "-verification_id").first()

    if not verification:
        return None, {"verification_token": "Verification token not found for this registration request."}, 400

    if verification.is_token_expired:
        return None, {"verification_token": "Verification token has expired."}, 400

    if not verification.verification_token_hash or not check_password(verification_token, verification.verification_token_hash):
        return None, {"verification_token": "Verification token is invalid."}, 400

    return verification, None, 200


@transaction.atomic
def consume_registration_verification_token(verification):
    if verification.token_used:
        raise ValueError("Verification token has already been used.")
    verification.token_used = True
    verification.token_used_at = timezone.now()
    verification.save(update_fields=["token_used", "token_used_at", "updated_at"])
    logger.info(
        "Organization registration verification consumed email=%s subdomain=%s",
        verification.email,
        verification.subdomain,
    )

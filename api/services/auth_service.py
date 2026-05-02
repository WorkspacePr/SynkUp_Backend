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
from base64 import urlsafe_b64encode, urlsafe_b64decode
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str

from rest_framework_simplejwt.tokens import RefreshToken

from api.models import (
    Users,
    EmailOTPCodes,
    LoginSessions,
    ActivityLogs
)

from api.utils.otp_utils import create_email_otp
from api.utils.emailing import send_html_email


logger = logging.getLogger(__name__)
token_generator = PasswordResetTokenGenerator()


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
        return {"error": "User not found"}, 404

    # Get valid, unused, non-expired OTP
    otp = EmailOTPCodes.objects.filter(
        user=user,
        purpose="login",
        used=False,
        expires_at__gt=timezone.now()
    ).first()

    if not otp:
        return {"error": "OTP expired or not found"}, 400

    # Prevent brute-force attempts
    if otp.attempts >= otp.max_attempts:
        return {"error": "Maximum OTP attempts exceeded"}, 400

    # Verify OTP code
    if not check_password(code, otp.code_hash):
        otp.attempts += 1
        otp.save()
        return {
            "error": f"Invalid OTP. {otp.max_attempts - otp.attempts} attempts remaining"
        }, 400

    # Mark OTP as used
    otp.used = True
    otp.save()

    # Create login session record
    LoginSessions.objects.create(
        user=user,
        ip_address=request.META.get("REMOTE_ADDR"),
        device_info=request.META.get("HTTP_USER_AGENT", "")[:255],
        login_time=timezone.now().isoformat()
    )

    # Log login activity
    ActivityLogs.objects.create(
        user=user,
        action="User logged in via OTP",
        log_type="login",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )

    return {
        "message": "Login successful",
        "user": user,
        "tokens": build_token_pair(user, remember=remember)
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
        return {"message": "If the email exists, a reset link will be sent."}

    # Encode user ID
    uidb64 = urlsafe_b64encode(force_bytes(user.pk)).decode("utf-8")

    # Generate secure token
    token = token_generator.make_token(user)

    # Build reset URL
    reset_url = (
        f"{settings.FRONTEND_URL}/reset-password"
        f"?uid={uidb64}&token={token}"
    )

    context = {
        "reset_link": reset_url,
        "expires_minutes": 15,
        "support_email": "support@synkup.app",
        "year": timezone.now().year,
    }
    html = render_to_string("emails/password_reset.html", context)
    text = (
        "We received a password reset request.\n\n"
        f"Use this link within {context['expires_minutes']} minutes:\n"
        f"{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )
    send_html_email("Reset your password", user.email, html, text)

    return {"message": "If the email exists, a reset link will be sent."}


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

    # Set new password
    user.set_password(new_password)
    user.updated_at = timezone.now().isoformat()
    user.save(update_fields=["password", "updated_at"])

    # Log security event
    ActivityLogs.objects.create(
        user=user,
        action="User password changed via reset link",
        log_type="security",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )

    return {"message": "Password reset successful"}, 200

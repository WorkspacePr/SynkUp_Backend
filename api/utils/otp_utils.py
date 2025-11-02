# api/utils/otp_utils.py
import random
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth.hashers import make_password, check_password
from django.conf import settings
from api.models import EmailOTPCodes, Users
from api.utils.emailing import send_html_email  # <-- use the logged helper
import logging

log = logging.getLogger(__name__)

OTP_TTL_MINUTES = 5
OTP_LENGTH = 6


def generate_otp():
    return f"{random.randint(0, 10**OTP_LENGTH - 1):0{OTP_LENGTH}d}"


def send_otp_email(email, code, purpose):
    subject = "Your Verification Code"
    html_body = f"""
    <div style="font-family:Arial,sans-serif">
      <p>Hello,</p>
      <p>Your {purpose.replace('_', ' ')} verification code is:</p>
      <p style="font-size:22px;font-weight:bold;">{code}</p>
      <p>This code expires in {OTP_TTL_MINUTES} minutes.</p>
      <hr/>
      <p>SynkUp Security System</p>
    </div>
    """
    text_body = f"Your {purpose} verification code is {code} (expires in {OTP_TTL_MINUTES} minutes)."
    ok = send_html_email(subject, email, html_body, text_body)
    if not ok:
        log.error("OTP email send failed to=%s purpose=%s", email, purpose)
    return ok


def create_email_otp(user, purpose):
    # optional: cooldown (e.g., 60s) to avoid provider rate-limit
    # recent = EmailOTPCodes.objects.filter(user=user, purpose=purpose, used=False,
    #           created_at__gte=timezone.now()-timedelta(seconds=60)).exists()
    # if recent: return True  # silently skip to avoid spam

    EmailOTPCodes.objects.filter(
        user=user, purpose=purpose, used=False).delete()

    code = generate_otp()
    expires_at = timezone.now() + timedelta(minutes=OTP_TTL_MINUTES)
    hashed = make_password(code)

    EmailOTPCodes.objects.create(
        user=user,
        code_hash=hashed,
        purpose=purpose,
        expires_at=expires_at,
    )

    return send_otp_email(user.email, code, purpose)


def verify_email_otp(user, code: str, purpose: str) -> bool:
    try:
        otp = EmailOTPCodes.objects.filter(
            user=user, purpose=purpose, used=False
        ).latest("created_at")
    except EmailOTPCodes.DoesNotExist:
        return False

    if getattr(otp, "is_expired", False) or otp.attempts >= otp.max_attempts:
        return False

    otp.attempts += 1
    if check_password(code, otp.code_hash):
        otp.used = True
        otp.save(update_fields=["used", "attempts"])
        return True

    otp.save(update_fields=["attempts"])
    return False

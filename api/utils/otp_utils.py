import random
import logging
from datetime import timedelta
from django.template.loader import render_to_string
from django.utils import timezone
from django.contrib.auth.hashers import make_password, check_password
from ..models import EmailOTPCodes
from .emailing import send_html_email

log = logging.getLogger(__name__)

OTP_TTL_MINUTES = 5
OTP_LENGTH = 6


def generate_otp():
    """Generate a 6-digit OTP code"""
    return f"{random.randint(0, 10**OTP_LENGTH - 1):0{OTP_LENGTH}d}"


def send_otp_email(email, code, purpose):
    """Send OTP email to user"""
    subject = "Your Verification Code"
    context = {
        "otp_code_spaced": f"{code[:3]} {code[3:]}",
        "expires_minutes": OTP_TTL_MINUTES,
        "expires_timer": f"{OTP_TTL_MINUTES:02d}:00",
        "support_email": "support@synkup.app",
        "year": timezone.now().year,
    }
    html_body = render_to_string("emails/otp_verification.html", context)
    text_body = f"Your {purpose} verification code is {code} (expires in {OTP_TTL_MINUTES} minutes)."
    
    ok = send_html_email(subject, email, html_body, text_body)
    if not ok:
        log.error("OTP email send failed to=%s purpose=%s", email, purpose)
    else:
        log.info("OTP sent successfully to=%s purpose=%s", email, purpose)
    return ok


def create_email_otp(user, purpose):
    """
    Create and send OTP for user
    
    Args:
        user: User instance
        purpose: Purpose of OTP (e.g., 'login', 'registration', 'password_reset')
    
    Returns:
        bool: True if OTP email sent successfully
    """
    # Optional: Rate limiting to prevent spam
    # recent = EmailOTPCodes.objects.filter(
    #     user=user, 
    #     purpose=purpose, 
    #     used=False,
    #     created_at__gte=timezone.now() - timedelta(seconds=60)
    # ).exists()
    # if recent:
    #     log.warning("Rate limit: OTP requested too soon for user=%s", user.email)
    #     return True  # Silently succeed to avoid revealing timing

    # Delete old unused OTPs for this user/purpose
    EmailOTPCodes.objects.filter(
        user=user, 
        purpose=purpose, 
        used=False
    ).delete()

    # Generate new OTP
    code = generate_otp()
    expires_at = timezone.now() + timedelta(minutes=OTP_TTL_MINUTES)
    hashed = make_password(code)

    # Create OTP record
    EmailOTPCodes.objects.create(
        user=user,
        code_hash=hashed,
        purpose=purpose,
        expires_at=expires_at,
        attempts=0,
        max_attempts=5,
        used=False
    )

    # Send email
    return send_otp_email(user.email, code, purpose)


def verify_email_otp(user, code: str, purpose: str) -> bool:
    """
    Verify OTP code for user
    
    Args:
        user: User instance
        code: OTP code to verify
        purpose: Purpose of OTP
    
    Returns:
        bool: True if OTP is valid and verified
    """
    try:
        otp = EmailOTPCodes.objects.filter(
            user=user, 
            purpose=purpose, 
            used=False
        ).latest("created_at")
    except EmailOTPCodes.DoesNotExist:
        log.warning("OTP not found for user=%s purpose=%s", user.email, purpose)
        return False

    # Check if expired
    if otp.is_expired:
        log.warning("OTP expired for user=%s purpose=%s", user.email, purpose)
        return False

    # Check max attempts
    if otp.attempts >= otp.max_attempts:
        log.warning("OTP max attempts exceeded for user=%s purpose=%s", user.email, purpose)
        return False

    # Increment attempts
    otp.attempts += 1
    
    # Verify code
    if check_password(code, otp.code_hash):
        otp.used = True
        otp.save(update_fields=["used", "attempts"])
        log.info("OTP verified successfully for user=%s purpose=%s", user.email, purpose)
        return True

    # Failed verification
    otp.save(update_fields=["attempts"])
    log.warning("Invalid OTP for user=%s purpose=%s (attempts=%d/%d)", 
                user.email, purpose, otp.attempts, otp.max_attempts)
    return False

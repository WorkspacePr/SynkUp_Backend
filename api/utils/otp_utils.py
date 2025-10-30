import random
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth.hashers import make_password, check_password
from django.core.mail import EmailMultiAlternatives
from django.conf import settings
from api.models import EmailOTPCodes, Users  # adjust import path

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
    msg = EmailMultiAlternatives(
        subject=subject,
        body=f"Your {purpose} verification code is {code}",
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[email],
    )
    msg.attach_alternative(html_body, "text/html")
    msg.send(fail_silently=False)

def create_email_otp(user, purpose):
    # remove old codes
    EmailOTPCodes.objects.filter(user=user, purpose=purpose, used=False).delete()

    code = generate_otp()
    expires_at = timezone.now() + timedelta(minutes=OTP_TTL_MINUTES)
    hashed = make_password(code)

    EmailOTPCodes.objects.create(
        user=user,
        code_hash=hashed,
        purpose=purpose,
        expires_at=expires_at,
    )

    send_otp_email(user.email, code, purpose)
    return True

def verify_email_otp(user, code, purpose):
    try:
        otp = EmailOTPCodes.objects.filter(user=user, purpose=purpose, used=False).latest('created_at')
    except EmailOTPCodes.DoesNotExist:
        return False

    if otp.is_expired or otp.attempts >= otp.max_attempts:
        return False

    otp.attempts += 1
    if check_password(code, otp.code_hash):
        otp.used = True
        otp.save(update_fields=['used', 'attempts'])
        return True

    otp.save(update_fields=['attempts'])
    return False

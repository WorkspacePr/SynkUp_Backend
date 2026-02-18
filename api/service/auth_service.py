from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken
from api.models import LoginSessions, ActivityLogs
from api.utils.otp_utils import create_email_otp


def send_login_otp(user, request):
    create_email_otp(user, "login")

    ActivityLogs.objects.create(
        user=user,
        action="OTP sent for login",
        log_type="security",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )


def complete_login(user, request):
    refresh = RefreshToken.for_user(user)

    LoginSessions.objects.create(
        user=user,
        ip_address=request.META.get("REMOTE_ADDR"),
        device_info=request.META.get("HTTP_USER_AGENT", "")[:255],
        login_time=timezone.now().isoformat()
    )

    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token)
    }

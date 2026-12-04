"""
Authentication Views

Handles:
- User registration
- Login (OTP-based)
- OTP verification
- OTP resend
- Logout
- Password reset (request + confirm)
"""

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from django.contrib.auth.tokens import PasswordResetTokenGenerator

from api.serializers import *
from api.models import Users, EmailOTPCodes
from api.docs.auth_docs import (
    register_docs,
    login_docs,
    verify_otp_docs,
    resend_otp_docs,
    logout_docs,
    request_reset_docs,
    reset_docs,
    profile_docs,
    profile_patch_docs,
    tenant_login_docs,
    tenant_password_reset_confirm_docs,
    tenant_password_reset_request_docs,
    tenant_password_reset_resend_docs,
    tenant_verify_otp_docs,
    tenant_resend_otp_docs,
)

from api.services.auth_service import (
    TENANT_CLAIM_KEYS,
    get_remember_me_refresh_lifetime,
    send_login_otp,
    verify_otp_and_login,
    resend_login_otp as resend_login_otp_service,
    logout_user_session_with_refresh,
    request_password_reset as request_password_reset_service,
    request_tenant_password_reset,
    resend_tenant_password_reset,
    reset_password as reset_password_service,
    reset_member_password,
    reset_tenant_password,
    resend_tenant_login_otp,
    start_tenant_login,
    verify_tenant_login_otp,
)

import logging


logger = logging.getLogger(__name__)
token_generator = PasswordResetTokenGenerator()


# ============================================================
# OPTIONAL THROTTLE (Password Reset Protection)
# ============================================================

try:
    from rest_framework.throttling import AnonRateThrottle

    class ResetThrottle(AnonRateThrottle):
        rate = "5/hour"

except Exception:
    ResetThrottle = None


# ============================================================
# HELPER: CLIENT IP
# ============================================================

def client_ip(request):
    """
    Extracts client IP address, handling reverse proxy setups.
    """
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


REMEMBER_DAYS = 21


class RememberMeTokenRefreshSerializer(TokenRefreshSerializer):
    """
    Preserve the extended remember-me refresh lifetime across token rotation.
    """

    def validate(self, attrs):
        incoming_refresh = RefreshToken(attrs["refresh"])
        remember = bool(incoming_refresh.get("remember", False))

        data = super().validate(attrs)

        if "refresh" in data:
            rotated_refresh = RefreshToken(data["refresh"])
            if remember:
                rotated_refresh["remember"] = True
                rotated_refresh.set_exp(
                    lifetime=get_remember_me_refresh_lifetime()
                )
            for claim_key in TENANT_CLAIM_KEYS:
                if claim_key in incoming_refresh:
                    rotated_refresh[claim_key] = incoming_refresh[claim_key]
            data["refresh"] = str(rotated_refresh)

        return data


class RememberMeTokenRefreshView(TokenRefreshView):
    serializer_class = RememberMeTokenRefreshSerializer


# ============================================================
# REGISTER USER
# ============================================================

@register_docs
@api_view(['POST'])
@permission_classes([AllowAny])
def register_user(request):
    """
    Registers a new user.
    """

    serializer = UserRegistrationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    user = serializer.save()

    return Response({
        "message": "User registered successfully",
        "user": UserSerializer(user).data
    }, status=status.HTTP_201_CREATED)


# ============================================================
# LOGIN (STEP 1 - SEND OTP)
# ============================================================

@login_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def login_user(request):
    """
    Authenticates credentials and sends OTP.
    Does not return tokens directly.
    """

    serializer = LoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    user = serializer.validated_data["user"]

    # Send login OTP
    send_login_otp(user, request)

    return Response({
        "message": "OTP sent",
        "requires_otp": True
    })


login_user.throttle_scope = "auth_login"


# ============================================================
# VERIFY LOGIN OTP (STEP 2)
# ============================================================

@verify_otp_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def verify_login_otp(request):
    """
    Verifies OTP and returns JWT tokens if valid.
    """

    email = request.data.get("email")
    code = request.data.get("code")
    remember = bool(request.data.get("remember", False))

    result, status_code = verify_otp_and_login(
        email,
        code,
        request,
        remember=remember
    )

    if status_code != status.HTTP_200_OK:
        return Response(result, status=status_code)

    return Response({
        "message": result["message"],
        "user": UserSerializer(result["user"]).data,
        "tokens": result["tokens"]
    })


verify_login_otp.throttle_scope = "auth_verify_otp"


# ============================================================
# RESEND LOGIN OTP
# ============================================================

@resend_otp_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def resend_login_otp(request):
    """
    Resends login OTP.
    """

    email = request.data.get("email")

    result, status_code = resend_login_otp_service(email, request)

    return Response(result, status=status_code)


resend_login_otp.throttle_scope = "resend_otp"


# ============================================================
# LOGOUT USER
# ============================================================

@logout_docs
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_user(request):
    """
    Logs out the authenticated user.
    """

    refresh_token = request.data.get("refresh")
    result = logout_user_session_with_refresh(
        request.user,
        request,
        refresh_token=refresh_token,
    )

    return Response(result)


# ============================================================
# PASSWORD RESET REQUEST
# ============================================================

@request_reset_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def request_password_reset(request):
    """
    Sends password reset link to user's email.
    """

    email = request.data.get("email")

    result = request_password_reset_service(email)

    return Response(result)


request_password_reset.throttle_scope = "password_reset_request"


# ============================================================
# PASSWORD RESET CONFIRM
# ============================================================

@reset_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def reset_password(request):
    """
    Validates reset token and updates password.
    """

    uid = request.data.get("uid")
    token = request.data.get("token")
    new_password = request.data.get("new_password")

    result, status_code = reset_password_service(
        uid,
        token,
        new_password,
        request
    )

    return Response(result, status=status_code)


reset_password.throttle_scope = "password_reset_confirm"


@tenant_login_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def tenant_login_user(request):
    serializer = TenantLoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    organization_hint = serializer.validated_data.get("organization_hint") or {}
    result, status_code = start_tenant_login(
        serializer.validated_data["email"],
        serializer.validated_data["password"],
        request,
        subdomain=organization_hint.get("subdomain"),
        remember=bool(serializer.validated_data.get("remember", False)),
        admin_only=True,
    )
    return Response(result, status=status_code)


tenant_login_user.throttle_scope = "tenant_login"


@tenant_verify_otp_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def verify_tenant_login_user_otp(request):
    serializer = TenantLoginVerifySerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    result, status_code = verify_tenant_login_otp(
        serializer.validated_data["challenge_id"],
        serializer.validated_data["code"],
        request,
        admin_only=True,
    )
    return Response(result, status=status_code)


verify_tenant_login_user_otp.throttle_scope = "tenant_login_otp"


@tenant_resend_otp_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def resend_tenant_login_user_otp(request):
    serializer = TenantLoginResendSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    result, status_code = resend_tenant_login_otp(
        serializer.validated_data["challenge_id"],
        request,
        admin_only=True,
    )
    return Response(result, status=status_code)


resend_tenant_login_user_otp.throttle_scope = "tenant_login_resend"


@tenant_password_reset_request_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def request_tenant_password_reset_view(request):
    serializer = TenantPasswordResetRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    result = request_tenant_password_reset(
        serializer.validated_data["email"],
        serializer.validated_data["organization_hint"]["subdomain"],
        request,
        admin_only=True,
    )
    return Response(result)


request_tenant_password_reset_view.throttle_scope = "tenant_password_reset_request"


@tenant_password_reset_resend_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def resend_tenant_password_reset_view(request):
    serializer = TenantPasswordResetRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    result = resend_tenant_password_reset(
        serializer.validated_data["email"],
        serializer.validated_data["organization_hint"]["subdomain"],
        request,
        admin_only=True,
    )
    return Response(result)


resend_tenant_password_reset_view.throttle_scope = "tenant_password_reset_resend"


@tenant_password_reset_confirm_docs
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def reset_tenant_password_view(request):
    serializer = TenantPasswordResetConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    data = serializer.validated_data
    args = (data["uid"], data["token"], data["new_password"],
            data["organization_hint"]["subdomain"], request)
    # Django-signed member links include a colon separator.
    if ":" in data["token"]:
        result, status_code = reset_member_password(*args)
    else:
        result, status_code = reset_tenant_password(*args, admin_only=True)
    return Response(result, status=status_code)


reset_tenant_password_view.throttle_scope = "tenant_password_reset_confirm"


# ============================================================
# AUTHENTICATED USER PROFILE
# ============================================================

@profile_patch_docs
@profile_docs
@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def profile(request):
    """
    Gets or updates the authenticated user's profile.
    """

    if request.method == 'GET':
        return Response({
            "user": UserSerializer(request.user).data
        })

    serializer = UserSerializer(
        request.user,
        data=request.data,
        partial=True
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()

    return Response({
        "user": serializer.data
    })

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
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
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
    profile_docs
)

from api.services.auth_service import (
    get_remember_me_refresh_lifetime,
    send_login_otp,
    verify_otp_and_login,
    resend_login_otp as resend_login_otp_service,
    logout_user_session,
    request_password_reset as request_password_reset_service,
    reset_password as reset_password_service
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

        if remember and "refresh" in data:
            rotated_refresh = RefreshToken(data["refresh"])
            rotated_refresh["remember"] = True
            rotated_refresh.set_exp(
                lifetime=get_remember_me_refresh_lifetime()
            )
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


# ============================================================
# VERIFY LOGIN OTP (STEP 2)
# ============================================================

@verify_otp_docs
@api_view(['POST'])
@permission_classes([AllowAny])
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


# ============================================================
# RESEND LOGIN OTP
# ============================================================

@resend_otp_docs
@api_view(['POST'])
@permission_classes([AllowAny])
def resend_login_otp(request):
    """
    Resends login OTP.
    """

    email = request.data.get("email")

    result, status_code = resend_login_otp_service(email, request)

    return Response(result, status=status_code)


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

    result = logout_user_session(request.user, request)

    return Response(result)


# ============================================================
# PASSWORD RESET REQUEST
# ============================================================

@request_reset_docs
@api_view(['POST'])
@permission_classes([AllowAny])
def request_password_reset(request):
    """
    Sends password reset link to user's email.
    """

    email = request.data.get("email")

    result = request_password_reset_service(email)

    return Response(result)


# ============================================================
# PASSWORD RESET CONFIRM
# ============================================================

@reset_docs
@api_view(['POST'])
@permission_classes([AllowAny])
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


# ============================================================
# AUTHENTICATED USER PROFILE
# ============================================================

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

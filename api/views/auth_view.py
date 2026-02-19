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
    reset_docs
)

from api.services.auth_service import (
    send_login_otp,
    verify_otp_and_login,
    resend_login_otp,
    logout_user_session,
    request_password_reset,
    reset_password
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


REMEMBER_DAYS = 30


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

    result, status_code = verify_otp_and_login(
        email,
        code,
        request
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

    result, status_code = resend_login_otp(email, request)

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
def request_reset(request):
    """
    Sends password reset link to user's email.
    """

    email = request.data.get("email")

    result = request_password_reset(email)

    return Response(result)


# ============================================================
# PASSWORD RESET CONFIRM
# ============================================================

@reset_docs
@api_view(['POST'])
@permission_classes([AllowAny])
def confirm_reset(request):
    """
    Validates reset token and updates password.
    """

    uid = request.data.get("uid")
    token = request.data.get("token")
    new_password = request.data.get("new_password")

    result, status_code = reset_password(
        uid,
        token,
        new_password,
        request
    )

    return Response(result, status=status_code)

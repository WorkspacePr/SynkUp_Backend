"""
Authentication Views
Handles user registration, login, logout, OTP verification, and password reset
"""
from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.throttling import ScopedRateThrottle

from django.contrib.auth import login, logout
from django.utils import timezone
from django.db.models import Q
from django.utils.encoding import force_bytes
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.conf import settings
from django.utils.encoding import force_str

# from api.models import 
from api.serializers import *
from base64 import urlsafe_b64encode, urlsafe_b64decode
from datetime import timedelta, datetime
from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiExample

from api.models import Users, EmailOTPCodes
from api.utils.emailing import send_html_email
from api.utils.otp_utils import create_email_otp
from api.serializers_docs import (
    RegisterRequest, RegisterResponse,
    LoginRequest, LoginStep1Response,
    VerifyLoginOtpRequest, VerifyLoginOtpResponse,
    PasswordResetEmailRequest, PasswordResetSimpleResponse,
    DoResetRequest, ResendLoginOtpRequest, SimpleMessageResponse
)

import logging
import hashlib

logger = logging.getLogger(__name__)

token_generator = PasswordResetTokenGenerator()

# Basic rate-limit to avoid abuse
try:
    from rest_framework.throttling import AnonRateThrottle

    class ResetThrottle(AnonRateThrottle):
        rate = "5/hour"
except Exception:
    ResetThrottle = None


def client_ip(request):
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


REMEMBER_DAYS = 30


def _hash_remember_token(raw: str) -> str:
    # simple fast hash (token itself stays only in cookie)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@api_view(['POST'])
@permission_classes([AllowAny])
def register_user(request):
    """User registration endpoint"""
    serializer = UserRegistrationSerializer(data=request.data)
    if serializer.is_valid():
        user = serializer.save()

        # Create JWT tokens
        refresh = RefreshToken.for_user(user)

        return Response({
            'message': 'User registered successfully',
            'user': UserSerializer(user).data,
            'tokens': {
                'refresh': str(refresh),
                'access': str(refresh.access_token),
            }
        }, status=status.HTTP_201_CREATED)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([AllowAny])
def login_user(request):
    """User login endpoint - sends OTP instead of returning tokens directly"""
    serializer = LoginSerializer(data=request.data)
    if serializer.is_valid():
        user = serializer.validated_data['user']

        # Send OTP email
        try:
            create_email_otp(user, "login")

            return Response({
                'success': True,
                'message': 'OTP sent to your email',
                'user_id': user.user_id,
                'requires_otp': True
            })
        except Exception as e:
            logger.exception(f"Failed to send OTP: {e}")
            return Response({
                'success': False,
                'message': 'Failed to send OTP. Please try again.'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([AllowAny])
def verify_login_otp(request):
    """Verify OTP code during login"""
    email = request.data.get('email')
    code = request.data.get('code')

    if not email or not code:
        return Response({
            'error': 'Email and OTP code are required'
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        # Find user
        user = Users.objects.get(email=email)

        # Find valid OTP
        otp = EmailOTPCodes.objects.filter(
            user=user,
            purpose='login',
            used=False,
            expires_at__gt=timezone.now()
        ).first()

        if not otp:
            return Response({
                'success': False,
                'message': 'OTP expired or not found'
            }, status=status.HTTP_400_BAD_REQUEST)

        # Check max attempts
        if otp.attempts >= otp.max_attempts:
            return Response({
                'success': False,
                'message': 'Maximum OTP attempts exceeded'
            }, status=status.HTTP_400_BAD_REQUEST)

        # Verify code (compare with hash)
        from django.contrib.auth.hashers import check_password

        if not check_password(code, otp.code_hash):
            # Increment attempts
            otp.attempts += 1
            otp.save()

            return Response({
                'success': False,
                'message': f'Invalid OTP. {otp.max_attempts - otp.attempts} attempts remaining'
            }, status=status.HTTP_400_BAD_REQUEST)

        # Mark OTP as used
        otp.used = True
        otp.save()

        # Create login session
        LoginSessions.objects.create(
            user=user,
            ip_address=request.META.get('REMOTE_ADDR'),
            device_info=request.META.get('HTTP_USER_AGENT', '')[:255],
            login_time=timezone.now().isoformat()
        )

        # Log activity
        ActivityLogs.objects.create(
            user=user,
            action='User logged in via OTP',
            log_type='login',
            timestamp=timezone.now().isoformat(),
            ip_address=request.META.get('REMOTE_ADDR')
        )

        # Create JWT tokens
        refresh = RefreshToken.for_user(user)

        return Response({
            'success': True,
            'message': 'Login successful',
            'user': UserSerializer(user).data,
            'tokens': {
                'refresh': str(refresh),
                'access': str(refresh.access_token),
            }
        })

    except Users.DoesNotExist:
        return Response({
            'success': False,
            'message': 'User not found'
        }, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        logger.exception(f"OTP verification error: {e}")
        return Response({
            'success': False,
            'message': 'Verification failed'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([AllowAny])
def resend_login_otp(request):
    """Resend OTP code for login"""
    email = request.data.get('email')

    if not email:
        return Response({
            'success': False,
            'message': 'Email is required'
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        user = Users.objects.get(email=email)

        # Invalidate old OTPs
        EmailOTPCodes.objects.filter(
            user=user,
            purpose='login',
            used=False
        ).update(used=True)

        # Send new OTP
        create_email_otp(user, "login")

        # Log activity
        ActivityLogs.objects.create(
            user=user,
            action='OTP resent for login',
            log_type='security',
            timestamp=timezone.now().isoformat(),
            ip_address=request.META.get('REMOTE_ADDR')
        )

        return Response({
            'success': True,
            'message': 'OTP sent successfully'
        })

    except Users.DoesNotExist:
        return Response({
            'success': True,
            'message': 'If email exists, OTP will be sent'
        })
    except Exception as e:
        logger.exception(f"Failed to resend OTP: {e}")
        return Response({
            'success': False,
            'message': 'Failed to send OTP'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_user(request):
    """User logout endpoint"""
    # Update last login session
    session = LoginSessions.objects.filter(
        user=request.user,
        logout_time__isnull=True
    ).order_by('-session_id').first()

    if session:
        session.logout_time = timezone.now().isoformat()
        session.save()

    # Log activity
    ActivityLogs.objects.create(
        user=request.user,
        action='User logged out',
        log_type='logout',
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get('REMOTE_ADDR')
    )

    return Response({'message': 'Logout successful'})


@api_view(['POST'])
@permission_classes([AllowAny])
def request_password_reset(request):
    """
    Always return success text to avoid user enumeration.
    If the email exists, send a signed reset link to the frontend.
    """
    email = (request.data.get("email") or "").strip()
    if not email:
        return Response({"message": "If the email exists, a reset link will be sent."})

    try:
        user = Users.objects.get(email=email)
    except Users.DoesNotExist:
        # Same response either way
        return Response({"message": "If the email exists, a reset link will be sent."})

    # Build uid & token
    uidb64 = urlsafe_b64encode(force_bytes(user.pk)).decode("utf-8")
    token = token_generator.make_token(user)

    # Link the frontend will open to show "set new password" form
    reset_url = f"{settings.FRONTEND_URL}/reset-password?uid={uidb64}&token={token}"

    # Send email
    subject = "Reset your password"
    html = f"""
    <div style="font-family:Inter,Arial,sans-serif;color:#111;line-height:1.6">
      <p>Hello,</p>
      <p>We received a request to reset your password. Click the button below:</p>
      <p>
        <a href="{reset_url}" style="background:#111;color:#fff;padding:10px 16px;
           text-decoration:none;border-radius:8px;display:inline-block">
          Reset Password
        </a>
      </p>
      <p>Or paste this link in your browser:<br/>{reset_url}</p>
      <p>If you didn’t request this, you can ignore this email.</p>
      <hr/>
      <p style="color:#666">SynkUp</p>
    </div>
    """
    send_html_email(subject, user.email, html)

    return Response({"message": "If the email exists, a reset link will be sent."})


@api_view(['POST'])
@permission_classes([AllowAny])
def reset_password(request):
    """
    Body: { "uid": "<uidb64>", "token": "<token>", "new_password": "..." }
    Verifies token using Django's PasswordResetTokenGenerator and sets new password.
    Sends a confirmation email after success.
    """
    uidb64 = request.data.get("uid")
    token = request.data.get("token")
    new_password = request.data.get("new_password")

    if not uidb64 or not token or not new_password:
        return Response({"error": "Invalid request"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        uid = force_str(urlsafe_b64decode(uidb64))
        user = Users.objects.get(pk=uid)
    except Exception:
        return Response({"error": "Invalid link"}, status=status.HTTP_400_BAD_REQUEST)

    if not token_generator.check_token(user, token):
        return Response({"error": "Invalid or expired token"}, status=status.HTTP_400_BAD_REQUEST)

    # Change password securely
    user.set_password(new_password)
    user.updated_at = timezone.now().isoformat()
    user.save(update_fields=["password", "updated_at"])

    # Send "Password Changed" notification email
    subject = "Your password has been changed"
    html = f"""
    <div style="font-family:Inter,Arial,sans-serif;color:#111;line-height:1.6">
      <p>Hello {user.username or 'User'},</p>
      <p>This is a confirmation that your account password for
         <b>projectworkspace.com.ng</b> was changed successfully on
         {timezone.now().strftime('%B %d, %Y at %I:%M %p')}.</p>

      <p>If <strong>you</strong> made this change, no further action is needed.</p>
      <p>If <strong>you did not</strong> change your password, please reset it immediately or contact support.</p>

      <hr/>
      <p style="color:#666;font-size:12px">
        This email was sent automatically by SynkUp Security.
      </p>
    </div>
    """
    text = (
        f"Hello {user.username or 'User'},\n\n"
        "Your account password was successfully changed.\n\n"
        "If this wasn't you, please reset it immediately or contact support."
    )

    send_html_email(subject, user.email, html, text)

    from api.models import ActivityLogs

    ActivityLogs.objects.create(
        user=user,
        action="User password changed via reset link",
        log_type="security",
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get("REMOTE_ADDR")
    )

    return Response({"message": "Password reset successful"})

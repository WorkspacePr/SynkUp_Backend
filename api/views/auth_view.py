"""
Authentication Views
Handles user registration, login, logout, OTP verification, and password reset
"""
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework import status
from rest_framework_simplejwt.tokens import RefreshToken
from django.utils import timezone
from django.core.cache import cache
import secrets
import random

from ..models import Users, LoginSessions, ActivityLogs, PasswordResetRequests
from ..serializers import UserRegistrationSerializer, LoginSerializer, UserSerializer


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
    """User login endpoint"""
    serializer = LoginSerializer(data=request.data)
    if serializer.is_valid():
        user = serializer.validated_data['user']
        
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
            action='User logged in',
            log_type='login',
            timestamp=timezone.now().isoformat(),
            ip_address=request.META.get('REMOTE_ADDR')
        )
        
        # Create JWT tokens
        refresh = RefreshToken.for_user(user)
        
        return Response({
            'message': 'Login successful',
            'user': UserSerializer(user).data,
            'tokens': {
                'refresh': str(refresh),
                'access': str(refresh.access_token),
            }
        })
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([AllowAny])
def verify_login_otp(request):
    """Verify OTP code during login"""
    email = request.data.get('email')
    otp_code = request.data.get('otp_code')
    
    if not email or not otp_code:
        return Response({
            'error': 'Email and OTP code are required'
        }, status=status.HTTP_400_BAD_REQUEST)
    
    # Get stored OTP from cache
    cache_key = f'login_otp_{email}'
    stored_otp = cache.get(cache_key)
    
    if not stored_otp:
        return Response({
            'error': 'OTP expired or not found. Please request a new one.'
        }, status=status.HTTP_400_BAD_REQUEST)
    
    if str(stored_otp) != str(otp_code):
        return Response({
            'error': 'Invalid OTP code'
        }, status=status.HTTP_400_BAD_REQUEST)
    
    try:
        user = Users.objects.get(email=email)
        
        # Clear the OTP from cache
        cache.delete(cache_key)
        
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
            'message': 'OTP verified successfully',
            'user': UserSerializer(user).data,
            'tokens': {
                'refresh': str(refresh),
                'access': str(refresh.access_token),
            }
        })
    except Users.DoesNotExist:
        return Response({
            'error': 'User not found'
        }, status=status.HTTP_404_NOT_FOUND)


@api_view(['POST'])
@permission_classes([AllowAny])
def resend_login_otp(request):
    """Resend OTP code for login"""
    email = request.data.get('email')
    
    if not email:
        return Response({
            'error': 'Email is required'
        }, status=status.HTTP_400_BAD_REQUEST)
    
    try:
        user = Users.objects.get(email=email)
        
        # Generate new OTP (6 digits)
        otp_code = random.randint(100000, 999999)
        
        # Store OTP in cache with 5 minute expiry
        cache_key = f'login_otp_{email}'
        cache.set(cache_key, otp_code, timeout=300)  # 5 minutes
        
        # Here you would send OTP via email/SMS
        # send_otp_email(user.email, otp_code)
        # For development, you might want to log it
        print(f'OTP for {email}: {otp_code}')
        
        # Log activity
        ActivityLogs.objects.create(
            user=user,
            action='OTP resent for login',
            log_type='security',
            timestamp=timezone.now().isoformat(),
            ip_address=request.META.get('REMOTE_ADDR')
        )
        
        return Response({
            'message': 'OTP sent successfully',
            'email': email
        })
    except Users.DoesNotExist:
        # Don't reveal if user exists or not for security
        return Response({
            'message': 'If email exists, OTP will be sent'
        })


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
    """Request password reset"""
    email = request.data.get('email')
    try:
        user = Users.objects.get(email=email)
        
        # Generate reset token
        reset_token = secrets.token_urlsafe(32)
        
        # Create reset request
        PasswordResetRequests.objects.create(
            user=user,
            reset_token=reset_token,
            expires_at=(timezone.now() + timezone.timedelta(hours=24)).isoformat(),
            used=False
        )
        
        # Here you would send email with reset token
        # send_password_reset_email(user.email, reset_token)
        
        return Response({'message': 'Password reset link sent to email'})
    except Users.DoesNotExist:
        return Response({'message': 'If email exists, reset link will be sent'})


@api_view(['POST'])
@permission_classes([AllowAny])
def reset_password(request):
    """Reset password using token"""
    token = request.data.get('token')
    new_password = request.data.get('new_password')
    
    try:
        reset_request = PasswordResetRequests.objects.get(
            reset_token=token,
            used=False
        )
        
        # Check if token is expired
        if timezone.now().isoformat() > reset_request.expires_at:
            return Response({'error': 'Reset token has expired'}, 
                          status=status.HTTP_400_BAD_REQUEST)
        
        # Update password
        user = reset_request.user
        user.set_password(new_password)
        user.updated_at = timezone.now().isoformat()
        user.save()
        
        # Mark token as used
        reset_request.used = True
        reset_request.save()
        
        return Response({'message': 'Password reset successful'})
    except PasswordResetRequests.DoesNotExist:
        return Response({'error': 'Invalid reset token'}, 
                      status=status.HTTP_400_BAD_REQUEST)
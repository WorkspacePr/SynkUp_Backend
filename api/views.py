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

from .models import *
from .serializers import *
from base64 import urlsafe_b64encode, urlsafe_b64decode
from datetime import timedelta, datetime
from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiExample

from api.models import Users
from api.utils.emailing import send_html_email
from api.utils import otp_utils
from .serializers_docs import (
    RegisterRequest, RegisterResponse,
    LoginRequest, LoginStep1Response,
    VerifyLoginOtpRequest, VerifyLoginOtpResponse,
    PasswordResetEmailRequest, PasswordResetSimpleResponse,
    DoResetRequest, ResendLoginOtpRequest, SimpleMessageResponse
)

import secrets
import hashlib


# ============ Authentication Views ============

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


def _set_refresh_cookie(resp, refresh, remember: bool):
    secure = True  # you're on Render over HTTPS
    max_age = (REMEMBER_DAYS*24*3600) if remember else (7*24*3600)
    # If you prefer cookies for refresh token (optional):
    # resp.set_cookie("refresh_token", str(refresh), max_age=max_age, httponly=True, secure=secure, samesite="None", path="/")
    return resp


@extend_schema(
    tags=["auth"],
    request=RegisterRequest,
    responses={201: RegisterResponse}
)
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


@extend_schema(
    tags=["auth"],
    request=LoginRequest,
    responses=LoginStep1Response
)
@api_view(['POST'])
@permission_classes([AllowAny])
def login_user(request):
    """Login Step 1: send OTP after password check"""
    serializer = LoginSerializer(data=request.data)
    if serializer.is_valid():
        user = serializer.validated_data['user']
        # Step 1: send OTP to email
        from api.utils.otp_utils import create_email_otp
        create_email_otp(user, "login")
        return Response({
            'message': 'OTP has been sent to your registered email',
            'user_id': user.user_id,
        })
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    tags=["auth"],
    request=VerifyLoginOtpRequest,
    responses=VerifyLoginOtpResponse
)
@api_view(['POST'])
@permission_classes([AllowAny])
def verify_login_otp(request):
    """Login Step 2: verify OTP and issue tokens"""
    remember = bool(request.data.get('remember')
                    in (True, "true", "1", 1, "on"))

    user_id = request.data.get('user_id')
    code = request.data.get('code')
    try:
        user = Users.objects.get(user_id=user_id)
    except Users.DoesNotExist:
        return Response({'error': 'User not found'}, status=400)

    if not otp_utils.verify_email_otp(user, code, "login"):
        return Response({"error": "Invalid or expired OTP"}, status=400)

    refresh = RefreshToken.for_user(user)
    access = refresh.access_token

    LoginSessions.objects.create(
        user=user,
        ip_address=request.META.get(
            'HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR')),
        device_info=request.META.get('HTTP_USER_AGENT', '')[:255],
        login_time=timezone.now().isoformat()
    )
    ActivityLogs.objects.create(
        user=user,
        action='User logged in (via OTP)',
        log_type='login',
        timestamp=timezone.now().isoformat(),
        ip_address=request.META.get(
            'HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR')),
    )

    payload = {
        'message': 'Login successful',
        'tokens': {'refresh': str(refresh), 'access': str(access)},
        'user': UserSerializer(user).data
    }
    resp = Response(payload, status=200)

    # Remember me cookie + DB record
    if remember:
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_remember_token(raw_token)
        expires_at = (timezone.now() +
                      timedelta(days=REMEMBER_DAYS)).isoformat()

        RememberTokens.objects.update_or_create(
            user=user,
            defaults={'token_value': token_hash, 'expires_at': expires_at}
        )

        resp.set_cookie(
            "remember_token",
            raw_token,               # only the hash is stored in DB
            max_age=REMEMBER_DAYS*24*3600,
            httponly=True,
            secure=True,             # Render over HTTPS
            samesite="None",         # cross-site frontend on Vercel
            path="/"
        )

    # If you want cookie refresh strategy, also call _set_refresh_cookie(resp, refresh, remember)

    return resp


@extend_schema(
    tags=["auth"],
    request=ResendLoginOtpRequest,
    responses=SimpleMessageResponse,
    examples=[
        OpenApiExample(
            "Resend with user_id",
            value={"user_id": 42},
        ),
        OpenApiExample(
            "Resend with email",
            value={"email": "user@example.com"},
        ),
    ],
)
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def resend_login_otp(request):
    """Resend OTP for login step. Accepts user_id (preferred) or email."""
    serializer = ResendLoginOtpRequest(data=request.data)
    serializer.is_valid(raise_exception=True)

    user = None
    user_id = serializer.validated_data.get("user_id")
    email = serializer.validated_data.get("email")

    try:
        if user_id:
            user = Users.objects.get(user_id=user_id)
        else:
            user = Users.objects.get(email=email)
    except Users.DoesNotExist:
        # Don't leak existence — return same generic message
        return Response({"message": "If the account exists, an OTP was sent."})

    # Reuse your helper
    from api.utils.otp_utils import create_email_otp
    create_email_otp(user, "login")

    return Response({"message": "OTP resent. Check your email."})


resend_login_otp.throttle_scope = "resend_otp"


@extend_schema(tags=["auth"], request=None, responses={"200": OpenApiResponse(description="Logout successful")})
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
    
    try:
        RememberTokens.objects.filter(user=request.user).delete()
    except Exception:
        pass
    resp = Response({'message': 'Logout successful'})
    resp.delete_cookie("remember_token", path="/")
    return resp


@extend_schema(
    tags=["auth"],
    request=PasswordResetEmailRequest,
    responses=PasswordResetSimpleResponse
)
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ResetThrottle] if ResetThrottle else [])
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


@extend_schema(
    tags=["auth"],
    request=DoResetRequest,
    responses=PasswordResetSimpleResponse
)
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

# For App
@extend_schema(tags=["auth"], request=None, responses=VerifyLoginOtpResponse)
@api_view(['POST'])
@permission_classes([AllowAny])
def resume_session(request):
    raw = request.COOKIES.get("remember_token")
    if not raw:
        return Response({"error": "No remember token"}, status=401)

    token_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    now_iso = timezone.now().isoformat()

    try:
        rec = RememberTokens.objects.select_related(
            "user").get(token_value=token_hash)
    except RememberTokens.DoesNotExist:
        return Response({"error": "Invalid token"}, status=401)

    # simple string compare (your field is CharField); if you switch to DateTimeField, parse/compare properly
    if rec.expires_at <= now_iso:
        return Response({"error": "Token expired"}, status=401)

    user = rec.user
    refresh = RefreshToken.for_user(user)
    access = refresh.access_token

    payload = {
        "message": "Session resumed",
        "tokens": {"refresh": str(refresh), "access": str(access)},
        "user": UserSerializer(user).data
    }
    resp = Response(payload, status=200)
    # Optionally rotate remember token here (defense-in-depth)
    return resp


# ============ User Management ============

class UserViewSet(viewsets.ModelViewSet):
    queryset = Users.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        # Users can see only their own data or admins can see all
        if self.request.user.is_superuser:
            return Users.objects.all()
        return Users.objects.filter(user_id=self.request.user.user_id)

    @action(detail=False, methods=['get'])
    def me(self, request):
        """Get current user profile"""
        serializer = self.get_serializer(request.user)
        return Response(serializer.data)

    @action(detail=False, methods=['put', 'patch'])
    def update_profile(self, request):
        """Update current user profile"""
        user = request.user
        user.updated_at = timezone.now().isoformat()

        serializer = self.get_serializer(user, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class UserProfileViewSet(viewsets.ModelViewSet):
    queryset = UserProfile.objects.all()
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return UserProfile.objects.filter(user=self.request.user)


# ============ Organization Management ============

class OrganizationViewSet(viewsets.ModelViewSet):
    queryset = Organizations.objects.all()
    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        # Get organizations user belongs to
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Organizations.objects.filter(organization_id__in=user_orgs)

    def perform_create(self, serializer):
        org = serializer.save()

        # Add creator as organization admin
        OrganizationUsers.objects.create(
            organization=org,
            user=self.request.user,
            role_in_org='admin'
        )

        # Log activity
        ActivityLogs.objects.create(
            user=self.request.user,
            action=f'Created organization: {org.name}',
            log_type='organization',
            timestamp=timezone.now().isoformat()
        )

    @action(detail=True, methods=['get'])
    def members(self, request, pk=None):
        """Get organization members"""
        org = self.get_object()
        members = OrganizationUsers.objects.filter(organization=org)
        serializer = OrganizationUserSerializer(members, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def add_member(self, request, pk=None):
        """Add member to organization"""
        org = self.get_object()
        user_id = request.data.get('user_id')
        role = request.data.get('role_in_org', 'member')

        try:
            user = Users.objects.get(user_id=user_id)
            org_user, created = OrganizationUsers.objects.get_or_create(
                organization=org,
                user=user,
                defaults={'role_in_org': role}
            )

            if created:
                return Response({'message': 'Member added successfully'})
            return Response({'message': 'User already a member'},
                            status=status.HTTP_400_BAD_REQUEST)
        except Users.DoesNotExist:
            return Response({'error': 'User not found'},
                            status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=['post'])
    def remove_member(self, request, pk=None):
        """Remove member from organization"""
        org = self.get_object()
        user_id = request.data.get('user_id')

        deleted = OrganizationUsers.objects.filter(
            organization=org,
            user_id=user_id
        ).delete()

        if deleted[0] > 0:
            return Response({'message': 'Member removed successfully'})
        return Response({'error': 'Member not found'},
                        status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=['get'])
    def modules(self, request, pk=None):
        """Get organization modules"""
        org = self.get_object()
        modules = OrganizationModules.objects.filter(organization=org)
        serializer = OrganizationModuleSerializer(modules, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def enable_module(self, request, pk=None):
        """Enable module for organization"""
        org = self.get_object()
        module_id = request.data.get('module_id')

        try:
            module = Modules.objects.get(module_id=module_id)
            org_module, created = OrganizationModules.objects.get_or_create(
                organization=org,
                module=module,
                defaults={'is_enabled': True}
            )

            if not created:
                org_module.is_enabled = True
                org_module.save()

            return Response({'message': 'Module enabled successfully'})
        except Modules.DoesNotExist:
            return Response({'error': 'Module not found'},
                            status=status.HTTP_404_NOT_FOUND)


class DepartmentViewSet(viewsets.ModelViewSet):
    queryset = Departments.objects.all()
    serializer_class = DepartmentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Departments.objects.filter(organization_id__in=user_orgs)


class TeamViewSet(viewsets.ModelViewSet):
    queryset = Teams.objects.all()
    serializer_class = TeamSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Teams.objects.filter(
            department__organization_id__in=user_orgs
        )


# ============ Module Management ============

class ModuleViewSet(viewsets.ModelViewSet):
    queryset = Modules.objects.all()
    serializer_class = ModuleSerializer
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['get'])
    def available(self, request):
        """Get available modules"""
        modules = Modules.objects.filter(is_active=True)
        serializer = self.get_serializer(modules, many=True)
        return Response(serializer.data)


# ============ Billing ============

class BillingViewSet(viewsets.ModelViewSet):
    queryset = Billing.objects.all()
    serializer_class = BillingSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Billing.objects.filter(organization_id__in=user_orgs)

    @action(detail=True, methods=['post'])
    def process_payment(self, request, pk=None):
        """Process payment for billing"""
        billing = self.get_object()
        payment_method = request.data.get('payment_method')

        # Here you would integrate with payment gateway
        # For now, just update status
        billing.payment_status = 'paid'
        billing.payment_method = payment_method
        billing.save()

        return Response({'message': 'Payment processed successfully'})


# ============ Notifications ============

class NotificationViewSet(viewsets.ModelViewSet):
    queryset = Notifications.objects.all()
    serializer_class = NotificationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Notifications.objects.filter(user=self.request.user)

    @action(detail=False, methods=['get'])
    def unread(self, request):
        """Get unread notifications"""
        notifications = self.get_queryset().filter(
            status='unread'
        ).order_by('-notification_id')
        serializer = self.get_serializer(notifications, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def mark_read(self, request, pk=None):
        """Mark notification as read"""
        notification = self.get_object()
        notification.status = 'read'
        notification.save()
        return Response({'message': 'Notification marked as read'})

    @action(detail=False, methods=['post'])
    def mark_all_read(self, request):
        """Mark all notifications as read"""
        self.get_queryset().filter(status='unread').update(status='read')
        return Response({'message': 'All notifications marked as read'})


# ============ Activity Logs ============

class ActivityLogViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ActivityLogs.objects.all()
    serializer_class = ActivityLogSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if self.request.user.is_superuser:
            return ActivityLogs.objects.all().order_by('-log_id')
        return ActivityLogs.objects.filter(
            user=self.request.user
        ).order_by('-log_id')

    @action(detail=False, methods=['get'])
    def recent(self, request):
        """Get recent activity logs"""
        logs = self.get_queryset()[:50]
        serializer = self.get_serializer(logs, many=True)
        return Response(serializer.data)


# ============ Invitations ============

class InvitationViewSet(viewsets.ModelViewSet):
    queryset = Invitations.objects.all()
    serializer_class = InvitationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Invitations.objects.filter(
            Q(organization_id__in=user_orgs) | Q(invited_by=self.request.user)
        )

    @action(detail=True, methods=['post'])
    def accept(self, request, pk=None):
        """Accept invitation"""
        invitation = self.get_object()

        # Check if invitation is for current user's email
        if invitation.invited_email != request.user.email:
            return Response({'error': 'This invitation is not for you'},
                            status=status.HTTP_403_FORBIDDEN)

        if invitation.status != 'pending':
            return Response({'error': 'Invitation already processed'},
                            status=status.HTTP_400_BAD_REQUEST)

        # Add user to organization
        OrganizationUsers.objects.create(
            organization=invitation.organization,
            user=request.user,
            role_in_org='member'
        )

        invitation.status = 'accepted'
        invitation.save()

        return Response({'message': 'Invitation accepted successfully'})

    @action(detail=True, methods=['post'])
    def decline(self, request, pk=None):
        """Decline invitation"""
        invitation = self.get_object()

        if invitation.invited_email != request.user.email:
            return Response({'error': 'This invitation is not for you'},
                            status=status.HTTP_403_FORBIDDEN)

        invitation.status = 'declined'
        invitation.save()

        return Response({'message': 'Invitation declined'})


# ============ Roles & Permissions ============

class RoleViewSet(viewsets.ModelViewSet):
    queryset = Roles.objects.all()
    serializer_class = RoleSerializer
    permission_classes = [IsAuthenticated]

    @action(detail=True, methods=['get'])
    def permissions(self, request, pk=None):
        """Get role permissions"""
        role = self.get_object()
        role_perms = RolePermissions.objects.filter(role=role)
        serializer = RolePermissionSerializer(role_perms, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def add_permission(self, request, pk=None):
        """Add permission to role"""
        role = self.get_object()
        permission_id = request.data.get('permission_id')

        try:
            permission = Permissions.objects.get(permission_id=permission_id)
            RolePermissions.objects.get_or_create(
                role=role,
                permission=permission
            )
            return Response({'message': 'Permission added successfully'})
        except Permissions.DoesNotExist:
            return Response({'error': 'Permission not found'},
                            status=status.HTTP_404_NOT_FOUND)


class PermissionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Permissions.objects.all()
    serializer_class = PermissionSerializer
    permission_classes = [IsAuthenticated]


# ============ Reports ============

class ReportViewSet(viewsets.ModelViewSet):
    queryset = Reports.objects.all()
    serializer_class = ReportSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Reports.objects.filter(generated_by=self.request.user)

    def perform_create(self, serializer):
        serializer.save(generated_by=self.request.user, status='pending')

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        """Review a report"""
        report = self.get_object()
        report.reviewed_by = request.user
        report.status = request.data.get('status', 'reviewed')
        report.save()
        return Response({'message': 'Report reviewed successfully'})


# ============ Support Tickets ============

class SupportTicketViewSet(viewsets.ModelViewSet):
    queryset = SupportTickets.objects.all()
    serializer_class = SupportTicketSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if self.request.user.is_superuser:
            return SupportTickets.objects.all()
        return SupportTickets.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        """Resolve support ticket"""
        ticket = self.get_object()
        ticket.status = 'resolved'
        ticket.resolved_by = request.user
        ticket.save()
        return Response({'message': 'Ticket resolved successfully'})


# ============ Settings ============

class SettingsViewSet(viewsets.ModelViewSet):
    queryset = Settings.objects.all()
    serializer_class = SettingsSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Settings.objects.filter(user=self.request.user)

    @action(detail=False, methods=['get'])
    def get_by_key(self, request):
        """Get setting by key"""
        key = request.query_params.get('key')
        try:
            setting = Settings.objects.get(user=request.user, key=key)
            serializer = self.get_serializer(setting)
            return Response(serializer.data)
        except Settings.DoesNotExist:
            return Response({'error': 'Setting not found'},
                            status=status.HTTP_404_NOT_FOUND)


# ============ System Management ============

class SystemHealthViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = SystemHealth.objects.all()
    serializer_class = SystemHealthSerializer
    permission_classes = [IsAuthenticated]


class SystemConfigurationViewSet(viewsets.ModelViewSet):
    queryset = SystemConfigurations.objects.all()
    serializer_class = SystemConfigurationSerializer
    permission_classes = [IsAuthenticated]


# ============ Two-Factor Authentication ============

class TwoFactorAuthViewSet(viewsets.ModelViewSet):
    queryset = TwoFactorAuth.objects.all()
    serializer_class = TwoFactorAuthSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return TwoFactorAuth.objects.filter(user=self.request.user)

    @action(detail=False, methods=['post'])
    def enable(self, request):
        """Enable 2FA for user"""
        import pyotp

        # Generate secret key
        secret = pyotp.random_base32()

        tfa, created = TwoFactorAuth.objects.get_or_create(
            user=request.user,
            defaults={
                'tfa_type': 'totp',
                'secret_key': secret,
                'is_enabled': False,
                'created_at': timezone.now().isoformat()
            }
        )

        if not created:
            tfa.secret_key = secret
            tfa.save()

        # Generate QR code URL
        totp = pyotp.TOTP(secret)
        qr_url = totp.provisioning_uri(
            name=request.user.email,
            issuer_name='Your App Name'
        )

        return Response({
            'secret': secret,
            'qr_url': qr_url,
            'message': 'Scan QR code with authenticator app'
        })

    @action(detail=False, methods=['post'])
    def verify(self, request):
        """Verify 2FA code"""
        import pyotp

        code = request.data.get('code')

        try:
            tfa = TwoFactorAuth.objects.get(user=request.user)
            totp = pyotp.TOTP(tfa.secret_key)

            if totp.verify(code):
                tfa.is_enabled = True
                tfa.save()
                return Response({'message': '2FA enabled successfully'})
            return Response({'error': 'Invalid code'},
                            status=status.HTTP_400_BAD_REQUEST)
        except TwoFactorAuth.DoesNotExist:
            return Response({'error': '2FA not set up'},
                            status=status.HTTP_404_NOT_FOUND)


# ============ Login Sessions ============

class LoginSessionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = LoginSessions.objects.all()
    serializer_class = LoginSessionSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return LoginSessions.objects.filter(
            user=self.request.user
        ).order_by('-session_id')

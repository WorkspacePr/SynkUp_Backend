from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework_simplejwt.tokens import RefreshToken
from django.contrib.auth import login, logout
from django.utils import timezone
from django.db.models import Q
from .models import *
from .serializers import *
from .permissions import IsOrganizationMember, HasRolePermission


# ============ Authentication Views ============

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
        import secrets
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
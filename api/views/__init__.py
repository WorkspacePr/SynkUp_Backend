# api/views/__init__.py
"""
This file makes 'views' a Python package and imports all views
so they can be accessed as: from api.views import register_user
"""

# Authentication views
from .auth_view import (
    register_user,
    login_user,
    verify_login_otp,
    resend_login_otp,
    tenant_login_user,
    verify_tenant_login_user_otp,
    resend_tenant_login_user_otp,
    request_tenant_password_reset_view,
    resend_tenant_password_reset_view,
    reset_tenant_password_view,
    logout_user,
    RememberMeTokenRefreshView,
    request_password_reset,
    reset_password,
    profile
)
from .member_auth_view import (
    MemberRegistrationView,
    MemberTokenRefreshView,
    member_login,
    member_logout,
    member_me,
    member_change_password,
    member_forgot_password,
    member_reset_password,
)

# User management views
from .user_view import (
    UserViewSet,
    UserProfileViewSet,
    UserAccountSetupView,
)

# Organization views
from .organization_view import (
    OrganizationViewSet,
)
from .organization_module_view import OrganizationModuleViewSet
from .unit_view import UnitViewSet
from .audience_view import AudienceViewSet

# Module views
from .module_view import ModuleViewSet

# Billing views
from .billing_view import BillingViewSet
from .organization_subscription_view import OrganizationSubscriptionViewSet
from .subscription_billing_view import (
    SubscriptionOverviewView, SubscriptionPlanCatalogView, SubscriptionPlanChangeView,
    SubscriptionBillingCycleView, PaymentMethodSetupView, PaymentMethodView,
    InvoiceListView, InvoiceDownloadView, BillingWebhookView,
)
from .utility_view import (
    OrganizationAccessView,
    CurrentOrganizationSubscriptionView,
)
from .onboarding_view import (
    OrganizationOnboardingAdminInviteDetailView,
    OrganizationOnboardingAdminInviteListCreateView,
    OrganizationOnboardingAdminInviteRoleListView,
    OrganizationOnboardingAdminInviteSkipView,
    OrganizationOnboardingAudienceDetailView,
    OrganizationOnboardingAudienceListCreateView,
    OrganizationOnboardingAudienceMembersImportView,
    OrganizationOnboardingAudienceMembersView,
    OrganizationOnboardingDetailView,
    OrganizationOnboardingLaunchChecklistView,
    OrganizationOnboardingProfileView,
    OrganizationOnboardingReviewView,
    OrganizationOnboardingUnitListCreateView,
    OrganizationOnboardingUnitDetailView,
    OrganizationOnboardingActivateStepView,
    OrganizationOnboardingCompleteStepView,
    OrganizationOnboardingSkipStepView,
    OrganizationOnboardingLaunchView,
)
from .onboarding_registration_view import (
    RegistrationSubdomainAvailabilityView,
    RegistrationVerificationSendView,
    RegistrationVerificationResendView,
    RegistrationVerificationCodeView,
    RegistrationCreateOrganizationView,
)
from .tenant_discovery_view import TenantDiscoveryView
from .member_discovery_view import MemberOrganizationDiscoveryView
from .reference_data_view import (
    ReferenceDataListView,
    ReferenceDataCategoryDetailView,
)
from .tenant_audit_view import TenantAuditLogListView
from .platform_audit_view import PlatformAuditLogListView

# Notification views
from .notification_view import NotificationViewSet

# Activity log views
from .activity_logs_view import ActivityLogViewSet

# Invitation views
from .invitation_view import InvitationViewSet

# Permission views
from .permission_view import (
    RoleViewSet,
    PermissionViewSet
)

# Report views
from .report_view import ReportViewSet
from .report_audience_view import ReportAudienceListView

# Support views
from .support_view import SupportTicketViewSet

# Settings views
from .settings_view import SettingsViewSet

# System views
from .system_view import (
    SystemHealthViewSet,
    SystemConfigurationViewSet
)

# Security views (2FA and Login Sessions)
from .security_view import (
    TwoFactorAuthViewSet,
    LoginSessionViewSet
)

# Plan views
from .plan_view import PlanViewSet

# System Admin - Module views
from .system_admin.module_views import SystemAdminModuleViewSet
# This makes all views available when someone does:
# from api.views import register_user, UserViewSet, etc.
__all__ = [
    # Auth
    'register_user',
    'login_user',
    'verify_login_otp',
    'resend_login_otp',
    'tenant_login_user',
    'verify_tenant_login_user_otp',
    'resend_tenant_login_user_otp',
    'request_tenant_password_reset_view',
    'resend_tenant_password_reset_view',
    'reset_tenant_password_view',
    'logout_user',
    'RememberMeTokenRefreshView',
    'request_password_reset',
    'reset_password',
    'profile',
    'member_change_password',
    
    # Users
    'UserViewSet',
    'UserProfileViewSet',
    
    # Organizations
    'OrganizationViewSet',
    'OrganizationModuleViewSet',
    'UnitViewSet',
    
    # Modules
    'ModuleViewSet',
    
    # Billing
    'BillingViewSet',
    'OrganizationSubscriptionViewSet',
    'OrganizationAccessView',
    'CurrentOrganizationSubscriptionView',
    'OrganizationOnboardingDetailView',
    'OrganizationOnboardingAdminInviteListCreateView',
    'OrganizationOnboardingAdminInviteDetailView',
    'OrganizationOnboardingAdminInviteRoleListView',
    'OrganizationOnboardingAdminInviteSkipView',
    'OrganizationOnboardingAudienceListCreateView',
    'OrganizationOnboardingAudienceDetailView',
    'OrganizationOnboardingAudienceMembersView',
    'OrganizationOnboardingAudienceMembersImportView',
    'OrganizationOnboardingProfileView',
    'OrganizationOnboardingLaunchChecklistView',
    'OrganizationOnboardingReviewView',
    'OrganizationOnboardingUnitListCreateView',
    'OrganizationOnboardingUnitDetailView',
    'OrganizationOnboardingActivateStepView',
    'OrganizationOnboardingCompleteStepView',
    'OrganizationOnboardingSkipStepView',
    'OrganizationOnboardingLaunchView',
    'RegistrationSubdomainAvailabilityView',
    'RegistrationVerificationSendView',
    'RegistrationVerificationResendView',
    'RegistrationVerificationCodeView',
    'RegistrationCreateOrganizationView',
    'TenantDiscoveryView',
    'ReferenceDataListView',
    'ReferenceDataCategoryDetailView',
    'TenantAuditLogListView',
    'PlatformAuditLogListView',
    
    # Notifications
    'NotificationViewSet',
    
    # Activity
    'ActivityLogViewSet',
    
    # Invitations
    'InvitationViewSet',
    
    # Permissions
    'RoleViewSet',
    'PermissionViewSet',
    
    # Reports
    'ReportViewSet',
    'ReportAudienceListView',
    
    # Support
    'SupportTicketViewSet',
    
    # Settings
    'SettingsViewSet',
    
    # System
    'SystemHealthViewSet',
    'SystemConfigurationViewSet',
    
    # Security
    'TwoFactorAuthViewSet',
    'LoginSessionViewSet',
    
    # Plans
    'PlanViewSet',

    # System Admin - Modules
    'SystemAdminModuleViewSet',
]

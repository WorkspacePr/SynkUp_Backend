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
    logout_user,
    RememberMeTokenRefreshView,
    request_password_reset,
    reset_password,
    profile
)

# User management views
from .user_view import (
    UserViewSet,
    UserProfileViewSet
)

# Organization views
from .organization_view import (
    OrganizationViewSet,
)

# Module views
from .module_view import ModuleViewSet

# Billing views
from .billing_view import BillingViewSet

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
    'logout_user',
    'RememberMeTokenRefreshView',
    'request_password_reset',
    'reset_password',
    'profile',
    
    # Users
    'UserViewSet',
    'UserProfileViewSet',
    
    # Organizations
    'OrganizationViewSet',
    
    # Modules
    'ModuleViewSet',
    
    # Billing
    'BillingViewSet',
    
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

"""
Models Package
Aggregates all models from separate files
"""

# Import order is important due to Foreign Key relationships
# Import base models first, then models that reference them

# 1. User models (core dependency for many other models)
from .user_models import (
    UserManager,
    Users,
    UserProfile,
    Settings
)

# 2. Permission models (Users references Roles)
from .permission_models import (
    Roles,
    Permissions,
    RolePermissions,
    PlatformRole,
    PlatformPermission,
    PlatformRolePermission,
    PlatformUserRole,
    OrganizationPermission,
)

# 3. Module models (standalone)
from .module_models import Modules

# 4. Organization models
from .organization_models import (
    Organizations,
    Unit,
    OrganizationUsers,
    OrganizationUserIdentifier,
    TenantUserImportBatch,
    OrganizationAudience,
    AudienceMember,
    OrganizationRole,
    OrganizationRolePermission,
    OrganizationUserRole,
    OrganizationSubscription,
    OrganizationModules,
    OrganizationConfigurations,
    OrganizationReports
)

# 5. Security models (reference Users)
from .security_models import (
    LoginSessions,
    TwoFactorAuth,
    EmailOTPCodes,
    RememberTokens,
    PasswordResetRequests,
    OrganizationRegistrationVerification,
    TenantLoginChallenge,
    PendingEmailChange,
)

# 6. System models (standalone)
from .system_models import (
    SystemHealth,
    SystemConfigurations
)

# 6b. Reference data models (platform-owned)
from .reference_models import (
    ReferenceCategory,
    ReferenceItem,
)

# 7. Billing models (reference Organizations) - UPDATED
from .billing_models import (
    Billing,
    OrganizationBillingStatistics,
    BillingHistory,
    OrganizationPaymentMethod,
    Invoice,
    BillingWebhookEvent,
    PaystackCheckout,
    PaymentMethodSetupAttempt,
)

# 8. Notification models (reference Users)
from .notification_models import Notifications

# 9. Activity models (reference Users)
from .activity_models import ActivityLogs

# 9b. Audit models
from .audit_models import TenantAuditLog, PlatformAuditLog

# 10. Invitation models (reference Organizations and Users)
from .invitation_models import Invitations

# 10b. Onboarding models
from .onboarding_models import (
    OrganizationOnboarding,
    OrganizationOnboardingStep,
    ONBOARDING_STEP_DEFINITIONS,
    ONBOARDING_STEP_KEYS,
)

# 11. Report models (reference Users)
from .report_models import Reports, ReportGenerationJob

# 12. Support models (reference Users)
from .support_models import SupportTickets

# 13. Plan models (reference Organizations)
from .plan_models import Plan, PlanModule

# Attendance models
from .session_models import (
    AttendanceSession, AttendanceRecord, AttendanceQRToken,
    AttendanceRejectionEvent, SessionRealtimeEvent,
)

# Export all models for easy importing
__all__ = [
    # User models
    'UserManager',
    'Users',
    'UserProfile',
    'Settings',

    # Permission models
    'Roles',
    'Permissions',
    'RolePermissions',
    'PlatformRole',
    'PlatformPermission',
    'PlatformRolePermission',
    'PlatformUserRole',
    'OrganizationPermission',

    # Module models
    'Modules',

    # Organization models
    'Organizations',
    'Unit',
    'OrganizationUsers',
    'OrganizationUserIdentifier',
    'OrganizationAudience',
    'AudienceMember',
    'OrganizationRole',
    'OrganizationRolePermission',
    'OrganizationUserRole',
    'OrganizationSubscription',
    'OrganizationModules',
    'OrganizationConfigurations',
    'OrganizationReports',

    # Attendance models
    'AttendanceSession',
    'AttendanceRecord',
    'AttendanceQRToken',
    'AttendanceRejectionEvent',
    'SessionRealtimeEvent',

    # Security models
    'LoginSessions',
    'TwoFactorAuth',
    'EmailOTPCodes',
    'RememberTokens',
    'PasswordResetRequests',
    'OrganizationRegistrationVerification',
    'TenantLoginChallenge',
    'PendingEmailChange',

    # System models
    'SystemHealth',
    'SystemConfigurations',
    'ReferenceCategory',
    'ReferenceItem',

    # Billing models - UPDATED
    'Billing',
    'OrganizationBillingStatistics',
    'BillingHistory',
    'OrganizationPaymentMethod',
    'Invoice',
    'BillingWebhookEvent',
    'PaystackCheckout',
    'PaymentMethodSetupAttempt',

    # Notification models
    'Notifications',

    # Activity models
    'ActivityLogs',
    'TenantAuditLog',
    'PlatformAuditLog',

    # Invitation models
    'Invitations',

    # Onboarding models
    'OrganizationOnboarding',
    'OrganizationOnboardingStep',
    'ONBOARDING_STEP_DEFINITIONS',
    'ONBOARDING_STEP_KEYS',

    # Report models
    'Reports',
    'ReportGenerationJob',

    # Support models
    'SupportTickets',

    # Plan models
    'Plan',
    'PlanModule',

]

from .member_models import MemberPreference, MemberScanRequest

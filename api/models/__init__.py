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
    RolePermissions
)

# 3. Module models (standalone)
from .module_models import Modules

# 4. Organization models
from .organization_models import (
    Organizations,
    Unit,
    OrganizationUsers,
    OrganizationAudience,
    AudienceMember,
    OrganizationRole,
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
    PasswordResetRequests
)

# 6. System models (standalone)
from .system_models import (
    SystemHealth,
    SystemConfigurations
)

# 7. Billing models (reference Organizations) - UPDATED
from .billing_models import (
    Billing,
    OrganizationBillingStatistics,
    BillingHistory
)

# 8. Notification models (reference Users)
from .notification_models import Notifications

# 9. Activity models (reference Users)
from .activity_models import ActivityLogs

# 10. Invitation models (reference Organizations and Users)
from .invitation_models import Invitations

# 11. Report models (reference Users)
from .report_models import Reports

# 12. Support models (reference Users)
from .support_models import SupportTickets

# 13. Plan models (reference Organizations)
from .plan_models import Plan, PlanModule

# Attendance models
from .attendance_models import (
    AttendanceSession,
    AttendanceRecord,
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

    # Module models
    'Modules',

    # Organization models
    'Organizations',
    'Unit',
    'OrganizationUsers',
    'OrganizationAudience',
    'AudienceMember',
    'OrganizationRole',
    'OrganizationUserRole',
    'OrganizationSubscription',
    'OrganizationModules',
    'OrganizationConfigurations',
    'OrganizationReports',

    # Attendance models
    'AttendanceSession',
    'AttendanceRecord',

    # Security models
    'LoginSessions',
    'TwoFactorAuth',
    'EmailOTPCodes',
    'RememberTokens',
    'PasswordResetRequests',

    # System models
    'SystemHealth',
    'SystemConfigurations',

    # Billing models - UPDATED
    'Billing',
    'OrganizationBillingStatistics',
    'BillingHistory',

    # Notification models
    'Notifications',

    # Activity models
    'ActivityLogs',

    # Invitation models
    'Invitations',

    # Report models
    'Reports',

    # Support models
    'SupportTickets',

    # Plan models
    'Plan',
    'PlanModule',

]

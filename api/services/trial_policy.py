"""Server-owned trial policy, independent of paid catalog preferences."""
from types import SimpleNamespace

TRIAL_DAYS = 14
TRIAL_USERS = 25
TRIAL_UNITS = 3
TRIAL_MODULES = frozenset({'Attendance', 'Reports', 'Notifications', 'User Management'})
TRIAL_ENTITLEMENTS = {
    'attendance': True, 'reports': True, 'notifications': True,
    'user_management': True, 'advanced_admin': False, 'priority_support': False,
}


def access_plan(subscription):
    # Expired trials retain their original limits and feature description.
    if subscription and subscription.status == 'trial':
        return SimpleNamespace(
            plan=getattr(subscription.plan, 'plan', 'free_trial'), feature_tier='trial',
            max_users_allowed=TRIAL_USERS, max_units_allowed=TRIAL_UNITS,
            entitlements=dict(TRIAL_ENTITLEMENTS),
        )
    return getattr(subscription, 'plan', None)

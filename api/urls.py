from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView
from . import views

from .views.organization_view import OrganizationViewSet
from .views.system_admin.organization_views import SystemAdminOrganizationViewSet

from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
)

# Create router
router = DefaultRouter()

# Register viewsets
router.register(r'users', views.UserViewSet, basename='user')
router.register(r'profiles', views.UserProfileViewSet, basename='profile')
router.register(r'organizations', views.OrganizationViewSet,
                basename='organization')
router.register(r'modules', views.ModuleViewSet, basename='module')
router.register(r'billing', views.BillingViewSet, basename='billing')
router.register(r'notifications', views.NotificationViewSet,
                basename='notification')
router.register(r'activity-logs', views.ActivityLogViewSet,
                basename='activity-log')
router.register(r'invitations', views.InvitationViewSet, basename='invitation')
router.register(r'roles', views.RoleViewSet, basename='role')
router.register(r'permissions', views.PermissionViewSet, basename='permission')
router.register(r'reports', views.ReportViewSet, basename='report')
router.register(r'support-tickets', views.SupportTicketViewSet,
                basename='support-ticket')
router.register(r'settings', views.SettingsViewSet, basename='setting')
router.register(r'system-health', views.SystemHealthViewSet,
                basename='system-health')
router.register(r'system-config',
                views.SystemConfigurationViewSet, basename='system-config')
router.register(r'two-factor-auth', views.TwoFactorAuthViewSet,
                basename='two-factor-auth')
router.register(r'login-sessions', views.LoginSessionViewSet,
                basename='login-session')

# Tenant-level routes
router.register(r'organizations', OrganizationViewSet,
                basename='organizations')

# System Admin routes
router.register(
    r'system-admin/organizations',
    SystemAdminOrganizationViewSet,
    basename='system-admin-organizations'
)

urlpatterns = [
    # Authentication endpoints
    path('auth/register/', views.register_user, name='register'),
    path('auth/login/', views.login_user, name='login'),
    path('auth/login/verify-otp/', views.verify_login_otp, name='verify_login_otp'),
    path('auth/resend-otp/', views.resend_login_otp, name='resend_otp'),
    path('auth/logout/', views.logout_user, name='logout'),
    path('auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('auth/password-reset/request/',
         views.request_password_reset, name='password-reset-request'),
    path('auth/password-reset/confirm/',
         views.reset_password, name='password-reset-confirm'),

    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema')),

    # Include router URLs
    path('', include(router.urls)),
]

from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

from .views.system_admin.organization_views import SystemAdminOrganizationViewSet
from .views.system_admin.module_views import SystemAdminModuleViewSet

from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
)

# Create router
router = DefaultRouter()
router.include_root_view = False

# System Admin routes
router.register(
    r'system-admin/organizations',
    SystemAdminOrganizationViewSet,
    basename='system-admin-organizations'
)
router.register(
    r'system-admin/plans',
    views.PlanViewSet,
    basename='system-admin-plans'
)
router.register(
    r'system-admin/modules',
    SystemAdminModuleViewSet,
    basename='system-admin-modules'
)
urlpatterns = [
    # Authentication endpoints
    path('auth/register/', views.register_user, name='register'),
    path('auth/login/', views.login_user, name='login'),
    path('auth/login/verify-otp/', views.verify_login_otp, name='verify_login_otp'),
    path('auth/resend-otp/', views.resend_login_otp, name='resend_otp'),
    path('auth/logout/', views.logout_user, name='logout'),
    path('auth/profile/', views.profile, name='profile'),
    path('auth/token/refresh/', views.RememberMeTokenRefreshView.as_view(), name='token_refresh'),
    path('auth/password-reset/request/',
         views.request_password_reset, name='password-reset-request'),
    path('auth/password-reset/confirm/',
         views.reset_password, name='password-reset-confirm'),

    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema')),

    # Include router URLs
    path('', include(router.urls)),
]

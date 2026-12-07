from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

from .views.system_admin.organization_views import SystemAdminOrganizationViewSet
from .views.system_admin.module_views import SystemAdminModuleViewSet
from .views.tenant_settings_view import TenantSettingsView, AccountProfileView, OrganizationSettingsView, EmailChangeView, EmailChangeConfirmView, PasswordChangeView, PasswordResetView
from .views.session_view import SessionViewSet
from .views.attendance_checkin_view import AttendanceCheckInView
from .views.member_view import (MemberScanView, MemberAttendanceView, MemberAttendanceDetailView,
    MemberSessionsView, MemberSessionDetailView, MemberDashboardView, MemberOrganisationView, MemberPreferencesView)
from .views.attendance_correction_view import AttendanceCorrectionView
from .views.super_admin_dashboard_view import SuperAdminDashboardView
from .views.unit_admin_dashboard_view import UnitAdminDashboardView
from .views.audience_admin_dashboard_view import AudienceAdminDashboardView
from .views.search_view import TenantSearchView
from .views.subscription_billing_view import PaystackCheckoutView, PaystackVerifyView, PaystackWebhookView
from .views.subscription_billing_view import PaymentMethodSetupStatusView
from .views.v1_audience_management_view import AudienceEligibleUsersView, V1AudienceViewSet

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

# Subscription / Billing routes
router.register(
    r'organizations',
    views.OrganizationViewSet,
    basename='organizations'
)
router.register(
    r'organization-subscriptions',
    views.OrganizationSubscriptionViewSet,
    basename='organization-subscriptions'
)
router.register(
    r'billing',
    views.BillingViewSet,
    basename='billing'
)
router.register(
    r'units',
    views.UnitViewSet,
    basename='units'
)
router.register(r'audiences', views.AudienceViewSet, basename='audiences')
router.register(
    r'users',
    views.UserViewSet,
    basename='users'
)
router.register(
    r'invitations',
    views.InvitationViewSet,
    basename='invitations'
)
router.register(r'reports', views.ReportViewSet, basename='reports')
router.register(r'v1/sessions', SessionViewSet, basename='v1-sessions')
router.register(r'v1/audiences', V1AudienceViewSet, basename='v1-audiences')

urlpatterns = [
    path('v1/search/', TenantSearchView.as_view(), name='v1-tenant-search'),
    path('member/attendance/scan/', MemberScanView.as_view(), name='member-scan'),
    path('member/attendance/', MemberAttendanceView.as_view(), name='member-attendance'),
    path('member/attendance/<uuid:pk>/', MemberAttendanceDetailView.as_view(), name='member-attendance-detail'),
    path('member/sessions/', MemberSessionsView.as_view(), name='member-sessions'),
    path('member/sessions/<uuid:pk>/', MemberSessionDetailView.as_view(), name='member-session-detail'),
    path('member/dashboard/', MemberDashboardView.as_view(), name='member-dashboard'),
    path('member/organisation/', MemberOrganisationView.as_view(), name='member-organisation'),
    path('member/preferences/', MemberPreferencesView.as_view(), name='member-preferences'),
    path('v1/dashboard/super-admin/', SuperAdminDashboardView.as_view(), name='v1-super-admin-dashboard'),
    path('v1/dashboard/unit-admin/', UnitAdminDashboardView.as_view(), name='v1-unit-admin-dashboard'),
    path('v1/dashboard/audience-admin/', AudienceAdminDashboardView.as_view(), name='v1-audience-admin-dashboard'),
    path('v1/units/<int:unit_id>/audience-eligible-users/', AudienceEligibleUsersView.as_view(), name='v1-audience-eligible-users'),
    path('v1/attendance/check-in/', AttendanceCheckInView.as_view(), name='v1-attendance-check-in'),
    path('v1/sessions/<uuid:session_id>/attendance/<uuid:record_id>/correct/', AttendanceCorrectionView.as_view(), name='v1-attendance-correct'),
    path('settings/', TenantSettingsView.as_view(), name='tenant-settings'),
    path('settings/account/profile/', AccountProfileView.as_view(), name='tenant-settings-account-profile'),
    path('settings/organization/', OrganizationSettingsView.as_view(), name='tenant-settings-organization'),
    path('settings/account/email-change/', EmailChangeView.as_view(), name='tenant-settings-email-change'),
    path('settings/account/email-change/confirm/', EmailChangeConfirmView.as_view(), name='tenant-settings-email-change-confirm'),
    path('settings/account/password-change/', PasswordChangeView.as_view(), name='tenant-settings-password-change'),
    path('settings/account/password-reset/', PasswordResetView.as_view(), name='tenant-settings-password-reset'),
    path('subscription/', views.SubscriptionOverviewView.as_view(), name='subscription-overview'),
    path('subscription/checkout/', PaystackCheckoutView.as_view(), name='subscription-checkout'),
    path('subscription/verify/', PaystackVerifyView.as_view(), name='subscription-verify'),
    path('subscription/webhooks/paystack/', PaystackWebhookView.as_view(), name='subscription-paystack-webhook'),
    path('subscription/plans/', views.SubscriptionPlanCatalogView.as_view(), name='subscription-plans'),
    path('subscription/plan-change/', views.SubscriptionPlanChangeView.as_view(), name='subscription-plan-change'),
    path('subscription/billing-cycle/', views.SubscriptionBillingCycleView.as_view(), name='subscription-billing-cycle'),
    path('subscription/payment-method/setup/', views.PaymentMethodSetupView.as_view(), name='subscription-payment-method-setup'),
    path('subscription/payment-method/setup/<uuid:setup_id>/', PaymentMethodSetupStatusView.as_view(), name='subscription-payment-method-setup-status'),
    path('subscription/payment-method/', views.PaymentMethodView.as_view(), name='subscription-payment-method'),
    path('subscription/invoices/', views.InvoiceListView.as_view(), name='subscription-invoices'),
    path('subscription/invoices/<uuid:invoice_id>/download/', views.InvoiceDownloadView.as_view(), name='subscription-invoice-download'),
    path('webhooks/billing-provider/', views.BillingWebhookView.as_view(), name='billing-provider-webhook'),
    path('reports/audiences/', views.ReportAudienceListView.as_view(), name='report-audiences'),
    # Member authentication is intentionally isolated from tenant-admin auth.
    path('member/auth/register/', views.MemberRegistrationView.as_view(), name='member-register'),
    path('member/auth/find-organization/', views.MemberOrganizationDiscoveryView.as_view(), name='member-find-organization'),
    path('member/auth/login/', views.member_login, name='member-login'),
    path('member/auth/logout/', views.member_logout, name='member-logout'),
    path('member/auth/me/', views.member_me, name='member-me'),
    path('member/profile/change-password/', views.member_change_password, name='member-change-password'),
    path('member/auth/forgot-password/', views.member_forgot_password, name='member-forgot-password'),
    path('member/auth/reset-password/', views.member_reset_password, name='member-reset-password'),
    path('member/auth/refresh/', views.MemberTokenRefreshView.as_view(), name='member-token-refresh'),

    # Authentication endpoints
    path('auth/register/', views.register_user, name='register'),
    path('auth/login/', views.login_user, name='login'),
    path('auth/login/verify-otp/', views.verify_login_otp, name='verify_login_otp'),
    path('auth/resend-otp/', views.resend_login_otp, name='resend_otp'),
    path('auth/tenant/login/', views.tenant_login_user, name='tenant_login'),
    path('auth/tenant/login/verify-otp/', views.verify_tenant_login_user_otp, name='tenant_verify_login_otp'),
    path('auth/tenant/login/resend-otp/', views.resend_tenant_login_user_otp, name='tenant_resend_otp'),
    path('auth/tenant/find-organization/', views.TenantDiscoveryView.as_view(), name='tenant-find-organization'),
    path('auth/tenant/password-reset/request/', views.request_tenant_password_reset_view, name='tenant-password-reset-request'),
    path('auth/tenant/password-reset/resend/', views.resend_tenant_password_reset_view, name='tenant-password-reset-resend'),
    path('auth/tenant/password-reset/confirm/', views.reset_tenant_password_view, name='tenant-password-reset-confirm'),
    path('auth/logout/', views.logout_user, name='logout'),
    path('auth/profile/', views.profile, name='profile'),
    path('auth/token/refresh/', views.RememberMeTokenRefreshView.as_view(), name='token_refresh'),
    path('auth/password-reset/request/',
         views.request_password_reset, name='password-reset-request'),
    path('auth/password-reset/confirm/',
         views.reset_password, name='password-reset-confirm'),

    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema')),
    path(
        'reference-data/',
        views.ReferenceDataListView.as_view(),
        name='reference-data-list'
    ),
    path(
        'reference-data/<str:category_code>/',
        views.ReferenceDataCategoryDetailView.as_view(),
        name='reference-data-category-detail'
    ),

    path(
        'subscriptions/access/<int:organization_id>/',
        views.OrganizationAccessView.as_view(),
        name='org-access'
    ),
    path(
        'subscriptions/current/<int:organization_id>/',
        views.CurrentOrganizationSubscriptionView.as_view(),
        name='current-subscription'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/',
        views.OrganizationOnboardingDetailView.as_view(),
        name='organization-onboarding'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/profile/',
        views.OrganizationOnboardingProfileView.as_view(),
        name='organization-onboarding-profile'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/review/',
        views.OrganizationOnboardingReviewView.as_view(),
        name='organization-onboarding-review'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/units/',
        views.OrganizationOnboardingUnitListCreateView.as_view(),
        name='organization-onboarding-units'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/units/<int:unit_id>/',
        views.OrganizationOnboardingUnitDetailView.as_view(),
        name='organization-onboarding-unit-detail'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/admin-invites/',
        views.OrganizationOnboardingAdminInviteListCreateView.as_view(),
        name='organization-onboarding-admin-invites'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/admin-invite-roles/',
        views.OrganizationOnboardingAdminInviteRoleListView.as_view(),
        name='organization-onboarding-admin-invite-roles'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/admin-invites/<int:invite_id>/',
        views.OrganizationOnboardingAdminInviteDetailView.as_view(),
        name='organization-onboarding-admin-invite-detail'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/admin-invites/<int:invite_id>/resend/',
        views.OrganizationOnboardingAdminInviteDetailView.as_view(),
        name='organization-onboarding-admin-invite-resend'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/admin-invites/skip/',
        views.OrganizationOnboardingAdminInviteSkipView.as_view(),
        name='organization-onboarding-admin-invites-skip'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/audiences/',
        views.OrganizationOnboardingAudienceListCreateView.as_view(),
        name='organization-onboarding-audiences'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/audiences/<int:audience_id>/',
        views.OrganizationOnboardingAudienceDetailView.as_view(),
        name='organization-onboarding-audience-detail'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/audiences/<int:audience_id>/members/',
        views.OrganizationOnboardingAudienceMembersView.as_view(),
        name='organization-onboarding-audience-members'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/audiences/<int:audience_id>/members/import/',
        views.OrganizationOnboardingAudienceMembersImportView.as_view(),
        name='organization-onboarding-audience-members-import'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/steps/<str:step_key>/activate/',
        views.OrganizationOnboardingActivateStepView.as_view(),
        name='organization-onboarding-step-activate'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/steps/<str:step_key>/complete/',
        views.OrganizationOnboardingCompleteStepView.as_view(),
        name='organization-onboarding-step-complete'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/steps/<str:step_key>/skip/',
        views.OrganizationOnboardingSkipStepView.as_view(),
        name='organization-onboarding-step-skip'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/launch-checklist/',
        views.OrganizationOnboardingLaunchChecklistView.as_view(),
        name='organization-onboarding-launch-checklist'
    ),
    path(
        'organizations/<int:organization_id>/onboarding/launch/',
        views.OrganizationOnboardingLaunchView.as_view(),
        name='organization-onboarding-launch'
    ),
    path(
        'onboarding/registration/check-subdomain/',
        views.RegistrationSubdomainAvailabilityView.as_view(),
        name='registration-check-subdomain'
    ),
    # Backward-compatible alias used by the web client.
    path(
        'subdomain-availability/',
        views.RegistrationSubdomainAvailabilityView.as_view(),
        name='subdomain-availability'
    ),
    path(
        'onboarding/registration/send-verification/',
        views.RegistrationVerificationSendView.as_view(),
        name='registration-send-verification'
    ),
    path(
        'onboarding/registration/resend-verification/',
        views.RegistrationVerificationResendView.as_view(),
        name='registration-resend-verification'
    ),
    path(
        'onboarding/registration/verify-code/',
        views.RegistrationVerificationCodeView.as_view(),
        name='registration-verify-code'
    ),
    path(
        'onboarding/registration/create-organization/',
        views.RegistrationCreateOrganizationView.as_view(),
        name='registration-create-organization'
    ),
    path(
        'organizations/<int:organization_id>/audit-logs/',
        views.TenantAuditLogListView.as_view(),
        name='tenant-audit-logs'
    ),
    path(
        'system-admin/audit-logs/',
        views.PlatformAuditLogListView.as_view(),
        name='platform-audit-logs'
    ),
    path(
        'users/account-setup/<str:token>/',
        views.UserAccountSetupView.as_view(),
        name='user-account-setup',
    ),

    # Include router URLs
    path('', include(router.urls)),
]

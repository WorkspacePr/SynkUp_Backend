from django.http import JsonResponse
from django.db import transaction

from api.services.tenant_context_service import attach_tenant_context
from api.services.plan_enforcement_service import check_subscription_can_write, get_usage_counts, get_plan_limits


class TenantContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in {'GET', 'HEAD', 'OPTIONS'}:
            return self.get_response(request)
        # Tenant quota checks and mutations share a transaction and an org row
        # lock. This also covers reactivation, imports and bulk/alternate APIs.
        with transaction.atomic():
            response = self.get_response(request)
            before = getattr(request, '_subscription_usage_before', None)
            organization = getattr(request, 'organization', None)
            if before is not None and organization and response.status_code < 400:
                after = get_usage_counts(organization)
                limits = get_plan_limits(organization)
                for key, limit_key in [('active_users', 'max_users_allowed'), ('active_units', 'max_units_allowed')]:
                    limit = limits[limit_key]
                    if limit and after[key] > limit and after[key] > before[key]:
                        transaction.set_rollback(True)
                        return JsonResponse({
                            'code': 'plan_limit_reached', 'message': f'The plan limit of {limit} for {key} would be exceeded.',
                            'subscription_url': '/dashboard/subscription',
                            'current_usage': before[key], 'limit': limit,
                        }, status=403)
            return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        # Mobile views resolve organisation authority exclusively from the JWT.
        # Authentication/account recovery must not be blocked before DRF auth;
        # attendance writes apply the shared subscription policy in check_in.
        if request.path.startswith('/api/member/'):
            return None
        attach_tenant_context(request)
        organization = getattr(request, 'organization', None)
        if organization and request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            from api.models import Organizations
            Organizations.objects.select_for_update().get(pk=organization.pk)
            request._subscription_usage_before = get_usage_counts(organization)
        billing_recovery_path = request.path.startswith((
            '/api/subscription/', '/api/billing/', '/api/organization-subscriptions/',
        ))
        account_recovery_path = request.path.startswith((
            '/api/settings/account/', '/api/auth/', '/api/member/auth/',
        ))
        if organization and request.method not in {'GET', 'HEAD', 'OPTIONS'} and not billing_recovery_path and not account_recovery_path:
            allowed, error = check_subscription_can_write(organization, action=f'{request.method} {request.path}')
            if not allowed:
                return JsonResponse(error, status=403)
            # Feature restrictions apply to mutations as well as create actions.
            from api.services.trial_policy import access_plan
            from api.services.plan_enforcement_service import get_active_subscription
            plan = access_plan(get_active_subscription(organization))
            feature = ('reports' if request.path.startswith('/api/reports/') else
                       'attendance' if request.path.startswith(('/api/attendance', '/api/v1/attendance/', '/api/v1/sessions/')) else None)
            if feature and plan and plan.entitlements.get(feature) is False:
                return JsonResponse({'code': 'feature_not_in_plan',
                    'message': f'{feature.title()} is not included in your plan.',
                    'subscription_url': '/dashboard/subscription'}, status=403)
        return None

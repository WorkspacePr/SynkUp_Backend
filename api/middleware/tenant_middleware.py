from django.http import JsonResponse

from api.services.tenant_context_service import attach_tenant_context
from api.services.plan_enforcement_service import check_subscription_can_write


class TenantContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        # Mobile views resolve organisation authority exclusively from the JWT.
        # Authentication/account recovery must not be blocked before DRF auth;
        # attendance writes apply the shared subscription policy in check_in.
        if request.path.startswith('/api/member/'):
            return None
        attach_tenant_context(request)
        organization = getattr(request, 'organization', None)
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
        return None

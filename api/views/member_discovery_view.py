"""Member-mobile organization discovery reusing the tenant discovery flow."""

from api.docs.auth_docs import member_discovery_docs
from api.views.tenant_discovery_view import TenantDiscoveryView


class MemberOrganizationDiscoveryView(TenantDiscoveryView):
    @member_discovery_docs
    def post(self, request):
        return super().post(request)

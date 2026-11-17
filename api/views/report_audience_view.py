"""Read-only, role-scoped audience selector for the Reports workspace."""
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated

from api.models import OrganizationAudience
from api.pagination import StandardResultsSetPagination
from api.permissions import (
    CanAccessReport,
    TENANT_AUDIENCE_ADMIN, TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN,
    get_user_organization_role_assignments, user_has_organization_role,
)
from api.serializers import ReportAudienceListSerializer
from api.services.tenant_context_service import require_tenant_context


class ReportAudienceListView(ListAPIView):
    """Only returns audiences on which the caller may request a report."""
    permission_classes = [IsAuthenticated, CanAccessReport]
    serializer_class = ReportAudienceListSerializer
    pagination_class = StandardResultsSetPagination

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def get_queryset(self):
        organization = self.request.organization
        qs = OrganizationAudience.objects.filter(
            organization=organization, is_active=True, is_archived=False
        ).select_related('unit')
        if not user_has_organization_role(self.request.user, organization, {TENANT_SUPER_ADMIN}):
            assignments = get_user_organization_role_assignments(self.request.user, organization)
            unit_ids = assignments.filter(role__name=TENANT_UNIT_ADMIN, unit__isnull=False).values_list('unit_id', flat=True)
            audience_ids = assignments.filter(role__name=TENANT_AUDIENCE_ADMIN, audience__isnull=False).values_list('audience_id', flat=True)
            qs = qs.filter(unit_id__in=unit_ids) | qs.filter(audience_id__in=audience_ids)
        search = self.request.query_params.get('search', '').strip()
        if search:
            qs = qs.filter(name__icontains=search)
        return qs.order_by('unit__name', 'name').distinct()

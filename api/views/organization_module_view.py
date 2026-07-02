from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from ..models import OrganizationModules
from ..serializers import OrganizationModuleSerializer
from ..services.tenant_context_service import require_tenant_context


class OrganizationModuleViewSet(viewsets.ModelViewSet):

    serializer_class = OrganizationModuleSerializer
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def get_queryset(self):
        organization = getattr(self.request, "organization", None)
        if organization is None:
            return OrganizationModules.objects.none()

        return OrganizationModules.objects.filter(
            organization=organization
        ).select_related('organization', 'module')

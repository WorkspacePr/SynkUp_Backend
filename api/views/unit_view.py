from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import Unit, OrganizationUsers
from ..serializers import UnitSerializer


class UnitViewSet(viewsets.ModelViewSet):
    serializer_class = UnitSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        """
        Only return units belonging to organizations the user belongs to
        """
        return Unit.objects.filter(
            organization__organizationusers__user=self.request.user,
            status='active'
        ).distinct()

    def perform_create(self, serializer):
        """
        Automatically assign organization from user context
        """
        org_user = OrganizationUsers.objects.filter(
            user=self.request.user,
            is_active=True
        ).first()

        if not org_user:
            raise PermissionError("User does not belong to any organization")

        serializer.save(organization=org_user.organization)

    # --------------------------
    # ARCHIVE (SOFT DELETE)
    # --------------------------

    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        unit = self.get_object()

        unit.status = 'archived'
        unit.save()

        return Response({'message': 'Unit archived successfully'})

    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        unit = self.get_object()

        unit.status = 'active'
        unit.save()

        return Response({'message': 'Unit restored successfully'})

from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import Unit, OrganizationUsers
from ..serializers import UnitSerializer


# ============================================================
# UNIT VIEWSET
# ============================================================

class UnitViewSet(viewsets.ModelViewSet):
    """
    Manages organizational units (e.g., Departments, Branches).

    Responsibilities:
    - List active units user has access to
    - Create units within user's organization
    - Archive (soft delete) units
    - Restore archived units
    """

    serializer_class = UnitSerializer
    permission_classes = [IsAuthenticated]

    # --------------------------------------------------------
    # QUERYSET FILTERING
    # --------------------------------------------------------

    def get_queryset(self):
        """
        Return only active units belonging to organizations
        where the authenticated user is a member.
        """

        return Unit.objects.filter(
            organization__organizationusers__user=self.request.user,
            status='active'
        ).distinct()

    # --------------------------------------------------------
    # CREATE UNIT
    # --------------------------------------------------------

    def perform_create(self, serializer):
        """
        Automatically assigns organization based on
        the authenticated user's organization context.
        """

        org_user = OrganizationUsers.objects.filter(
            user=self.request.user,
            is_active=True
        ).first()

        if not org_user:
            raise PermissionError(
                "User does not belong to any organization"
            )

        serializer.save(
            organization=org_user.organization
        )

    # ========================================================
    # UNIT STATUS MANAGEMENT (SOFT DELETE)
    # ========================================================

    # --------------------------------------------------------
    # ARCHIVE UNIT
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        """
        Archives a unit by setting status to 'archived'.
        """

        unit = self.get_object()

        unit.status = 'archived'
        unit.save()

        return Response({'message': 'Unit archived successfully'})

    # --------------------------------------------------------
    # RESTORE UNIT
    # --------------------------------------------------------

    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        """
        Restores an archived unit by setting status to 'active'.
        """

        unit = self.get_object()

        unit.status = 'active'
        unit.save()

        return Response({'message': 'Unit restored successfully'})

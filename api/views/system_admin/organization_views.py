from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from ...models import Organizations
from ...serializers import (
    OrganizationSerializer,
    SystemAdminOrganizationUpsertSerializer,
)
from ...permissions import IsSystemAdmin
from ...services.organization_service import (
    list_organizations,
    retrieve_organization,
    create_organization,
    update_organization,
    change_organization_status,
    delete_organization,
    get_filtered_organizations,
)

from api.pagination import StandardResultsSetPagination

from api.docs.organisation_docs import (
    list_org,
    create_org,
    update_org,
    retrieve_org,
    suspend_org,
    reactivate_org,
    delete_org
)


# ============================================================
# SYSTEM ADMIN ORGANIZATION VIEWSET
# ============================================================

class SystemAdminOrganizationViewSet(viewsets.ModelViewSet):
    """
    System Admin Tenant Management

    Responsibilities:
    - List all organizations
    - Retrieve organization details
    - Create new organizations
    - Update organizations
    - Suspend / Reactivate organizations
    - Soft delete organizations
    """

    # Exclude soft-deleted organizations
    queryset = Organizations.objects.exclude(status='deleted')

    serializer_class = OrganizationSerializer
    permission_classes = [IsSystemAdmin]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self):
        if self.action in ["create", "update", "partial_update"]:
            return SystemAdminOrganizationUpsertSerializer
        return OrganizationSerializer

    def get_queryset(self):
        return get_filtered_organizations(self.request.query_params)

    # --------------------------------------------------------
    # LIST ORGANIZATIONS
    # --------------------------------------------------------

    @list_org
    def list(self, request):
        queryset = self.get_queryset()

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    # --------------------------------------------------------
    # RETRIEVE ORGANIZATION
    # --------------------------------------------------------

    @retrieve_org
    def retrieve(self, request, pk=None):
        """
        Returns full organization details including:
        - Billing
        - Admin users
        - Enabled modules
        """
        org = self.get_object()
        data = retrieve_organization(org)

        return Response(data)

    # --------------------------------------------------------
    # CREATE ORGANIZATION
    # --------------------------------------------------------

    @create_org
    def create(self, request):
        """
        Creates a new organization with:
        - Active status
        - Default free plan
        - Trial period
        """
        serializer = self.get_serializer(
            data=request.data,
            context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        create_organization(serializer, request.user)

        return Response(
            {"message": "Organization created successfully"},
            status=status.HTTP_201_CREATED
        )

    # --------------------------------------------------------
    # UPDATE ORGANIZATION
    # --------------------------------------------------------

    @update_org
    def update(self, request, pk=None, *args, **kwargs):
        """
        Updates organization details.
        Supports both full and partial updates.
        """
        partial = kwargs.pop("partial", False)
        org = self.get_object()

        serializer = self.get_serializer(
            org,
            data=request.data,
            partial=partial,
            context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        update_organization(serializer, org, request.user)

        return Response({"message": "Organization updated"})

    # --------------------------------------------------------
    # SUSPEND ORGANIZATION
    # --------------------------------------------------------

    @suspend_org
    @action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        """
        Suspends an active organization.
        """
        org = self.get_object()

        result, status_code = change_organization_status(
            org,
            "suspended",
            request.user
        )

        return Response(result, status=status_code)

    # --------------------------------------------------------
    # REACTIVATE ORGANIZATION
    # --------------------------------------------------------

    @reactivate_org
    @action(detail=True, methods=["post"])
    def reactivate(self, request, pk=None):
        """
        Reactivates a suspended or expired organization.
        """
        org = self.get_object()

        result, status_code = change_organization_status(
            org,
            "active",
            request.user
        )

        return Response(result, status=status_code)

    # --------------------------------------------------------
    # SOFT DELETE ORGANIZATION
    # --------------------------------------------------------

    @delete_org
    def destroy(self, request, *args, **kwargs):
        """
        Soft deletes organization (status → deleted).
        """
        org = self.get_object()

        result, status_code = delete_organization(
            org,
            request.user
        )

        return Response(result, status=status_code)

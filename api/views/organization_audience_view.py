from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied

from ..models import (
    OrganizationAudience,
    AudienceMember,
    Users
)

from ..serializers import (
    OrganizationAudienceSerializer,
    AudienceMemberSerializer
)
from ..permissions import (
    ensure_active_membership,
    user_can_manage_audience,
)
from ..services.audit_service import log_tenant_action
from ..services.plan_enforcement_service import enforce_plan_limit_or_raise
from ..services.tenant_context_service import (
    get_request_membership,
    require_tenant_context,
    validate_tenant_payload_scope,
    validate_unit_in_request,
)


# ============================================================
# ORGANIZATION AUDIENCE VIEWSET
# ============================================================

class OrganizationAudienceViewSet(viewsets.ModelViewSet):
    """
    Manages organization audiences (e.g., Class, Department, Team).

    Responsibilities:
    - List audiences user has access to
    - Create audiences within user's organization
    - Manage audience members
    """

    serializer_class = OrganizationAudienceSerializer
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)


    # --------------------------------------------------------
    # QUERYSET FILTERING
    # --------------------------------------------------------
    def get_queryset(self):
        """
        Return only active audiences belonging to
        organizations the user is a member of.
        """

        organization = getattr(self.request, "organization", None)
        if organization is None:
            return OrganizationAudience.objects.none()
        return OrganizationAudience.objects.filter(
            organization=organization,
            is_active=True
        ).distinct()


    # --------------------------------------------------------
    # CREATE AUDIENCE
    # --------------------------------------------------------
    def perform_create(self, serializer):
        """
        Automatically assign organization based on
        the authenticated user's organization.
        """

        org_membership = get_request_membership(self.request)

        if not org_membership:
            raise PermissionDenied("Active organization membership is required.")

        validate_tenant_payload_scope(self.request)

        unit = validate_unit_in_request(self.request) or serializer.validated_data['unit']
        if unit.organization_id != org_membership.organization_id:
            log_tenant_action(
                organization=org_membership.organization,
                actor_user=self.request.user,
                action="Denied audience creation",
                action_category="audience",
                target_entity_type="organization_audience",
                result="denied",
                reason="Selected unit does not belong to actor organization",
                request=self.request,
            )
            raise PermissionDenied("Selected unit does not belong to your organization.")

        if not user_can_manage_audience(
            self.request.user,
            org_membership.organization,
            unit=unit
        ):
            log_tenant_action(
                organization=org_membership.organization,
                actor_user=self.request.user,
                action="Denied audience creation",
                action_category="audience",
                target_entity_type="organization_audience",
                unit=unit,
                result="denied",
                reason="Insufficient audience management permission",
                request=self.request,
            )
            raise PermissionDenied("You do not have permission to create audiences for this unit.")

        enforce_plan_limit_or_raise(
            org_membership.organization,
            "create_audience",
            user=self.request.user,
            request=self.request,
            metadata={"unit_id": unit.unit_id},
        )

        audience = serializer.save(organization=self.request.organization)
        log_tenant_action(
            organization=org_membership.organization,
            actor_user=self.request.user,
            action=f"Created audience '{audience.name}'",
            action_category="audience",
            target_entity_type="organization_audience",
            target_entity_id=audience.audience_id,
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
            result="success",
            request=self.request,
            after_data={"name": audience.name, "audience_type": audience.audience_type},
        )

    def perform_update(self, serializer):
        audience = self.get_object()
        validate_tenant_payload_scope(self.request)
        unit = validate_unit_in_request(self.request, field_names=("unit", "unit_id")) or serializer.validated_data.get('unit', audience.unit)
        before_data = {"name": audience.name, "audience_type": audience.audience_type, "unit_id": audience.unit_id}
        if unit.organization_id != audience.organization_id:
            raise PermissionDenied("Selected unit must belong to the same organization.")
        if not user_can_manage_audience(
            self.request.user,
            audience.organization,
            unit=unit,
            audience=audience
        ):
            log_tenant_action(
                organization=audience.organization,
                actor_user=self.request.user,
                action=f"Denied audience update for '{audience.name}'",
                action_category="audience",
                target_entity_type="organization_audience",
                target_entity_id=audience.audience_id,
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient audience management permission",
                request=self.request,
            )
            raise PermissionDenied("You do not have permission to update this audience.")
        updated_audience = serializer.save()
        log_tenant_action(
            organization=updated_audience.organization,
            actor_user=self.request.user,
            action=f"Updated audience '{updated_audience.name}'",
            action_category="audience",
            target_entity_type="organization_audience",
            target_entity_id=updated_audience.audience_id,
            target_display=updated_audience.name,
            unit=updated_audience.unit,
            audience=updated_audience,
            result="success",
            request=self.request,
            before_data=before_data,
            after_data={"name": updated_audience.name, "audience_type": updated_audience.audience_type, "unit_id": updated_audience.unit_id},
        )

    def destroy(self, request, *args, **kwargs):
        audience = self.get_object()
        if not user_can_manage_audience(
            request.user,
            audience.organization,
            unit=audience.unit,
            audience=audience
        ):
            log_tenant_action(
                organization=audience.organization,
                actor_user=request.user,
                action=f"Denied audience deletion for '{audience.name}'",
                action_category="audience",
                target_entity_type="organization_audience",
                target_entity_id=audience.audience_id,
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient audience management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to delete this audience.")
        log_tenant_action(
            organization=audience.organization,
            actor_user=request.user,
            action=f"Deleted audience '{audience.name}'",
            action_category="audience",
            target_entity_type="organization_audience",
            target_entity_id=audience.audience_id,
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
            result="success",
            request=request,
            before_data={"name": audience.name, "audience_type": audience.audience_type, "unit_id": audience.unit_id},
        )
        return super().destroy(request, *args, **kwargs)


    # ========================================================
    # AUDIENCE MEMBERS MANAGEMENT
    # ========================================================

    # --------------------------------------------------------
    # LIST MEMBERS
    # --------------------------------------------------------
    @action(detail=True, methods=['get'])
    def members(self, request, pk=None):
        """
        Returns active members of an audience.
        """

        audience = self.get_object()
        if not user_can_manage_audience(
            request.user,
            audience.organization,
            unit=audience.unit,
            audience=audience
        ):
            raise PermissionDenied("You do not have permission to view audience members.")

        members = AudienceMember.objects.filter(
            audience=audience,
            is_active=True
        )

        serializer = AudienceMemberSerializer(members, many=True)

        return Response(serializer.data)


    # --------------------------------------------------------
    # ADD MEMBER
    # --------------------------------------------------------
    @action(detail=True, methods=['post'])
    def add_member(self, request, pk=None):
        """
        Adds a user to an audience.
        """

        audience = self.get_object()
        if not user_can_manage_audience(
            request.user,
            audience.organization,
            unit=audience.unit,
            audience=audience
        ):
            log_tenant_action(
                organization=audience.organization,
                actor_user=request.user,
                action=f"Denied audience member add for '{audience.name}'",
                action_category="audience_member",
                target_entity_type="audience_member",
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient audience management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to add audience members.")
        user_id = request.data.get('user_id')

        try:
            user = Users.objects.get(user_id=user_id)
        except Users.DoesNotExist:
            return Response(
                {'error': 'User not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        member, created = AudienceMember.objects.get_or_create(
            audience=audience,
            user=user,
            defaults={'is_active': True}
        )

        if not created:
            return Response(
                {'error': 'User already in audience'},
                status=status.HTTP_400_BAD_REQUEST
            )

        log_tenant_action(
            organization=audience.organization,
            actor_user=request.user,
            action=f"Added audience member '{user.email}'",
            action_category="audience_member",
            target_entity_type="audience_member",
            target_entity_id=member.pk,
            target_display=user.email,
            unit=audience.unit,
            audience=audience,
            result="success",
            request=request,
            after_data={"user_id": user.user_id, "is_active": member.is_active},
        )

        return Response({'message': 'User added to audience'})


    # --------------------------------------------------------
    # REMOVE MEMBER (SOFT REMOVE)
    # --------------------------------------------------------
    @action(detail=True, methods=['post'])
    def remove_member(self, request, pk=None):
        """
        Soft removes a member from audience
        by setting is_active = False.
        """

        audience = self.get_object()
        if not user_can_manage_audience(
            request.user,
            audience.organization,
            unit=audience.unit,
            audience=audience
        ):
            log_tenant_action(
                organization=audience.organization,
                actor_user=request.user,
                action=f"Denied audience member removal for '{audience.name}'",
                action_category="audience_member",
                target_entity_type="audience_member",
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient audience management permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to remove audience members.")
        user_id = request.data.get('user_id')

        updated = AudienceMember.objects.filter(
            audience=audience,
            user_id=user_id
        ).update(is_active=False)

        if updated == 0:
            return Response(
                {'error': 'Member not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        log_tenant_action(
            organization=audience.organization,
            actor_user=request.user,
            action=f"Removed audience member user_id={user_id}",
            action_category="audience_member",
            target_entity_type="audience_member",
            target_display=str(user_id),
            unit=audience.unit,
            audience=audience,
            result="success",
            request=request,
            after_data={"user_id": user_id, "is_active": False},
        )

        return Response({'message': 'Member removed'})

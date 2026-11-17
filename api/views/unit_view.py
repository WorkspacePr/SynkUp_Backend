from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.models import (
    AudienceMember,
    OrganizationAudience,
    OrganizationReports,
    OrganizationRole,
    OrganizationUserRole,
    OrganizationUsers,
    Reports,
    TenantAuditLog,
    Unit,
)
from api.permissions import (
    IsTenantSuperAdmin,
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    user_has_organization_role,
)
from api.serializers import (
    TenantAuditLogSerializer,
    UnitAdminAssignmentSerializer,
    UnitAdminBulkSerializer,
    UnitAdminCandidateSerializer,
    UnitArchiveSerializer,
    UnitAudienceListItemSerializer,
    UnitBulkUserAssignSerializer,
    UnitBulkUserMoveSerializer,
    UnitCreateUpdateSerializer,
    UnitDeleteSerializer,
    UnitDetailSerializer,
    UnitRestoreSerializer,
    UnitListItemSerializer,
    UnitUserListItemSerializer,
)
from api.services.audit_service import log_tenant_action
from api.services.organization_service import get_or_create_org_role
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise
from api.services.tenant_context_service import require_tenant_context
from api.services.unit_management_service import (
    AUDIENCE_SORT_FIELDS,
    AUDIT_SORT_FIELDS,
    UNIT_SORT_FIELDS,
    USER_SORT_FIELDS,
    annotate_unit_queryset,
    apply_sorting,
    build_health_state,
    build_plan_usage,
    build_unit_warnings,
    enrich_units,
    get_allowed_actions,
    get_archive_blockers,
    get_unit_admins,
    get_unit_audit_queryset,
    get_unit_audience_preview,
    get_visible_units,
    paginate_queryset,
)
from api.utils.api_errors import error_response
from api.docs.unit_docs import (
    archive_unit_docs,
    assign_unit_admin_docs,
    bulk_assign_unit_admins_docs,
    bulk_assign_unit_users_docs,
    bulk_move_unit_users_docs,
    bulk_remove_unit_admins_docs,
    create_unit_docs,
    delete_unit_docs,
    export_unit_report_docs,
    list_unit_admins_docs,
    list_unit_admin_candidates_docs,
    list_unit_audit_logs_docs,
    list_unit_audiences_docs,
    list_unit_users_docs,
    list_units_docs,
    overview_units_docs,
    reassign_unit_admin_docs,
    remove_unit_admin_docs,
    retrieve_unit_docs,
    restore_unit_docs,
    update_unit_docs,
)


def _empty_state(code, title, message):
    return {
        "code": code,
        "title": title,
        "message": message,
    }


@extend_schema_view(
    list=list_units_docs,
    retrieve=retrieve_unit_docs,
    create=create_unit_docs,
    partial_update=update_unit_docs,
    update=update_unit_docs,
    destroy=delete_unit_docs,
)
class UnitViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]
    serializer_class = UnitCreateUpdateSerializer

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def get_queryset(self):
        organization = getattr(self.request, "organization", None)
        if organization is None:
            return Unit.objects.none()
        queryset = get_visible_units(self.request.user, organization).select_related(
            "organization",
            "created_by",
            "updated_by",
            "archived_by",
        )
        return annotate_unit_queryset(queryset)

    def get_serializer_class(self):
        if self.action == "retrieve":
            return UnitDetailSerializer
        if self.action in {"list", "overview"}:
            return UnitListItemSerializer
        return UnitCreateUpdateSerializer

    def _organization(self):
        organization = getattr(self.request, "organization", None)
        if organization is None:
            raise PermissionDenied("Organization context is required.")
        return organization

    def _ensure_super_admin(self, unit=None, action_label="manage this unit"):
        organization = self._organization()
        if user_has_organization_role(self.request.user, organization, {TENANT_SUPER_ADMIN}):
            return organization
        if unit is not None:
            log_tenant_action(
                organization=organization,
                actor_user=self.request.user,
                action=f"Denied {action_label} for '{unit.name}'",
                action_category="unit",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="denied",
                reason="Insufficient unit governance permission",
                request=self.request,
            )
        raise PermissionDenied("Only Super Admin can perform this unit governance action.")

    def _ensure_audit_viewer(self, unit):
        organization = self._organization()
        if user_has_organization_role(self.request.user, organization, {TENANT_SUPER_ADMIN}):
            return
        if user_has_organization_role(self.request.user, organization, {TENANT_UNIT_ADMIN}, unit=unit):
            return
        raise PermissionDenied("You do not have permission to view unit governance audit logs.")

    def _get_visible_unit(self):
        unit = self.get_object()
        if unit.organization_id != self._organization().organization_id:
            raise PermissionDenied("Requested unit is outside the resolved organization scope.")
        return unit

    def _build_unit_detail_payload(self, unit):
        assigned_admins = get_unit_admins(unit)
        warnings = build_unit_warnings(unit, assigned_admins)
        critical_alerts_count = sum(1 for warning in warnings if warning["severity"] == "critical")
        unit.critical_alerts_count = critical_alerts_count
        unit.health_state = build_health_state(unit, assigned_admins)
        unit.warnings = warnings
        unit.restrictions = get_archive_blockers(unit) if unit.status != "archived" else []
        unit.assigned_admins = assigned_admins
        unit.action_availability = get_allowed_actions(self.request.user, unit.organization, unit)
        unit.audience_preview = get_unit_audience_preview(unit)
        unit.links = {
            "users": f"/api/units/{unit.unit_id}/users/",
            "audiences": f"/api/units/{unit.unit_id}/audiences/",
            "auditLogs": f"/api/units/{unit.unit_id}/audit-logs/",
            "admins": f"/api/units/{unit.unit_id}/admins/",
        }
        unit.plan_usage = build_plan_usage(unit.organization)
        return unit

    def _sync_unit_admins(self, unit, user_ids, *, allow_empty=False, reason=None, move_memberships_to_unit=False):
        organization = unit.organization
        deduped_user_ids = list(dict.fromkeys(user_ids))
        memberships = list(
            OrganizationUsers.objects.filter(
                organization=organization,
                user_id__in=deduped_user_ids,
                membership_status="active",
                is_active=True,
            ).select_related("user", "unit")
        )
        if len(memberships) != len(deduped_user_ids):
            raise ValidationError({
                "assigned_admin_ids": ["Assigned admins must be active users in the same tenant."]
            })

        invalid_memberships = [membership for membership in memberships if membership.unit_id != unit.unit_id]
        if invalid_memberships:
            if move_memberships_to_unit:
                for membership in invalid_memberships:
                    membership.unit = unit
                    membership.save(update_fields=["unit"])
            else:
                raise ValidationError({
                    "assigned_admin_ids": [f"Assigned admins must belong to unit '{unit.name}'. Invalid users: {', '.join(membership.user.email for membership in invalid_memberships)}"]
                })

        current_assignments = {
            assignment.user_id: assignment
            for assignment in OrganizationUserRole.objects.filter(
                organization=organization,
                unit=unit,
                role__name=TENANT_UNIT_ADMIN,
            ).select_related("user", "role")
        }
        target_user_ids = set(deduped_user_ids)
        if unit.status == "active" and not allow_empty and not target_user_ids:
            raise ValidationError({
                "assigned_admin_ids": ["At least one unit admin is required for an active unit."]
            })

        unit_admin_role = get_or_create_org_role(organization, TENANT_UNIT_ADMIN)
        added = []
        removed = []

        for membership in memberships:
            if membership.user_id not in current_assignments:
                assignment = OrganizationUserRole.objects.create(
                    organization=organization,
                    user=membership.user,
                    role=unit_admin_role,
                    unit=unit,
                )
                added.append((membership, assignment))

        for user_id, assignment in current_assignments.items():
            if user_id not in target_user_ids:
                if unit.status == "active" and len(current_assignments) - len(removed) <= 1 and not target_user_ids:
                    raise ValidationError({
                        "assigned_admin_ids": ["Cannot remove the last unit admin from an active unit."]
                    })
                removed.append(assignment)

        for assignment in removed:
            assignment.delete()

        for membership, assignment in added:
            log_tenant_action(
                organization=organization,
                actor_user=self.request.user,
                action=f"Assigned unit admin '{membership.user.email}'",
                action_category="unit_admin_assignment",
                target_entity_type="organization_user_role",
                target_entity_id=assignment.id,
                target_display=membership.user.email,
                unit=unit,
                result="success",
                reason=reason,
                request=self.request,
                after_data={"user_id": membership.user_id, "unit_id": unit.unit_id, "role": TENANT_UNIT_ADMIN},
            )

        for assignment in removed:
            log_tenant_action(
                organization=organization,
                actor_user=self.request.user,
                action=f"Removed unit admin '{assignment.user.email}'",
                action_category="unit_admin_assignment",
                target_entity_type="organization_user_role",
                target_entity_id=assignment.id,
                target_display=assignment.user.email,
                unit=unit,
                result="success",
                reason=reason,
                request=self.request,
                before_data={"user_id": assignment.user_id, "unit_id": unit.unit_id, "role": TENANT_UNIT_ADMIN},
            )

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        q = (request.query_params.get("q") or "").strip()
        status_filter = request.query_params.get("status")
        unit_type = request.query_params.get("unitType") or request.query_params.get("type")
        admin_filter = request.query_params.get("admin")
        has_alerts = request.query_params.get("hasAlerts")
        health_state = request.query_params.get("healthState")

        if q:
            queryset = queryset.filter(
                Q(name__icontains=q) |
                Q(short_code__icontains=q) |
                Q(location__icontains=q) |
                Q(city__icontains=q) |
                Q(state_region__icontains=q) |
                Q(country__icontains=q) |
                Q(role_assignments__role__name=TENANT_UNIT_ADMIN, role_assignments__user__email__icontains=q) |
                Q(role_assignments__role__name=TENANT_UNIT_ADMIN, role_assignments__user__first_name__icontains=q) |
                Q(role_assignments__role__name=TENANT_UNIT_ADMIN, role_assignments__user__last_name__icontains=q)
            ).distinct()
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if unit_type:
            queryset = queryset.filter(type__iexact=unit_type)
        if admin_filter:
            queryset = queryset.filter(
                role_assignments__role__name=TENANT_UNIT_ADMIN,
                role_assignments__user_id=admin_filter,
            )

        queryset = apply_sorting(queryset, request, UNIT_SORT_FIELDS)
        page_slice, pagination = paginate_queryset(request, queryset)
        units = enrich_units(page_slice, request.user, self._organization())

        if has_alerts in {"true", "1"}:
            units = [unit for unit in units if unit.critical_alerts_count > 0 or unit.health_state != "healthy"]
        if health_state:
            units = [unit for unit in units if unit.health_state == health_state]

        serializer = UnitListItemSerializer(units, many=True)
        empty_state = None
        if pagination["total"] == 0:
            empty_state = _empty_state(
                "NO_UNITS_YET",
                "No units yet",
                "Create your first unit to begin assigning users and audiences.",
            ) if not q and not status_filter and not unit_type and not admin_filter else _empty_state(
                "NO_UNITS_MATCH",
                "No units match these filters",
                "Try clearing one or more search filters.",
            )

        base_queryset = self.get_queryset()
        filter_counts = {
            "all": base_queryset.count(),
            "draft": base_queryset.filter(status="draft").count(),
            "active": base_queryset.filter(status="active").count(),
            "archived": base_queryset.filter(status="archived").count(),
        }
        return Response({
            "data": serializer.data,
            "meta": {
                "pagination": pagination,
                "filters": filter_counts,
                "emptyState": empty_state,
                "query": {
                    "q": q,
                    "status": status_filter,
                    "unitType": unit_type,
                    "admin": admin_filter,
                    "healthState": health_state,
                },
            },
            "planUsage": build_plan_usage(self._organization()),
        })

    @overview_units_docs
    @action(detail=False, methods=["get"], url_path="overview")
    def overview(self, request):
        queryset = apply_sorting(self.get_queryset(), request, UNIT_SORT_FIELDS)
        units = enrich_units(list(queryset[:6]), request.user, self._organization())
        serializer = UnitListItemSerializer(units, many=True)
        return Response({
            "data": {
                "summaryCards": {
                    "totalUnits": queryset.count(),
                    "activeUnits": queryset.filter(status="active").count(),
                    "draftUnits": queryset.filter(status="draft").count(),
                    "archivedUnits": queryset.filter(status="archived").count(),
                },
                "featuredUnits": serializer.data,
            },
            "meta": {
                "emptyState": _empty_state(
                    "NO_UNITS_YET",
                    "No units yet",
                    "Create your first unit to begin assigning users and audiences.",
                ) if not queryset.exists() else None
            },
            "planUsage": build_plan_usage(self._organization()),
        })

    def retrieve(self, request, *args, **kwargs):
        unit = self._get_visible_unit()
        unit = annotate_unit_queryset(Unit.objects.filter(pk=unit.pk).select_related("organization", "archived_by")).first()
        unit = self._build_unit_detail_payload(unit)
        serializer = UnitDetailSerializer(unit)
        return Response({"data": serializer.data})

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        organization = self._ensure_super_admin(action_label="unit creation")
        enforce_plan_limit_or_raise(
            organization,
            "create_unit",
            user=request.user,
            request=request,
        )
        serializer = UnitCreateUpdateSerializer(
            data=request.data,
            context={"organization": organization, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        assigned_admin_ids = serializer.validated_data.pop("assigned_admin_ids", [])
        unit = serializer.save(
            organization=organization,
            created_by=request.user,
            updated_by=request.user,
        )
        self._sync_unit_admins(
            unit,
            assigned_admin_ids,
            allow_empty=True,
            reason="Initial unit admin assignment during unit creation",
            move_memberships_to_unit=True,
        )
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Created unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            after_data=UnitCreateUpdateSerializer(unit).data,
        )
        unit = annotate_unit_queryset(Unit.objects.filter(pk=unit.pk)).first()
        unit = self._build_unit_detail_payload(unit)
        return Response({"data": UnitDetailSerializer(unit).data}, status=status.HTTP_201_CREATED)

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        unit = self._get_visible_unit()
        self._ensure_super_admin(unit=unit, action_label="unit update")
        if request.data.get("status") == "archived":
            return error_response(
                "UNIT_ARCHIVE_ENDPOINT_REQUIRED",
                "Use the archive endpoint for unit archival actions.",
                status_code=status.HTTP_409_CONFLICT,
                action_hint="Submit this request to POST /api/units/{unitId}/archive/ instead.",
            )
        before_data = UnitCreateUpdateSerializer(unit).data
        serializer = UnitCreateUpdateSerializer(
            unit,
            data=request.data,
            partial=True,
            context={"organization": unit.organization, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        assigned_admin_ids = serializer.validated_data.pop("assigned_admin_ids", None)
        updated_unit = serializer.save(updated_by=request.user)
        if assigned_admin_ids is not None:
            self._sync_unit_admins(
                updated_unit,
                assigned_admin_ids,
                allow_empty=updated_unit.status != "active",
                reason="Unit admin sync during unit update",
            )
        log_tenant_action(
            organization=updated_unit.organization,
            actor_user=request.user,
            action=f"Updated unit '{updated_unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=updated_unit.unit_id,
            target_display=updated_unit.name,
            unit=updated_unit,
            result="success",
            request=request,
            before_data=before_data,
            after_data=UnitCreateUpdateSerializer(updated_unit).data,
        )
        updated_unit = annotate_unit_queryset(Unit.objects.filter(pk=updated_unit.pk)).first()
        updated_unit = self._build_unit_detail_payload(updated_unit)
        return Response({"data": UnitDetailSerializer(updated_unit).data})

    update = partial_update

    def destroy(self, request, *args, **kwargs):
        unit = self._get_visible_unit()
        self._ensure_super_admin(unit=unit, action_label="unit deletion")
        if unit.status != "archived":
            return error_response(
                "UNIT_DELETE_REQUIRES_ARCHIVED_STATE",
                "Only archived units can be permanently deleted.",
                status_code=status.HTTP_409_CONFLICT,
                action_hint=f"Archive the unit first using POST /api/units/{unit.unit_id}/archive/.",
                request=request,
            )
        serializer = UnitDeleteSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("last_updated_at") and serializer.validated_data["last_updated_at"] != unit.updated_at:
            return error_response(
                "UNIT_CONFLICT",
                "This unit has changed since you last loaded it.",
                status_code=status.HTTP_409_CONFLICT,
                details={"currentUpdatedAt": unit.updated_at},
                action_hint="Refresh the unit detail page and confirm the latest state before deleting.",
                request=request,
            )
        unit_id = unit.unit_id
        unit_name = unit.name
        log_tenant_action(
            organization=unit.organization,
            actor_user=request.user,
            action=f"Deleted archived unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            reason=(serializer.validated_data.get("reason") or "").strip() or None,
            request=request,
            before_data=UnitCreateUpdateSerializer(unit).data,
        )
        unit.delete()
        return Response({
            "message": "Archived unit deleted successfully.",
            "unitId": unit_id,
            "unitName": unit_name,
        })

    @archive_unit_docs
    @action(detail=True, methods=["post"], url_path="archive")
    @transaction.atomic
    def archive(self, request, pk=None):
        unit = self._get_visible_unit()
        self._ensure_super_admin(unit=unit, action_label="unit archive")
        serializer = UnitArchiveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("last_updated_at") and serializer.validated_data["last_updated_at"] != unit.updated_at:
            return error_response(
                "UNIT_CONFLICT",
                "This unit has changed since you last loaded it.",
                status_code=status.HTTP_409_CONFLICT,
                details={"currentUpdatedAt": unit.updated_at},
                action_hint="Refresh the unit detail page and confirm the latest state before archiving.",
            )
        blockers = get_archive_blockers(unit)
        if blockers:
            return error_response(
                "UNIT_ARCHIVE_BLOCKED",
                "This unit cannot be archived until dependent records are resolved.",
                status_code=status.HTTP_409_CONFLICT,
                details={"blockers": blockers},
                action_hint="Move users, archive audiences, and close active sessions before retrying.",
            )

        before_data = UnitCreateUpdateSerializer(unit).data
        unit.status = "archived"
        unit.archive_reason = serializer.validated_data["reason"]
        unit.archived_at = timezone.now()
        unit.archived_by = request.user
        unit.updated_by = request.user
        unit.save()
        log_tenant_action(
            organization=unit.organization,
            actor_user=request.user,
            action=f"Archived unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            reason=serializer.validated_data["reason"],
            request=request,
            before_data=before_data,
            after_data=UnitCreateUpdateSerializer(unit).data,
        )
        unit = annotate_unit_queryset(Unit.objects.filter(pk=unit.pk)).first()
        unit = self._build_unit_detail_payload(unit)
        return Response({"data": UnitDetailSerializer(unit).data})

    @restore_unit_docs
    @action(detail=True, methods=["post"], url_path="restore")
    @transaction.atomic
    def restore(self, request, pk=None):
        unit = self._get_visible_unit()
        self._ensure_super_admin(unit=unit, action_label="unit restore")
        if unit.status != "archived":
            return error_response(
                "UNIT_RESTORE_REQUIRES_ARCHIVED_STATE",
                "Only archived units can be restored.",
                status_code=status.HTTP_409_CONFLICT,
                request=request,
            )
        serializer = UnitRestoreSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("last_updated_at") and serializer.validated_data["last_updated_at"] != unit.updated_at:
            return error_response(
                "UNIT_CONFLICT",
                "This unit has changed since you last loaded it.",
                status_code=status.HTTP_409_CONFLICT,
                details={"currentUpdatedAt": unit.updated_at},
                action_hint="Refresh the unit detail page and confirm the latest state before restoring.",
                request=request,
            )
        before_data = UnitCreateUpdateSerializer(unit).data
        unit.status = "active"
        unit.archive_reason = None
        unit.archived_at = None
        unit.archived_by = None
        unit.updated_by = request.user
        unit.save()
        log_tenant_action(
            organization=unit.organization,
            actor_user=request.user,
            action=f"Restored unit '{unit.name}'",
            action_category="unit",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            before_data=before_data,
            after_data=UnitCreateUpdateSerializer(unit).data,
        )
        unit = annotate_unit_queryset(Unit.objects.filter(pk=unit.pk)).first()
        unit = self._build_unit_detail_payload(unit)
        return Response({"data": UnitDetailSerializer(unit).data})

    @list_unit_admins_docs
    @action(detail=True, methods=["get"], url_path="admins")
    def admins(self, request, pk=None):
        unit = self._get_visible_unit()
        admins = get_unit_admins(unit)
        return Response({
            "data": admins,
            "meta": {
                "emptyState": _empty_state(
                    "NO_ASSIGNED_ADMINS",
                    "No assigned admins",
                    "Assign at least one unit admin before activating this unit.",
                ) if not admins else None
            },
        })

    @list_unit_admin_candidates_docs
    @action(detail=False, methods=["get"], url_path="admin-candidates")
    def admin_candidates(self, request):
        organization = self._ensure_super_admin(action_label="unit admin candidate listing")
        assignable_to = (request.query_params.get("assignable_to") or "unit").strip().lower()
        if assignable_to != "unit":
            return error_response(
                "UNSUPPORTED_ASSIGNABLE_TARGET",
                "Only assignable_to=unit is currently supported.",
                status_code=status.HTTP_400_BAD_REQUEST,
                request=request,
            )

        target_unit_id = request.query_params.get("unit_id")
        target_unit = None
        if target_unit_id:
            target_unit = Unit.objects.filter(
                organization=organization,
                unit_id=target_unit_id,
            ).first()
            if not target_unit:
                return error_response(
                    "UNIT_NOT_FOUND",
                    "Unit not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                    request=request,
                )

        q = (request.query_params.get("q") or "").strip()
        memberships = OrganizationUsers.objects.filter(
            organization=organization,
        ).select_related("user", "unit")

        if q:
            memberships = memberships.filter(
                Q(user__email__icontains=q) |
                Q(user__username__icontains=q) |
                Q(user__first_name__icontains=q) |
                Q(user__last_name__icontains=q)
            )

        memberships = memberships.order_by("user__first_name", "user__last_name", "user__email", "id")
        page_slice, pagination = paginate_queryset(request, memberships)
        page_memberships = list(page_slice)
        user_ids = [membership.user_id for membership in page_memberships]

        assignments_by_user = {}
        role_assignments = OrganizationUserRole.objects.filter(
            organization=organization,
            user_id__in=user_ids,
        ).select_related("role", "unit", "audience")
        for assignment in role_assignments:
            assignments_by_user.setdefault(assignment.user_id, []).append(assignment)

        results = []
        for membership in page_memberships:
            full_name = " ".join(filter(None, [membership.user.first_name, membership.user.last_name])).strip()
            user_assignments = assignments_by_user.get(membership.user_id, [])
            role_names = sorted({assignment.role.name for assignment in user_assignments})
            current_role = role_names[0] if role_names else None
            current_scope = {
                "assigned_unit_id": membership.unit_id,
                "assigned_unit_name": membership.unit.name if membership.unit else None,
                "role_assignments": [
                    {
                        "role": assignment.role.name,
                        "unit_id": assignment.unit_id,
                        "unit_name": assignment.unit.name if assignment.unit else None,
                        "audience_id": assignment.audience_id,
                        "audience_name": assignment.audience.name if assignment.audience else None,
                    }
                    for assignment in user_assignments
                ],
            }
            eligible_roles = ["Unit Admin"] if membership.membership_status == "active" and membership.is_active else []
            if target_unit is not None and membership.unit_id not in {None, target_unit.unit_id}:
                eligible_roles = []
            results.append({
                "user_id": membership.user_id,
                "name": full_name or membership.user.username or membership.user.email,
                "email": membership.user.email,
                "role": current_role,
                "eligible_roles": eligible_roles,
                "status": membership.membership_status,
                "assigned_unit_id": membership.unit_id,
                "current_scope": current_scope,
                "is_primary_admin": bool(membership.is_primary_admin),
            })

        serializer = UnitAdminCandidateSerializer(results, many=True)
        return Response({
            "data": serializer.data,
            "meta": {
                "pagination": pagination,
                "query": {
                    "assignable_to": assignable_to,
                    "unit_id": int(target_unit_id) if target_unit_id else None,
                    "q": q,
                },
                "emptyState": _empty_state(
                    "NO_ADMIN_CANDIDATES",
                    "No admin candidates found",
                    "Try clearing the search or review tenant membership and unit scope.",
                ) if pagination["total"] == 0 else None,
            },
        })

    @assign_unit_admin_docs
    @action(detail=True, methods=["post"], url_path="admins/assign")
    @transaction.atomic
    def assign_admin(self, request, pk=None):
        unit = self._get_visible_unit()
        self._ensure_super_admin(unit=unit, action_label="unit admin assignment")
        serializer = UnitAdminAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        current_user_ids = [admin["user_id"] for admin in get_unit_admins(unit)]
        target_user_ids = current_user_ids + [serializer.validated_data["user_id"]]
        self._sync_unit_admins(
            unit,
            target_user_ids,
            allow_empty=False,
            reason="Manual unit admin assignment",
            move_memberships_to_unit=True,
        )
        return Response({"data": get_unit_admins(unit)})

    @remove_unit_admin_docs
    @action(detail=True, methods=["post"], url_path="admins/remove")
    @transaction.atomic
    def remove_admin(self, request, pk=None):
        unit = self._get_visible_unit()
        self._ensure_super_admin(unit=unit, action_label="unit admin removal")
        serializer = UnitAdminAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_user_id = serializer.validated_data["user_id"]
        current_user_ids = [admin["user_id"] for admin in get_unit_admins(unit)]
        if target_user_id not in current_user_ids:
            return error_response(
                "UNIT_ADMIN_NOT_FOUND",
                "That user is not currently assigned as a unit admin.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        target_user_ids = [user_id for user_id in current_user_ids if user_id != target_user_id]
        self._sync_unit_admins(
            unit,
            target_user_ids,
            allow_empty=unit.status != "active",
            reason="Manual unit admin removal",
        )
        return Response({"data": get_unit_admins(unit)})

    @reassign_unit_admin_docs
    @action(detail=True, methods=["post"], url_path="admins/reassign")
    @transaction.atomic
    def reassign_admin(self, request, pk=None):
        unit = self._get_visible_unit()
        self._ensure_super_admin(unit=unit, action_label="unit admin reassignment")
        old_user_id = request.data.get("old_user_id")
        new_user_id = request.data.get("new_user_id")
        if not old_user_id or not new_user_id:
            raise ValidationError({"detail": ["Both old_user_id and new_user_id are required."]})
        current_user_ids = [admin["user_id"] for admin in get_unit_admins(unit) if admin["user_id"] != int(old_user_id)]
        current_user_ids.append(int(new_user_id))
        self._sync_unit_admins(
            unit,
            current_user_ids,
            allow_empty=False,
            reason="Manual unit admin reassignment",
            move_memberships_to_unit=True,
        )
        return Response({"data": get_unit_admins(unit)})

    @list_unit_audiences_docs
    @action(detail=True, methods=["get"], url_path="audiences")
    def audiences(self, request, pk=None):
        unit = self._get_visible_unit()
        queryset = OrganizationAudience.objects.filter(
            organization=unit.organization,
            unit=unit,
        ).annotate(
            total_members=Count("members", filter=Q(members__is_active=True), distinct=True)
        )
        q = (request.query_params.get("q") or "").strip()
        status_filter = request.query_params.get("status")
        admin_filter = request.query_params.get("admin")
        if q:
            queryset = queryset.filter(Q(name__icontains=q) | Q(description__icontains=q))
        if status_filter == "active":
            queryset = queryset.filter(is_archived=False, is_active=True)
        elif status_filter == "archived":
            queryset = queryset.filter(is_archived=True)
        if admin_filter:
            queryset = queryset.filter(
                role_assignments__role__name="Audience Admin",
                role_assignments__user_id=admin_filter,
            )
        queryset = apply_sorting(queryset, request, AUDIENCE_SORT_FIELDS, default="name")
        page_slice, pagination = paginate_queryset(request, queryset)
        serializer = UnitAudienceListItemSerializer(page_slice, many=True)
        return Response({
            "data": serializer.data,
            "meta": {
                "pagination": pagination,
                "filters": {
                    "all": OrganizationAudience.objects.filter(organization=unit.organization, unit=unit).count(),
                    "active": OrganizationAudience.objects.filter(organization=unit.organization, unit=unit, is_archived=False).count(),
                    "archived": OrganizationAudience.objects.filter(organization=unit.organization, unit=unit, is_archived=True).count(),
                },
                "emptyState": _empty_state(
                    "NO_UNIT_AUDIENCES",
                    "No audiences in this unit",
                    "Create or assign audiences within this unit to populate this table.",
                ) if queryset.count() == 0 else None,
            },
        })

    @list_unit_users_docs
    @action(detail=True, methods=["get"], url_path="users")
    def users(self, request, pk=None):
        unit = self._get_visible_unit()
        queryset = OrganizationUsers.objects.filter(
            organization=unit.organization,
            unit=unit,
        ).select_related("organization", "unit", "user")
        q = (request.query_params.get("q") or "").strip()
        status_filter = request.query_params.get("status")
        if q:
            queryset = queryset.filter(
                Q(user__email__icontains=q) |
                Q(user__username__icontains=q) |
                Q(user__first_name__icontains=q) |
                Q(user__last_name__icontains=q) |
                Q(user__organization_identifiers__identifier_value__icontains=q)
            ).distinct()
        if status_filter:
            queryset = queryset.filter(membership_status=status_filter)
        queryset = apply_sorting(queryset, request, USER_SORT_FIELDS, default="user__first_name")
        page_slice, pagination = paginate_queryset(request, queryset)
        serializer = UnitUserListItemSerializer(page_slice, many=True)
        return Response({
            "data": serializer.data,
            "meta": {
                "pagination": pagination,
                "bulkSelectionReady": True,
                "emptyState": _empty_state(
                    "NO_UNIT_USERS",
                    "No users in this unit",
                    "Assign users to this unit to populate this table.",
                ) if queryset.count() == 0 else None,
            },
        })

    @list_unit_audit_logs_docs
    @action(detail=True, methods=["get"], url_path="audit-logs")
    def audit_logs(self, request, pk=None):
        unit = self._get_visible_unit()
        self._ensure_audit_viewer(unit)
        queryset = get_unit_audit_queryset(unit)
        action_filter = request.query_params.get("action")
        result_filter = request.query_params.get("result")
        if action_filter:
            queryset = queryset.filter(action__icontains=action_filter)
        if result_filter:
            queryset = queryset.filter(result=result_filter)
        queryset = apply_sorting(queryset, request, AUDIT_SORT_FIELDS)
        page_slice, pagination = paginate_queryset(request, queryset)
        serializer = TenantAuditLogSerializer(page_slice, many=True)
        return Response({
            "data": serializer.data,
            "meta": {
                "pagination": pagination,
                "emptyState": _empty_state(
                    "NO_UNIT_AUDIT_EVENTS",
                    "No audit events yet",
                    "Unit governance and operational events will appear here.",
                ) if queryset.count() == 0 else None,
            },
        })

    @export_unit_report_docs
    @action(detail=True, methods=["post"], url_path="reports/export")
    @transaction.atomic
    def export_report(self, request, pk=None):
        unit = self._get_visible_unit()
        actions = get_allowed_actions(request.user, unit.organization, unit)
        if not actions["export_report"]:
            raise PermissionDenied("You do not have permission to export this unit report.")
        next_report_id = (Reports.objects.order_by("-report_id").values_list("report_id", flat=True).first() or 0) + 1
        report = Reports.objects.create(
            report_id=next_report_id,
            generated_by=request.user,
            report_type="unit_export",
            description=f"Unit export for unit_id={unit.unit_id}",
            status="queued",
        )
        OrganizationReports.objects.create(
            organization=unit.organization,
            report=report,
        )
        log_tenant_action(
            organization=unit.organization,
            actor_user=request.user,
            action=f"Triggered unit report export for '{unit.name}'",
            action_category="report",
            target_entity_type="report",
            target_entity_id=report.report_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            metadata={"report_type": "unit_export", "report_status": report.status},
        )
        return Response({
            "data": {
                "jobId": str(report.report_id),
                "status": "queued",
                "reportType": "unit_export",
                "unitId": unit.unit_id,
            }
        }, status=status.HTTP_202_ACCEPTED)

    @bulk_assign_unit_users_docs
    @action(detail=False, methods=["post"], url_path="bulk/users/assign")
    @transaction.atomic
    def bulk_assign_users(self, request):
        organization = self._organization()
        serializer = UnitBulkUserAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        unit = Unit.objects.filter(organization=organization, unit_id=serializer.validated_data["unit_id"]).first()
        if not unit:
            return error_response("UNIT_NOT_FOUND", "Unit not found.", status_code=status.HTTP_404_NOT_FOUND)
        self._ensure_super_admin(unit=unit, action_label="bulk user assignment")
        results = []
        successes = 0
        for user_id in serializer.validated_data["user_ids"]:
            membership = OrganizationUsers.objects.filter(
                organization=organization,
                user_id=user_id,
            ).select_related("user").first()
            if not membership:
                results.append({"user_id": user_id, "status": "failed", "code": "USER_NOT_FOUND_IN_TENANT"})
                continue
            if membership.unit_id and membership.unit_id != unit.unit_id:
                results.append({"user_id": user_id, "status": "failed", "code": "USER_ALREADY_IN_ANOTHER_UNIT"})
                continue
            membership.unit = unit
            membership.save(update_fields=["unit"])
            successes += 1
            results.append({"user_id": user_id, "status": "assigned", "unit_id": unit.unit_id})
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Bulk assigned users to unit '{unit.name}'",
            action_category="unit_user_membership",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success" if successes == len(results) else "failed",
            request=request,
            after_data={"results": results},
        )
        return Response({
            "data": results,
            "meta": {
                "requested": len(results),
                "succeeded": successes,
                "failed": len(results) - successes,
                "partialSuccess": successes not in {0, len(results)},
            },
            "warnings": [{
                "code": "BULK_PARTIAL_FAILURE",
                "message": "Some records could not be assigned.",
            }] if successes not in {0, len(results)} else [],
        })

    @bulk_move_unit_users_docs
    @action(detail=False, methods=["post"], url_path="bulk/users/move")
    @transaction.atomic
    def bulk_move_users(self, request):
        serializer = UnitBulkUserMoveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        organization = self._organization()
        from_unit = Unit.objects.filter(organization=organization, unit_id=serializer.validated_data["from_unit_id"]).first()
        to_unit = Unit.objects.filter(organization=organization, unit_id=serializer.validated_data["to_unit_id"]).first()
        if not from_unit or not to_unit:
            return error_response("UNIT_NOT_FOUND", "One or both units could not be found.", status_code=status.HTTP_404_NOT_FOUND)
        self._ensure_super_admin(unit=from_unit, action_label="bulk user move")
        results = []
        successes = 0
        for user_id in serializer.validated_data["user_ids"]:
            membership = OrganizationUsers.objects.filter(
                organization=organization,
                user_id=user_id,
                unit=from_unit,
            ).select_related("user").first()
            if not membership:
                results.append({"user_id": user_id, "status": "failed", "code": "USER_NOT_IN_SOURCE_UNIT"})
                continue
            membership.unit = to_unit
            membership.save(update_fields=["unit"])
            removed_audiences = 0
            if serializer.validated_data["remove_from_source_audiences"]:
                removed_audiences = AudienceMember.objects.filter(
                    user_id=user_id,
                    audience__organization=organization,
                    audience__unit=from_unit,
                    is_active=True,
                ).update(is_active=False)
            successes += 1
            results.append({
                "user_id": user_id,
                "status": "moved",
                "from_unit_id": from_unit.unit_id,
                "to_unit_id": to_unit.unit_id,
                "removed_source_audiences": removed_audiences,
            })
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Bulk moved users from '{from_unit.name}' to '{to_unit.name}'",
            action_category="unit_user_membership",
            target_entity_type="unit",
            target_entity_id=to_unit.unit_id,
            target_display=to_unit.name,
            unit=to_unit,
            result="success" if successes == len(results) else "failed",
            reason=serializer.validated_data.get("reason") or None,
            request=request,
            after_data={"results": results},
        )
        return Response({
            "data": results,
            "meta": {
                "requested": len(results),
                "succeeded": successes,
                "failed": len(results) - successes,
                "partialSuccess": successes not in {0, len(results)},
            },
        })

    @bulk_assign_unit_admins_docs
    @action(detail=False, methods=["post"], url_path="bulk/admins/assign")
    @transaction.atomic
    def bulk_assign_admins(self, request):
        organization = self._organization()
        unit_id = request.data.get("unit_id")
        unit = Unit.objects.filter(organization=organization, unit_id=unit_id).first()
        if not unit:
            return error_response("UNIT_NOT_FOUND", "Unit not found.", status_code=status.HTTP_404_NOT_FOUND)
        self._ensure_super_admin(unit=unit, action_label="bulk admin assignment")
        serializer = UnitAdminBulkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        current_user_ids = [admin["user_id"] for admin in get_unit_admins(unit)]
        self._sync_unit_admins(
            unit,
            current_user_ids + serializer.validated_data["user_ids"],
            allow_empty=False,
            reason="Bulk admin assignment",
            move_memberships_to_unit=True,
        )
        return Response({"data": get_unit_admins(unit)})

    @bulk_remove_unit_admins_docs
    @action(detail=False, methods=["post"], url_path="bulk/admins/remove")
    @transaction.atomic
    def bulk_remove_admins(self, request):
        organization = self._organization()
        unit_id = request.data.get("unit_id")
        unit = Unit.objects.filter(organization=organization, unit_id=unit_id).first()
        if not unit:
            return error_response("UNIT_NOT_FOUND", "Unit not found.", status_code=status.HTTP_404_NOT_FOUND)
        self._ensure_super_admin(unit=unit, action_label="bulk admin removal")
        serializer = UnitAdminBulkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        remove_ids = set(serializer.validated_data["user_ids"])
        current_user_ids = [admin["user_id"] for admin in get_unit_admins(unit) if admin["user_id"] not in remove_ids]
        self._sync_unit_admins(unit, current_user_ids, allow_empty=unit.status != "active", reason="Bulk admin removal")
        return Response({"data": get_unit_admins(unit)})

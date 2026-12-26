"""Tenant-scoped user management and current-user profile endpoints."""

import csv
import io
import json
import logging
import uuid

from django.core.serializers.json import DjangoJSONEncoder
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import (
    AudienceMember,
    Invitations,
    OrganizationAudience,
    OrganizationRole,
    OrganizationUserIdentifier,
    OrganizationUserRole,
    OrganizationUsers,
    TenantUserImportBatch,
    TenantAuditLog,
    Unit,
    UserProfile,
    Users,
)
from api.permissions import CanReadScopedUsers, IsTenantSuperOrUnitAdmin
from api.services.tenant_scope_service import permitted_audience_ids, resolve_tenant_scope
from api.docs.user_docs import (
    activate_user_docs,
    bulk_assign_audience_users_docs,
    bulk_deactivate_users_docs,
    bulk_export_users_docs,
    bulk_resend_user_invitations_docs,
    bulk_send_user_invitations_docs,
    confirm_user_import_docs,
    create_user_docs,
    deactivate_user_docs,
    duplicate_check_user_docs,
    list_user_audit_logs_docs,
    list_users_docs,
    overview_users_docs,
    preview_user_import_docs,
    invitation_status_user_docs,
    send_user_invitation_docs,
    resend_user_invitation_docs,
    revoke_user_invitation_docs,
    inspect_user_account_setup_docs,
    complete_user_account_setup_docs,
    retrieve_user_docs,
    transfer_user_docs,
    update_user_docs,
)
from api.pagination import StandardResultsSetPagination
from api.permissions import (
    TENANT_AUDIENCE_ADMIN,
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
)
from api.serializers import TenantAuditLogSerializer, UserProfileSerializer, UserSerializer
from api.services.audit_service import log_tenant_action
from api.services.organization_service import build_unique_username, get_or_create_org_role
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise, get_plan_limits
from api.services.tenant_context_service import require_tenant_context
from api.services.user_management_service import (
    ADMIN_ROLES,
    admin_scope_payload,
    admin_assignments,
    build_internal_email,
    ensure_can_manage_membership,
    ensure_unit_in_scope,
    eligible_replacement_memberships,
    get_actor_scope,
    membership_snapshot,
    orphaned_admin_scopes,
    reassign_admin_scopes,
    role_api_value,
    role_filter_values,
    role_model_value,
    split_full_name,
    validate_unit_and_audiences,
    visible_memberships,
)
from api.services.user_access_service import (
    access_invitation_payload,
    directory_identity, lock_invitation_organization,
    create_user_access_invitation,
    latest_access_invitation,
    revoke_user_access_invitation,
)
from api.user_management_serializers import (
    TenantUserBulkAssignAudienceSerializer,
    TenantUserBulkDeactivateSerializer,
    TenantUserBulkSelectionSerializer,
    TenantUserDetailSerializer,
    TenantUserImportConfirmSerializer,
    TenantUserImportPreviewSerializer,
    TenantUserListSerializer,
    TenantUserStatusSerializer,
    TenantUserTransferSerializer,
    TenantUserUpdateSerializer,
    TenantUserWriteSerializer,
    UserAccountSetupSerializer,
)
from api.services.invitation_service import accept_invitation


IMPORT_PREVIEW_TTL_HOURS = 1
MAX_IMPORT_ROWS = 5000
logger = logging.getLogger(__name__)
USER_ACCESS_STATUSES = {
    "no_email",
    "pending_invitation",
    "pending_setup",
    "active",
    "invitation_expired",
    "invitation_revoked",
    "disabled",
}


def _normalize_status(value):
    return (value or "Active").strip().lower()


def _validation_detail(exc):
    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, "message_dict"):
            return exc.message_dict
        return {"non_field_errors": exc.messages}
    if isinstance(exc, IntegrityError):
        return {"non_field_errors": ["A user with the supplied identity already exists."]}
    detail = getattr(exc, "detail", str(exc))
    return detail if isinstance(detail, dict) else {"non_field_errors": detail}


def _access_status_filter(request):
    value = (request.query_params.get("access_status") or "").strip().lower()
    if value and value not in USER_ACCESS_STATUSES:
        raise ValidationError({
            "access_status": [
                "Select a valid access status: "
                + ", ".join(sorted(USER_ACCESS_STATUSES))
                + "."
            ]
        })
    return value


def _filter_memberships_by_role(queryset, organization, value):
    role_values = role_filter_values(value)
    if role_api_value(value) != "user":
        return queryset.filter(
            Q(membership_status="pending", directory_invite_role__in=role_values) |
            Q(user__organization_role_assignments__organization=organization,
              user__organization_role_assignments__role__name__in=role_values),
        )
    assigned_user_ids = OrganizationUserRole.objects.filter(
        organization=organization,
    ).values("user_id")
    admin_user_ids = OrganizationUserRole.objects.filter(
        organization=organization,
        role__name__in=ADMIN_ROLES,
    ).values("user_id")
    ordinary_user_ids = OrganizationUserRole.objects.filter(
        organization=organization,
        role__name__in=role_values,
    ).values("user_id")
    return queryset.exclude(Q(membership_status="pending") & ~Q(directory_invite_role__in=role_values)).exclude(user_id__in=admin_user_ids).filter(
        Q(user_id__in=ordinary_user_ids) | ~Q(user_id__in=assigned_user_ids)
    )


def _prefetched_memberships(queryset, organization):
    return queryset.select_related("user", "unit", "organization").prefetch_related(
        Prefetch(
            "user__organization_identifiers",
            queryset=OrganizationUserIdentifier.objects.filter(
                organization=organization,
                is_active=True,
            ).order_by("-is_primary", "id"),
        ),
        Prefetch(
            "user__audiencemember_set",
            queryset=AudienceMember.objects.filter(
                audience__organization=organization,
            ).select_related("audience"),
        ),
        Prefetch(
            "user__organization_role_assignments",
            queryset=OrganizationUserRole.objects.filter(
                organization=organization,
            ).select_related("role", "unit", "audience"),
        ),
        Prefetch(
            "access_invitations",
            queryset=Invitations.objects.select_related("invited_role", "invited_audience").order_by("-created_at", "-pk"),
        ),
    )


def _validate_unique_identity(organization, *, email, identifier, exclude_user_id=None):
    if email:
        duplicate_email = OrganizationUsers.objects.filter(
            organization=organization,
            contact_email__iexact=email,
        )
        if exclude_user_id:
            duplicate_email = duplicate_email.exclude(user_id=exclude_user_id)
        if duplicate_email.exists():
            raise ValidationError({"email": ["A user with this email already exists."]})
    duplicate_identifier = OrganizationUserIdentifier.objects.filter(
        organization=organization,
        identifier_value__iexact=identifier,
        is_active=True,
    )
    if exclude_user_id:
        duplicate_identifier = duplicate_identifier.exclude(user_id=exclude_user_id)
    if duplicate_identifier.exists():
        raise ValidationError({
            "matric_or_staff_id": ["A user with this matric/staff ID already exists."]
        })


def _set_role(organization, membership, role_name, audiences):
    role_name = role_model_value(role_name)
    role = get_or_create_org_role(organization, role_name)
    OrganizationUserRole.objects.filter(
        organization=organization,
        user=membership.user,
    ).delete()
    if role_name == TENANT_UNIT_ADMIN:
        OrganizationUserRole.objects.create(
            organization=organization, user=membership.user, role=role, unit=membership.unit,
        )
    elif role_name == TENANT_AUDIENCE_ADMIN:
        if not audiences:
            raise ValidationError({"initial_audience_ids": ["Audience Admin requires at least one audience."]})
        for audience in audiences:
            OrganizationUserRole.objects.create(
                organization=organization,
                user=membership.user,
                role=role,
                unit=membership.unit,
                audience=audience,
            )
    else:
        OrganizationUserRole.objects.create(
            organization=organization, user=membership.user, role=role,
        )


def _sync_audiences(organization, membership, audiences):
    target_ids = {audience.audience_id for audience in audiences}
    AudienceMember.objects.filter(
        user=membership.user,
        audience__organization=organization,
        is_active=True,
    ).exclude(audience_id__in=target_ids).update(is_active=False)
    for audience in audiences:
        item, _ = AudienceMember.objects.get_or_create(
            user=membership.user,
            audience=audience,
            defaults={"is_active": True},
        )
        if not item.is_active:
            item.is_active = True
            item.save(update_fields=["is_active"])


@transaction.atomic
def _create_membership(
    *, organization, actor, payload, request, source="manual", send_invitation=True,
):
    lock_invitation_organization(organization.pk)
    email = payload.get("email")
    identifier = payload["matric_or_staff_id"]
    unit, audiences = validate_unit_and_audiences(
        organization, payload["unit_id"], payload.get("initial_audience_ids", []),
    )
    ensure_unit_in_scope(actor, organization, unit, [a.audience_id for a in audiences])
    scope = get_actor_scope(actor, organization)
    role_name = role_model_value(payload.get("role", "user"))
    if role_name in ADMIN_ROLES and not scope["is_super_admin"]:
        raise PermissionDenied("Only Super Admin can assign administrator roles.")
    if role_name in ADMIN_ROLES and _normalize_status(payload.get("status")) != "active":
        raise ValidationError({"status": ["Administrator users must be created as active."]})

    existing = OrganizationUsers.objects.filter(
        organization=organization, contact_email__iexact=email, membership_status="pending",
    ).first() if email else None
    if existing:
        invitation = latest_access_invitation(existing)
        if (not invitation or invitation.purpose != Invitations.PURPOSE_MEMBERSHIP
                or invitation.status != Invitations.STATUS_PENDING
                or invitation.invited_role.name != role_name or existing.unit_id != unit.pk
                or {a.pk for a in audiences} != ({invitation.invited_audience_id} if invitation.invited_audience_id else set())
                or _normalize_status(payload.get("status")) != "active"):
            raise ValidationError({"email": ["Existing pending invitation has a different scope or state. Use the invitation actions."]})
        _validate_unique_identity(organization, email=email, identifier=identifier, exclude_user_id=existing.user_id)
        old_identifier = OrganizationUserIdentifier.objects.filter(
            organization=organization, user=existing.user, is_active=True,
        ).first()
        if old_identifier and old_identifier.identifier_value.lower() != identifier.lower():
            raise ValidationError({"matric_or_staff_id": ["Existing directory identifier differs."]})
        if not old_identifier:
            OrganizationUserIdentifier.objects.create(
                organization=organization, user=existing.user, identifier_type="matric_or_staff_id",
                identifier_value=identifier, is_primary=True, is_active=True, metadata={"source": source},
            )
        if not existing.display_name:
            existing.display_name = payload["full_name"]
            existing.save(update_fields=["display_name"])
        return existing
    if email and Invitations.objects.filter(
        organization=organization, invited_email__iexact=email, status=Invitations.STATUS_PENDING,
        expires_at__gt=timezone.now(),
    ).exists():
        raise ValidationError({"email": ["An invitation already exists. Manage it in Users or reconcile legacy invitations."]})
    _validate_unique_identity(organization, email=email, identifier=identifier)
    enforce_plan_limit_or_raise(
        organization, "create_member", user=actor, request=request,
        metadata={"source": source, "unit_id": unit.unit_id},
    )
    user = Users.objects.filter(email__iexact=email).first() if email else None
    created_user = user is None
    first_name, last_name = split_full_name(payload["full_name"])
    if user is None:
        auth_email = email or build_internal_email(organization)
        user = directory_identity(auth_email, first_name or None, last_name or None)
    elif OrganizationUsers.objects.filter(organization=organization, user=user).exists():
        raise ValidationError({"email": ["This user already belongs to the tenant."]})

    active = _normalize_status(payload.get("status")) == "active"
    membership = OrganizationUsers.objects.create(
        organization=organization,
        user=user,
        unit=unit,
        display_name=payload["full_name"],
        contact_email=email,
        access_status=(
            "no_email"
            if not email
            else ("pending_invitation" if user.has_usable_password() else "pending_setup")
        ),
        is_active=active,
        membership_status="active" if active else "suspended",
        membership_type="member",
        joined_at=timezone.now(),
        invited_at=timezone.now(),
        accepted_at=timezone.now(),
        invited_by=actor,
    )
    OrganizationUserIdentifier.objects.create(
        organization=organization,
        user=user,
        identifier_type="matric_or_staff_id",
        identifier_value=identifier,
        is_primary=True,
        is_active=True,
        metadata={"source": source},
    )
    _sync_audiences(organization, membership, audiences)
    _set_role(organization, membership, role_name, audiences)
    if email and send_invitation:
        create_user_access_invitation(membership, actor, request=request)
    log_tenant_action(
        organization=organization,
        actor_user=actor,
        action="user.created",
        action_category="user_management",
        target_entity_type="user",
        target_entity_id=user.user_id,
        target_display=membership.display_name,
        unit=unit,
        result="success",
        request=request,
        after_data=membership_snapshot(membership),
        metadata={"source": source, "created_auth_user": created_user},
    )
    return membership


@extend_schema_view(
    list=list_users_docs,
    retrieve=retrieve_user_docs,
    create=create_user_docs,
    partial_update=update_user_docs,
    update=update_user_docs,
)
class UserViewSet(viewsets.ModelViewSet):
    queryset = OrganizationUsers.objects.none()
    permission_classes = [IsAuthenticated, IsTenantSuperOrUnitAdmin]
    pagination_class = StandardResultsSetPagination
    http_method_names = ["get", "post", "patch", "put", "head", "options"]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def _organization(self):
        organization = getattr(self.request, "organization", None)
        if not organization:
            raise PermissionDenied("Organization context is required.")
        return organization

    def get_queryset(self):
        organization = self._organization()
        from api.services.invitation_service import expire_stale_invitations
        expire_stale_invitations(organization=organization)
        queryset = visible_memberships(self.request.user, organization)
        return _prefetched_memberships(queryset, organization)

    def get_object(self):
        user_id = self.kwargs.get("pk")
        membership = self.get_queryset().filter(user_id=user_id).first()
        if membership is None:
            from rest_framework.exceptions import NotFound
            raise NotFound("User was not found in your tenant scope.")
        self.check_object_permissions(self.request, membership)
        return membership

    def get_serializer_class(self):
        if self.action == "retrieve":
            return TenantUserDetailSerializer
        if self.action == "create":
            return TenantUserWriteSerializer
        if self.action in {"update", "partial_update"}:
            return TenantUserUpdateSerializer
        return TenantUserListSerializer

    def get_permissions(self):
        if self.action in {"list", "retrieve", "overview"}:
            return [IsAuthenticated(), CanReadScopedUsers()]
        return super().get_permissions()

    def _bulk_membership_map(self, user_ids):
        queryset = self.get_queryset().filter(user_id__in=user_ids)
        return {membership.user_id: membership for membership in queryset}

    @staticmethod
    def _bulk_response(results):
        succeeded = sum(1 for item in results if item["status"] == "success")
        failed = len(results) - succeeded
        return Response({
            "requested_count": len(results),
            "succeeded_count": succeeded,
            "failed_count": failed,
            "partial_success": bool(succeeded and failed),
            "results": results,
        })

    @staticmethod
    def _bulk_failure(user_id, code, message, details=None):
        item = {
            "user_id": user_id,
            "status": "failed",
            "code": code,
            "message": message,
        }
        if details is not None:
            item["details"] = details
        return item

    def _filtered_directory(self, request):
        queryset = self.get_queryset()
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(display_name__icontains=search)
                | Q(contact_email__icontains=search)
                | Q(user__organization_identifiers__organization=self._organization(),
                    user__organization_identifiers__identifier_value__icontains=search,
                    user__organization_identifiers__is_active=True)
            ).distinct()
        unit_id = request.query_params.get("unit_id") or request.query_params.get("unit")
        audience_id = request.query_params.get("audience_id") or request.query_params.get("audience")
        if unit_id:
            queryset = queryset.filter(unit_id=unit_id)
        if audience_id:
            allowed = permitted_audience_ids(resolve_tenant_scope(request))
            if not str(audience_id).isdigit() or int(audience_id) not in allowed:
                queryset = queryset.none()
            else:
                queryset = queryset.filter(
                    Q(user__audiencemember__audience_id=audience_id,
                      user__audiencemember__is_active=True) |
                    Q(membership_status="pending", directory_invite_audience=audience_id),
                )
        if request.query_params.get("status"):
            active = request.query_params["status"].lower() == "active"
            if active:
                queryset = queryset.filter(is_active=True, membership_status="active")
            else:
                queryset = queryset.exclude(is_active=True, membership_status="active")
        if request.query_params.get("role"):
            queryset = _filter_memberships_by_role(
                queryset,
                self._organization(),
                request.query_params["role"],
            )
        access_status = _access_status_filter(request)
        if access_status:
            queryset = queryset.filter(access_status=access_status)
        return queryset.distinct()

    def list(self, request, *args, **kwargs):
        queryset = self._filtered_directory(request)
        ordering_map = {
            "full_name": "display_name",
            "-full_name": "-display_name",
            "date_added": "joined_at",
            "-date_added": "-joined_at",
            "last_login": "user__last_login",
            "-last_login": "-user__last_login",
            "email": "contact_email",
            "-email": "-contact_email",
        }
        ordering = ordering_map.get(request.query_params.get("ordering"), "-joined_at")
        queryset = queryset.order_by(ordering, "-id").distinct()
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page, many=True)
        response = self.get_paginated_response(serializer.data)
        return response

    def retrieve(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.get_object()).data)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "message": "Unable to create user.",
                "errors": {
                    field: [str(message) for message in messages]
                    for field, messages in serializer.errors.items()
                },
            }, status=status.HTTP_400_BAD_REQUEST)
        try:
            membership = _create_membership(
                organization=self._organization(),
                actor=request.user,
                payload=serializer.validated_data,
                request=request,
                send_invitation=serializer.validated_data.get("send_invitation", True),
            )
        except (ValidationError, DjangoValidationError, IntegrityError) as exc:
            details = _validation_detail(exc)
            return Response({
                "message": "Unable to create user.",
                "errors": {
                    field: (
                        [str(message) for message in messages]
                        if isinstance(messages, (list, tuple))
                        else [str(messages)]
                    )
                    for field, messages in details.items()
                },
            }, status=status.HTTP_400_BAD_REQUEST)
        membership = _prefetched_memberships(
            OrganizationUsers.objects.filter(pk=membership.pk), self._organization(),
        ).get()
        return Response(
            TenantUserDetailSerializer(membership, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        membership = self.get_object()
        if membership.membership_status == "pending":
            raise ValidationError({"user": ["Manage this pending record through invitation actions until acceptance."]})
        serializer = self.get_serializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        changing_admin = "role" in data or (
            "status" in data and admin_assignments(membership).exists()
        )
        ensure_can_manage_membership(
            request.user, self._organization(), membership, admin_action=changing_admin,
        )
        before = membership_snapshot(membership)
        identifier = OrganizationUserIdentifier.objects.filter(
            organization=self._organization(), user=membership.user, is_active=True,
        ).order_by("-is_primary", "id").first()
        next_email = data.get("email", membership.contact_email)
        next_identifier = data.get("matric_or_staff_id", identifier.identifier_value if identifier else "")
        _validate_unique_identity(
            self._organization(), email=next_email, identifier=next_identifier,
            exclude_user_id=membership.user_id,
        )
        unit_id = data.get("unit_id", membership.unit_id)
        audience_ids = data.get(
            "audience_ids",
            list(AudienceMember.objects.filter(
                user=membership.user, audience__organization=self._organization(), is_active=True,
            ).values_list("audience_id", flat=True)),
        )
        unit, audiences = validate_unit_and_audiences(self._organization(), unit_id, audience_ids)
        ensure_unit_in_scope(request.user, self._organization(), unit, audience_ids)
        if membership.unit_id != unit.unit_id:
            raise ValidationError({"unit_id": ["Use the transfer endpoint to change a user's unit."]})
        if "full_name" in data:
            membership.display_name = data["full_name"]
        if "email" in data:
            membership.contact_email = data["email"]
            if not data["email"]:
                revoke_user_access_invitation(membership, request.user, request=request)
                membership.access_status = "no_email"
            elif membership.access_status in {
                "no_email", "invitation_expired", "invitation_revoked",
            }:
                membership.access_status = (
                    "pending_invitation"
                    if membership.user.has_usable_password()
                    else "pending_setup"
                )
        membership.save(update_fields=[
            "display_name", "contact_email", "access_status",
        ])
        if identifier:
            identifier.identifier_value = next_identifier
            identifier.save(update_fields=["identifier_value", "updated_at"])
        else:
            OrganizationUserIdentifier.objects.create(
                organization=self._organization(), user=membership.user,
                identifier_type="matric_or_staff_id", identifier_value=next_identifier,
                is_primary=True, is_active=True, metadata={"source": "manual_edit"},
            )
        _sync_audiences(self._organization(), membership, audiences)
        if "role" in data:
            if orphaned_admin_scopes(membership):
                raise ValidationError({"role": ["Reassign the user's admin scopes before changing this role."]})
            _set_role(self._organization(), membership, data["role"], audiences)
        if "status" in data:
            requested_active = _normalize_status(data["status"]) == "active"
            currently_active = membership.is_active and membership.membership_status == "active"
            if requested_active != currently_active:
                if not requested_active:
                    primary_admin_blocked = (
                        membership.is_primary_admin
                        and not OrganizationUsers.objects.filter(
                            organization=self._organization(),
                            is_primary_admin=True,
                            is_active=True,
                            membership_status="active",
                        ).exclude(pk=membership.pk).exists()
                    )
                    if orphaned_admin_scopes(membership) or primary_admin_blocked:
                        raise ValidationError({
                            "status": [
                                "Use the deactivate endpoint with replacement_admin_id to reassign administrator scopes."
                            ]
                        })
                self._set_membership_status(
                    request, membership, requested_active, data,
                )
        log_tenant_action(
            organization=self._organization(), actor_user=request.user,
            action="user.updated",
            action_category="user_management", target_entity_type="user",
            target_entity_id=membership.user_id, target_display=membership.display_name,
            unit=membership.unit, request=request, reason=data.get("reason") or None,
            before_data=before, after_data=membership_snapshot(membership),
        )
        refreshed = _prefetched_memberships(
            OrganizationUsers.objects.filter(pk=membership.pk), self._organization(),
        ).get()
        return Response(TenantUserDetailSerializer(
            refreshed, context={"request": request},
        ).data)

    update = partial_update

    @overview_users_docs
    @action(detail=False, methods=["get"], url_path="overview")
    def overview(self, request):
        queryset = self._filtered_directory(request)
        week_start = timezone.now() - timezone.timedelta(days=7)
        total_users = queryset.count()
        active_users = queryset.filter(
            is_active=True,
            membership_status="active",
            access_status="active",
        ).count()
        pending_access = queryset.filter(
            access_status__in=("pending_invitation", "pending_setup"),
        ).count()
        no_email = queryset.filter(
            Q(access_status="no_email")
            | Q(contact_email__isnull=True)
            | Q(contact_email="")
        ).count()
        plan_limits = get_plan_limits(self._organization())
        user_limit = plan_limits["max_users_allowed"] or None
        usage_percentage = (
            round((active_users / user_limit) * 100, 1)
            if user_limit
            else None
        )
        distribution = list(
            queryset.values("unit_id", "unit__name").annotate(count=Count("id", distinct=True)).order_by("-count", "unit__name")
        )
        return Response({
            "total_users": total_users,
            "active_users": active_users,
            "pending_access": pending_access,
            "no_email": no_email,
            "plan_usage": {
                "used": active_users,
                "limit": user_limit,
                "percentage": usage_percentage,
                "is_unlimited": user_limit is None,
            },
            # Kept for existing clients while they migrate to the new overview cards.
            "total_active_users": active_users,
            "new_registrations_this_week": queryset.filter(joined_at__gte=week_start).count(),
            "unit_distribution": [
                {
                    "unit_id": row["unit_id"],
                    "unit_name": row["unit__name"],
                    "user_count": row["count"],
                    "percentage": round((row["count"] / total_users) * 100, 1) if total_users else 0,
                }
                for row in distribution
            ],
        })

    @duplicate_check_user_docs
    @action(detail=False, methods=["get"], url_path="duplicate-check")
    def duplicate_check(self, request):
        email = (request.query_params.get("email") or "").strip()
        identifier = (request.query_params.get("matric_or_staff_id") or "").strip()
        exclude_user_id = request.query_params.get("exclude_user_id")
        email_query = OrganizationUsers.objects.filter(
            organization=self._organization(), contact_email__iexact=email,
        )
        identifier_query = OrganizationUserIdentifier.objects.filter(
            organization=self._organization(), identifier_value__iexact=identifier, is_active=True,
        )
        if exclude_user_id:
            email_query = email_query.exclude(user_id=exclude_user_id)
            identifier_query = identifier_query.exclude(user_id=exclude_user_id)
        email_conflict = email_query.select_related("user").first() if email else None
        identifier_conflict = identifier_query.select_related("user").first() if identifier else None
        conflicts = []
        if email_conflict:
            conflicts.append({
                "field": "email", "user_id": email_conflict.user_id,
                "message": "A user with this email already exists.",
            })
        if identifier_conflict:
            conflicts.append({
                "field": "matric_or_staff_id", "user_id": identifier_conflict.user_id,
                "message": "A user with this matric/staff ID already exists.",
            })
        return Response({
            "email_available": email_conflict is None,
            "matric_or_staff_id_available": identifier_conflict is None,
            "conflicts": conflicts,
        })

    def _bulk_invitations(self, request, *, resend):
        serializer = TenantUserBulkSelectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_ids = serializer.validated_data["user_ids"]
        memberships = self._bulk_membership_map(user_ids)
        results = []
        for user_id in user_ids:
            membership = memberships.get(user_id)
            if not membership:
                results.append(self._bulk_failure(
                    user_id, "NOT_FOUND_OR_OUT_OF_SCOPE",
                    "User was not found in your tenant scope.",
                ))
                continue
            if not membership.contact_email:
                results.append(self._bulk_failure(
                    user_id, "EMAIL_REQUIRED",
                    "Add an email before sending an invitation.",
                ))
                continue
            if membership.access_status == "active":
                results.append(self._bulk_failure(
                    user_id, "ACCESS_ALREADY_ACTIVE",
                    "This user already has active login access.",
                ))
                continue
            if membership.access_status == "disabled":
                results.append(self._bulk_failure(
                    user_id, "USER_DISABLED",
                    "Reactivate this user before sending an invitation.",
                ))
                continue
            current = latest_access_invitation(membership)
            if (
                not resend
                and current
                and current.status == Invitations.STATUS_PENDING
                and not current.is_expired
            ):
                results.append(self._bulk_failure(
                    user_id, "INVITATION_ALREADY_PENDING",
                    "A pending invitation already exists; use resend instead.",
                ))
                continue
            try:
                with transaction.atomic():
                    invitation = create_user_access_invitation(
                        membership, request.user, request=request, resend=resend,
                    )
                results.append({
                    "user_id": user_id,
                    "status": "success",
                    "code": "INVITATION_RESENT" if resend else "INVITATION_SENT",
                    "message": "Invitation queued for delivery.",
                    "invitation_id": invitation.invite_id,
                    "access_status": membership.access_status,
                })
            except APIException as exc:
                results.append(self._bulk_failure(
                    user_id,
                    str(getattr(exc, "default_code", "INVITATION_FAILED")).upper(),
                    str(exc.detail),
                ))
            except Exception:
                logger.exception(
                    "Unexpected bulk invitation failure for user %s.", user_id,
                )
                results.append(self._bulk_failure(
                    user_id, "INVITATION_FAILED",
                    "The invitation could not be queued.",
                ))
        return self._bulk_response(results)

    @bulk_send_user_invitations_docs
    @action(detail=False, methods=["post"], url_path="bulk/send-invitations")
    def bulk_send_invitations(self, request):
        return self._bulk_invitations(request, resend=False)

    @bulk_resend_user_invitations_docs
    @action(detail=False, methods=["post"], url_path="bulk/resend-invitations")
    def bulk_resend_invitations(self, request):
        return self._bulk_invitations(request, resend=True)

    @bulk_deactivate_users_docs
    @action(detail=False, methods=["post"], url_path="bulk/deactivate")
    def bulk_deactivate(self, request):
        serializer = TenantUserBulkDeactivateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user_ids = data["user_ids"]
        memberships = self._bulk_membership_map(user_ids)
        results = []
        for user_id in user_ids:
            membership = memberships.get(user_id)
            if not membership:
                results.append(self._bulk_failure(
                    user_id, "NOT_FOUND_OR_OUT_OF_SCOPE",
                    "User was not found in your tenant scope.",
                ))
                continue
            if user_id == request.user.user_id:
                results.append(self._bulk_failure(
                    user_id, "SELF_DEACTIVATION_NOT_ALLOWED",
                    "You cannot deactivate your own account in a bulk action.",
                ))
                continue
            assignments = list(admin_assignments(membership))
            if assignments and not data["confirm_admins"]:
                results.append(self._bulk_failure(
                    user_id, "ADMIN_CONFIRMATION_REQUIRED",
                    "Confirm administrator deactivation before continuing.",
                    {"admin_scopes": admin_scope_payload(assignments)},
                ))
                continue
            primary_admin_blocked = (
                membership.is_primary_admin
                and not OrganizationUsers.objects.filter(
                    organization=self._organization(),
                    is_primary_admin=True,
                    is_active=True,
                    membership_status="active",
                ).exclude(pk=membership.pk).exists()
            )
            if orphaned_admin_scopes(membership) or primary_admin_blocked:
                results.append(self._bulk_failure(
                    user_id, "ADMIN_REASSIGNMENT_REQUIRED",
                    "This administrator cannot be bulk-deactivated until their scope is reassigned.",
                    {"admin_scopes": admin_scope_payload(assignments)},
                ))
                continue
            try:
                with transaction.atomic():
                    response = self._set_membership_status(
                        request,
                        membership,
                        False,
                        {"reason": data.get("reason", "")},
                    )
                if response.status_code >= 400:
                    results.append(self._bulk_failure(
                        user_id, "DEACTIVATION_FAILED",
                        response.data.get("message", "User could not be deactivated."),
                        response.data,
                    ))
                else:
                    results.append({
                        "user_id": user_id,
                        "status": "success",
                        "code": "USER_DEACTIVATED",
                        "message": response.data["message"],
                    })
            except APIException as exc:
                results.append(self._bulk_failure(
                    user_id,
                    str(getattr(exc, "default_code", "DEACTIVATION_FAILED")).upper(),
                    str(exc.detail),
                ))
        return self._bulk_response(results)

    @bulk_assign_audience_users_docs
    @action(detail=False, methods=["post"], url_path="bulk/assign-audience")
    def bulk_assign_audience(self, request):
        serializer = TenantUserBulkAssignAudienceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        audience = OrganizationAudience.objects.filter(
            organization=self._organization(),
            audience_id=data["audience_id"],
            is_archived=False,
        ).select_related("unit").first()
        if not audience:
            raise ValidationError({"audience_id": ["Select a valid active tenant audience."]})
        ensure_unit_in_scope(
            request.user,
            self._organization(),
            audience.unit,
            [audience.audience_id],
        )
        memberships = self._bulk_membership_map(data["user_ids"])
        results = []
        for user_id in data["user_ids"]:
            membership = memberships.get(user_id)
            if not membership:
                results.append(self._bulk_failure(
                    user_id, "NOT_FOUND_OR_OUT_OF_SCOPE",
                    "User was not found in your tenant scope.",
                ))
                continue
            if membership.unit_id != audience.unit_id:
                results.append(self._bulk_failure(
                    user_id, "AUDIENCE_UNIT_MISMATCH",
                    "The user's unit does not match the audience unit.",
                ))
                continue
            try:
                with transaction.atomic():
                    audience_member, created = AudienceMember.objects.get_or_create(
                        audience=audience,
                        user=membership.user,
                        defaults={"is_active": True},
                    )
                    changed = created or not audience_member.is_active
                    if not audience_member.is_active:
                        audience_member.is_active = True
                        audience_member.save(update_fields=["is_active"])
                    if changed:
                        log_tenant_action(
                            organization=self._organization(),
                            actor_user=request.user,
                            action="user.audience_assigned",
                            action_category="user_management",
                            target_entity_type="user",
                            target_entity_id=membership.user_id,
                            target_display=membership.display_name,
                            unit=membership.unit,
                            audience=audience,
                            request=request,
                            after_data={"audience_id": audience.audience_id},
                            metadata={"source": "bulk"},
                        )
                results.append({
                    "user_id": user_id,
                    "status": "success",
                    "code": "AUDIENCE_ASSIGNED" if changed else "ALREADY_ASSIGNED",
                    "message": (
                        "User assigned to audience."
                        if changed else "User already belongs to this audience."
                    ),
                })
            except APIException as exc:
                results.append(self._bulk_failure(
                    user_id,
                    str(getattr(exc, "default_code", "ASSIGNMENT_FAILED")).upper(),
                    str(exc.detail),
                ))
        return self._bulk_response(results)

    @bulk_export_users_docs
    @action(detail=False, methods=["post"], url_path="bulk/export")
    def bulk_export(self, request):
        serializer = TenantUserBulkSelectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_ids = serializer.validated_data["user_ids"]
        memberships = self._bulk_membership_map(user_ids)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="synkup-users-export.csv"'
        writer = csv.writer(response)
        writer.writerow([
            "Full Name", "Email", "Matric/Staff ID", "Unit", "Audiences",
            "Role", "Status", "Access Status", "Date Added", "Last Login",
        ])
        exported_ids = []
        for user_id in user_ids:
            membership = memberships.get(user_id)
            if not membership:
                continue
            serialized = TenantUserListSerializer(
                membership, context={"request": request},
            ).data
            writer.writerow([
                serialized["full_name"],
                serialized["email"] or "",
                serialized["matric_or_staff_id"] or "",
                (serialized["unit"] or {}).get("name", ""),
                ", ".join(item["name"] for item in serialized["audiences"]),
                serialized["role"],
                serialized["status"],
                serialized["access_status"],
                serialized["date_added"] or "",
                serialized["last_login"] or "",
            ])
            exported_ids.append(user_id)
        response["X-Exported-Count"] = str(len(exported_ids))
        response["X-Skipped-Count"] = str(len(user_ids) - len(exported_ids))
        log_tenant_action(
            organization=self._organization(),
            actor_user=request.user,
            action="user.bulk_exported",
            action_category="user_management",
            target_entity_type="user_export",
            target_entity_id=str(uuid.uuid4()),
            target_display="Selected users export",
            request=request,
            metadata={
                "requested_count": len(user_ids),
                "exported_count": len(exported_ids),
                "user_ids": exported_ids,
            },
        )
        return response

    @transfer_user_docs
    @action(detail=True, methods=["post"], url_path="transfer")
    @transaction.atomic
    def transfer(self, request, pk=None):
        membership = self.get_object()
        if membership.membership_status == "pending":
            raise ValidationError({"user": ["Manage this pending record through invitation actions."]})
        assignments = list(admin_assignments(membership))
        ensure_can_manage_membership(
            request.user, self._organization(), membership, admin_action=bool(assignments),
        )
        if assignments:
            raise ValidationError({
                "user_id": ["Reassign or remove the user's administrator scopes before transferring units."]
            })
        serializer = TenantUserTransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        unit, audiences = validate_unit_and_audiences(
            self._organization(), data["target_unit_id"], data["audience_ids"],
        )
        ensure_unit_in_scope(request.user, self._organization(), unit, data["audience_ids"])
        before = membership_snapshot(membership)
        old_unit = membership.unit
        removed = list(
            AudienceMember.objects.filter(
                user=membership.user, audience__organization=self._organization(), is_active=True,
            ).values("audience_id", "audience__name")
        )
        AudienceMember.objects.filter(
            user=membership.user, audience__organization=self._organization(), is_active=True,
        ).update(is_active=False)
        membership.unit = unit
        membership.save(update_fields=["unit"])
        _sync_audiences(self._organization(), membership, audiences)
        log_tenant_action(
            organization=self._organization(), actor_user=request.user,
            action="user.transferred",
            action_category="user_transfer", target_entity_type="user",
            target_entity_id=membership.user_id, target_display=membership.display_name,
            unit=unit, request=request, reason=data.get("reason") or None,
            before_data=before, after_data=membership_snapshot(membership),
            metadata={"from_unit_id": getattr(old_unit, "unit_id", None), "cleared_audiences": removed},
        )
        return Response({
            "id": membership.user_id,
            "full_name": membership.display_name,
            "previous_unit": (
                {"id": old_unit.unit_id, "name": old_unit.name} if old_unit else None
            ),
            "new_unit": {"id": unit.unit_id, "name": unit.name},
            "audiences_removed": [
                {"id": row["audience_id"], "name": row["audience__name"]} for row in removed
            ],
            "message": (
                "User transferred successfully. Audience memberships were removed and must be reassigned."
                if removed else "User transferred successfully."
            ),
        })

    def _set_membership_status(self, request, membership, active, data):
        lock_invitation_organization(membership.organization_id)
        membership.refresh_from_db()
        if membership.membership_status == "pending":
            raise ValidationError({"user": ["Manage this pending record through invitation actions."]})
        ensure_can_manage_membership(
            request.user, self._organization(), membership, admin_action=bool(admin_assignments(membership)),
        )
        before = membership_snapshot(membership)
        reassigned = []
        if not active:
            revoke_user_access_invitation(
                membership, request.user, request=request,
            )
            orphaned = orphaned_admin_scopes(membership)
            primary_admin_requires_replacement = (
                membership.is_primary_admin
                and not OrganizationUsers.objects.filter(
                    organization=self._organization(),
                    is_primary_admin=True,
                    is_active=True,
                    membership_status="active",
                ).exclude(pk=membership.pk).exists()
            )
            if orphaned or primary_admin_requires_replacement:
                required_assignments = list(admin_assignments(membership))
                replacement_id = data.get("replacement_admin_id")
                if not replacement_id:
                    eligible = eligible_replacement_memberships(membership, required_assignments)
                    log_tenant_action(
                        organization=self._organization(), actor_user=request.user,
                        action="user.deactivated", action_category="user_status",
                        target_entity_type="user", target_entity_id=membership.user_id,
                        target_display=membership.display_name, unit=membership.unit,
                        request=request, result="denied",
                        reason="Administrator scope reassignment is required.",
                        before_data=before,
                        metadata={"admin_scopes": admin_scope_payload(required_assignments)},
                    )
                    return Response({
                        "message": "This administrator cannot be deactivated until their scope is reassigned.",
                        "requires_reassignment": True,
                        "admin_scopes": admin_scope_payload(required_assignments),
                        "eligible_replacements": [
                            {
                                "id": item.user_id,
                                "full_name": item.display_name,
                                "role": role_api_value(
                                    required_assignments[0].role.name
                                    if required_assignments else "user"
                                ),
                            }
                            for item in eligible
                        ],
                    }, status=status.HTTP_409_CONFLICT)
                replacement = OrganizationUsers.objects.filter(
                    organization=self._organization(), user_id=replacement_id,
                    is_active=True, membership_status="active",
                ).select_related("user").first()
                if not replacement or replacement.user_id == membership.user_id:
                    raise ValidationError({"replacement_admin_id": ["Select another active user in this tenant."]})
                assignments = reassign_admin_scopes(membership, replacement)
                if primary_admin_requires_replacement:
                    replacement.is_primary_admin = True
                    if replacement.membership_type == "member":
                        replacement.membership_type = "admin"
                    replacement.save(update_fields=["is_primary_admin", "membership_type"])
                    membership.is_primary_admin = False
                    membership.save(update_fields=["is_primary_admin"])
                reassigned = [
                    {
                        "role": item.role.name,
                        "unit_id": item.unit_id,
                        "audience_id": item.audience_id,
                        "replacement_user_id": replacement.user_id,
                    }
                    for item in assignments
                ]
            else:
                removed_assignments = list(admin_assignments(membership))
                reassigned = [
                    {
                        "role": item.role.name,
                        "unit_id": item.unit_id,
                        "audience_id": item.audience_id,
                        "replacement_user_id": None,
                    }
                    for item in removed_assignments
                ]
                for item in removed_assignments:
                    item.delete()
            membership.membership_status = "suspended"
            membership.is_active = False
            membership.access_status = "disabled"
        else:
            membership.membership_status = "active"
            membership.is_active = True
            if not membership.contact_email:
                membership.access_status = "no_email"
            elif membership.user.has_usable_password():
                latest = latest_access_invitation(membership)
                membership.access_status = (
                    "pending_invitation" if latest and latest.status != Invitations.STATUS_ACCEPTED else "active"
                )
            else:
                membership.access_status = "pending_setup"
        membership.save(update_fields=[
            "membership_status", "is_active", "access_status",
        ])
        action_name = "user.activated" if active else "user.deactivated"
        log_tenant_action(
            organization=self._organization(), actor_user=request.user,
            action=action_name,
            action_category="user_status", target_entity_type="user",
            target_entity_id=membership.user_id, target_display=membership.display_name,
            unit=membership.unit, request=request, reason=data.get("reason") or None,
            before_data=before, after_data=membership_snapshot(membership),
            metadata={"admin_reassignments": reassigned},
        )
        if reassigned and any(item["replacement_user_id"] for item in reassigned):
            log_tenant_action(
                organization=self._organization(), actor_user=request.user,
                action="user.admin_scope_reassigned",
                action_category="user_admin_reassignment", target_entity_type="user",
                target_entity_id=membership.user_id, target_display=membership.display_name,
                unit=membership.unit, request=request, reason=data.get("reason") or None,
                before_data=before, after_data={"admin_scopes": reassigned},
            )
        changed_at = timezone.now()
        return Response({
            "id": membership.user_id,
            "status": "active" if active else "inactive",
            "activated_at" if active else "deactivated_at": changed_at,
            "message": "User activated successfully." if active else "User deactivated successfully.",
            "history_preserved": True,
        })

    @activate_user_docs
    @action(detail=True, methods=["post"], url_path="activate")
    @transaction.atomic
    def activate(self, request, pk=None):
        serializer = TenantUserStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._set_membership_status(request, self.get_object(), True, serializer.validated_data)

    @deactivate_user_docs
    @action(detail=True, methods=["post"], url_path="deactivate")
    @transaction.atomic
    def deactivate(self, request, pk=None):
        serializer = TenantUserStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._set_membership_status(request, self.get_object(), False, serializer.validated_data)

    @list_user_audit_logs_docs
    @action(detail=True, methods=["get"], url_path="audit-logs")
    def audit_logs(self, request, pk=None):
        membership = self.get_object()
        ensure_can_manage_membership(request.user, self._organization(), membership)
        queryset = TenantAuditLog.objects.filter(
            organization=self._organization(),
            target_entity_type="user",
            target_entity_id=str(membership.user_id),
        ).select_related("actor_user", "organization", "unit", "audience")
        page = self.paginate_queryset(queryset)
        actor_ids = {item.actor_user_id for item in page if item.actor_user_id}
        actor_names = dict(OrganizationUsers.objects.filter(
            organization=self._organization(), user_id__in=actor_ids,
        ).values_list("user_id", "display_name"))
        results = []
        for item in page:
            keys = set(item.before_data or {}) | set(item.after_data or {})
            changes = {
                key: {
                    "old": (item.before_data or {}).get(key),
                    "new": (item.after_data or {}).get(key),
                }
                for key in keys
                if (item.before_data or {}).get(key) != (item.after_data or {}).get(key)
            }
            results.append({
                "id": item.id,
                "action": item.action,
                "actor": (
                    {
                        "id": item.actor_user_id,
                        "name": actor_names.get(
                            item.actor_user_id,
                            item.actor_user.email if item.actor_user else None,
                        ),
                    }
                    if item.actor_user_id else None
                ),
                "timestamp": item.created_at,
                "reason": item.reason,
                "changes": changes,
            })
        return self.get_paginated_response(results)

    @preview_user_import_docs
    @action(detail=False, methods=["post"], url_path="import/preview")
    def import_preview(self, request):
        scope = get_actor_scope(request.user, self._organization())
        if not (scope["is_super_admin"] or scope["unit_ids"] or scope["audience_ids"]):
            raise PermissionDenied("You do not have permission to import tenant users.")
        serializer = TenantUserImportPreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uploaded = serializer.validated_data["file"]
        if not (uploaded.name or "").lower().endswith(".csv"):
            raise ValidationError({"file": ["Upload a CSV file."]})
        if uploaded.size > 5 * 1024 * 1024:
            raise ValidationError({"file": ["CSV cannot exceed 5 MB."]})
        try:
            decoded = uploaded.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationError({"file": ["CSV must be UTF-8 encoded."]})
        reader = csv.DictReader(io.StringIO(decoded))
        normalized_headers = {
            (name or "").strip().lower(): name for name in (reader.fieldnames or [])
        }
        required = {"name", "matric/staff id", "unit"}
        missing = sorted(required - set(normalized_headers))
        if missing:
            raise ValidationError({"file": [f"Missing required columns: {', '.join(missing)}."]})
        rows = list(reader)
        if len(rows) > MAX_IMPORT_ROWS:
            raise ValidationError({"file": [f"CSV cannot contain more than {MAX_IMPORT_ROWS} rows."]})
        if not rows:
            raise ValidationError({"file": ["CSV contains no user rows."]})

        preview = []
        seen_emails = set()
        seen_identifiers = set()
        valid_payloads = []
        for row_number, raw in enumerate(rows, start=2):
            row = {(key or "").strip().lower(): (value or "").strip() for key, value in raw.items()}
            requested_role = row.get("role") or "user"
            requested_status = row.get("status") or "active"
            audience_names = [
                value.strip()
                for value in (row.get("audience") or "").replace(";", ",").split(",")
                if value.strip()
            ]
            payload = {
                "full_name": row.get("name", ""),
                "email": row.get("email") or None,
                "matric_or_staff_id": row.get("matric/staff id", ""),
                "unit_name": row.get("unit", ""),
                "role": requested_role,
                "requested_status": requested_status,
            }
            errors = []
            if (
                role_model_value(requested_role) in ADMIN_ROLES
                and not scope["is_super_admin"]
            ):
                errors.append("Only Super Admin can import administrator roles.")
            for field, label in (
                ("full_name", "Name"), ("matric_or_staff_id", "Matric/Staff ID"), ("unit_name", "Unit"),
            ):
                if not payload[field]:
                    errors.append(f"{label} is required.")
            email_key = (payload["email"] or "").lower()
            identifier_key = payload["matric_or_staff_id"].lower()
            if email_key and email_key in seen_emails:
                errors.append("Duplicate email in file.")
            if identifier_key and identifier_key in seen_identifiers:
                errors.append("Duplicate Matric/Staff ID in file.")
            if email_key:
                seen_emails.add(email_key)
                if OrganizationUsers.objects.filter(
                    organization=self._organization(), contact_email__iexact=email_key,
                ).exists():
                    errors.append("Email already exists in tenant.")
            if identifier_key:
                seen_identifiers.add(identifier_key)
                if OrganizationUserIdentifier.objects.filter(
                    organization=self._organization(), identifier_value__iexact=identifier_key, is_active=True,
                ).exists():
                    errors.append("Matric/Staff ID already exists in tenant.")
            unit = Unit.objects.filter(
                organization=self._organization(), name__iexact=payload["unit_name"],
                is_archived=False,
            ).first()
            if payload["unit_name"] and not unit:
                errors.append("Unit was not found.")
            audience_ids = []
            if unit:
                for audience_name in audience_names:
                    audience = OrganizationAudience.objects.filter(
                        organization=self._organization(), unit=unit,
                        name__iexact=audience_name, is_active=True, is_archived=False,
                    ).first()
                    if not audience:
                        errors.append(f"Audience '{audience_name}' was not found in the selected unit.")
                    else:
                        audience_ids.append(audience.audience_id)
            if unit:
                try:
                    ensure_unit_in_scope(request.user, self._organization(), unit, audience_ids)
                except PermissionDenied:
                    errors.append("Unit is outside your assigned scope.")
            confirmed = {
                "full_name": payload["full_name"], "email": payload["email"],
                "matric_or_staff_id": payload["matric_or_staff_id"],
                "unit_id": unit.unit_id if unit else None,
                "initial_audience_ids": audience_ids,
                "role": requested_role, "status": requested_status,
                "row_number": row_number,
            }
            candidate = TenantUserWriteSerializer(data={
                key: value for key, value in confirmed.items() if key != "row_number"
            })
            if not candidate.is_valid():
                for field_errors in candidate.errors.values():
                    errors.extend(str(message) for message in field_errors)
            if not errors:
                confirmed.update(candidate.validated_data)
                valid_payloads.append(confirmed)
            preview.append({
                "row_number": row_number,
                "full_name": payload["full_name"],
                "email": payload["email"],
                "matric_or_staff_id": payload["matric_or_staff_id"],
                "unit_name": payload["unit_name"],
                "unit_id": unit.unit_id if unit else None,
                "audience_names": audience_names,
                "audience_ids": audience_ids,
                "status": "flagged" if errors else "valid",
                "reason": "; ".join(errors) if errors else None,
            })
        import_id = (
            f"imp_{timezone.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
        )
        flagged = sum(1 for row in preview if row["status"] == "flagged")
        TenantUserImportBatch.objects.create(
            import_id=import_id,
            organization=self._organization(),
            created_by=request.user,
            file_name=uploaded.name,
            preview_rows=preview,
            valid_rows=valid_payloads,
            expires_at=timezone.now() + timezone.timedelta(hours=IMPORT_PREVIEW_TTL_HOURS),
        )
        log_tenant_action(
            organization=self._organization(), actor_user=request.user,
            action="user.import_previewed", action_category="user_import",
            target_entity_type="user_import", request=request,
            after_data={"total_rows": len(preview), "valid_rows": len(valid_payloads), "flagged_rows": flagged},
            metadata={"file_name": uploaded.name, "import_batch_id": import_id},
        )
        return Response({
            "import_id": import_id,
            "total_rows": len(preview),
            "valid_count": len(valid_payloads),
            "flagged_count": flagged,
            "rows": preview,
        })

    @confirm_user_import_docs
    @action(detail=False, methods=["post"], url_path="import/confirm")
    def import_confirm(self, request):
        serializer = TenantUserImportConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        batch = TenantUserImportBatch.objects.filter(
            import_id=serializer.validated_data["import_id"],
            organization=self._organization(),
        ).first()
        if not batch:
            raise ValidationError({"import_id": ["Import preview was not found."]})
        if batch.created_by_id != request.user.user_id and not get_actor_scope(
            request.user, self._organization()
        )["is_super_admin"]:
            raise PermissionDenied("This import preview belongs to another administrator.")
        if batch.status == "confirmed":
            return Response(batch.result)
        if batch.expires_at <= timezone.now():
            batch.status = "expired"
            batch.save(update_fields=["status"])
            raise ValidationError({"import_id": ["Import preview has expired. Upload the CSV again."]})
        results = []
        created_memberships = []
        created = failed = 0
        skipped = sum(1 for row in batch.preview_rows if row.get("status") == "flagged")
        for payload in batch.valid_rows:
            payload = dict(payload)
            row_number = payload.pop("row_number", None)
            try:
                with transaction.atomic():
                    membership = _create_membership(
                        organization=self._organization(), actor=request.user,
                        payload=payload, request=request, source="csv_import",
                        send_invitation=serializer.validated_data["send_invitations"],
                    )
                created += 1
                created_memberships.append(membership)
                results.append({"row": row_number, "status": "created", "user_id": membership.user_id})
            except (ValidationError, DjangoValidationError, IntegrityError, PermissionDenied) as exc:
                detail = _validation_detail(exc)
                duplicate = "already exists" in str(detail).lower() or "already belongs" in str(detail).lower()
                skipped += int(duplicate)
                failed += int(not duplicate)
                results.append({
                    "row": row_number, "status": "skipped_duplicate" if duplicate else "failed",
                    "errors": detail,
                })
        log_tenant_action(
            organization=self._organization(), actor_user=request.user,
            action="user.import_confirmed", action_category="user_import",
            target_entity_type="user_import", request=request,
            after_data={"created": created, "skipped": skipped, "failed": failed},
            metadata={"results": results, "import_batch_id": batch.import_id},
        )
        created_ids = [membership.pk for membership in created_memberships]
        refreshed = _prefetched_memberships(
            OrganizationUsers.objects.filter(pk__in=created_ids), self._organization(),
        )
        result = {
            "created_count": created,
            "skipped_count": skipped,
            "failed_count": failed,
            "created_users": TenantUserListSerializer(
                refreshed, many=True, context={"request": request},
            ).data,
            "report_url": None,
            "invitation_eligible_count": sum(
                1 for item in created_memberships if item.contact_email
            ),
            "invitations_queued_count": (
                sum(1 for item in created_memberships if item.contact_email)
                if serializer.validated_data["send_invitations"] else 0
            ),
            "directory_only_count": sum(
                1 for item in created_memberships if not item.contact_email
            ),
            "existing_account_count": sum(
                1 for item in created_memberships if item.user.has_usable_password()
            ),
        }
        batch.status = "confirmed"
        batch.confirmed_at = timezone.now()
        batch.result = json.loads(json.dumps(result, cls=DjangoJSONEncoder))
        batch.save(update_fields=["status", "confirmed_at", "result"])
        return Response(result)

    @invitation_status_user_docs
    @action(detail=True, methods=["get"], url_path="invitation-status")
    def invitation_status(self, request, pk=None):
        membership = self.get_object()
        ensure_can_manage_membership(request.user, self._organization(), membership)
        return Response(access_invitation_payload(membership))

    @send_user_invitation_docs
    @action(detail=True, methods=["post"], url_path="send-invitation")
    @transaction.atomic
    def send_invitation(self, request, pk=None):
        membership = self.get_object()
        ensure_can_manage_membership(request.user, self._organization(), membership, admin_action=admin_assignments(membership).exists())
        if not membership.contact_email:
            raise ValidationError({"email": ["Add an email before sending an invitation."]})
        if membership.access_status == "active":
            raise ValidationError({"user": ["This user already has active login access."]})
        create_user_access_invitation(membership, request.user, request=request)
        return Response(access_invitation_payload(membership), status=status.HTTP_201_CREATED)

    @resend_user_invitation_docs
    @action(detail=True, methods=["post"], url_path="resend-invitation")
    @transaction.atomic
    def resend_invitation(self, request, pk=None):
        membership = self.get_object()
        ensure_can_manage_membership(request.user, self._organization(), membership, admin_action=admin_assignments(membership).exists())
        if not membership.contact_email:
            raise ValidationError({"email": ["Add an email before resending an invitation."]})
        if membership.access_status == "active":
            raise ValidationError({"user": ["This user already has active login access."]})
        create_user_access_invitation(
            membership, request.user, request=request, resend=True,
        )
        return Response(access_invitation_payload(membership))

    @revoke_user_invitation_docs
    @action(detail=True, methods=["post"], url_path="revoke-invitation")
    @transaction.atomic
    def revoke_invitation(self, request, pk=None):
        membership = self.get_object()
        ensure_can_manage_membership(request.user, self._organization(), membership, admin_action=admin_assignments(membership).exists())
        invitation = revoke_user_access_invitation(
            membership, request.user, request=request,
        )
        if not invitation:
            raise ValidationError({"invitation": ["There is no pending invitation to revoke."]})
        return Response(access_invitation_payload(membership))

    @action(detail=False, methods=["get"])
    def me(self, request):
        return Response(UserSerializer(request.user).data)

    @action(detail=False, methods=["put", "patch"])
    def update_profile(self, request):
        serializer = UserSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class UserProfileViewSet(viewsets.ModelViewSet):
    queryset = UserProfile.objects.all()
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return UserProfile.objects.filter(user=self.request.user)


class UserAccountSetupView(APIView):
    permission_classes = [AllowAny]

    def _invitation(self, token):
        invitation = Invitations.objects.filter(
            token=token,
            purpose=Invitations.PURPOSE_USER_ACCESS,
        ).select_related(
            "organization", "provisioned_membership__user",
        ).first()
        if not invitation:
            from rest_framework.exceptions import NotFound
            raise NotFound("Account setup invitation was not found.")
        return invitation

    @inspect_user_account_setup_docs
    def get(self, request, token):
        invitation = self._invitation(token)
        if invitation.status == Invitations.STATUS_PENDING and invitation.is_expired:
            from api.services.invitation_service import expire_stale_invitations
            expire_stale_invitations(organization=invitation.organization)
            invitation.refresh_from_db()
        return Response({
            "organization": {
                "id": invitation.organization_id,
                "name": invitation.organization.name,
                "subdomain": invitation.organization.subdomain,
            },
            "email": invitation.invited_email,
            "status": invitation.status,
            "expires_at": invitation.expires_at,
            "requires_password": not invitation.provisioned_membership.user.has_usable_password(),
        })

    @complete_user_account_setup_docs
    def post(self, request, token):
        invitation = self._invitation(token)
        serializer = UserAccountSetupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        requires_password = not invitation.provisioned_membership.user.has_usable_password()
        if requires_password and not serializer.validated_data.get("password"):
            raise ValidationError({
                "password": ["Password and password_confirm are required."]
            })
        result, status_code = accept_invitation(
            token,
            serializer.validated_data,
            acting_user=request.user if request.user.is_authenticated else None,
            request=request,
        )
        return Response(result, status=status_code)

import csv
import io
import zipfile
from xml.etree import ElementTree as ET

from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.docs.onboarding_docs import (
    onboarding_activate_step_docs,
    onboarding_admin_invites_docs,
    onboarding_admin_invites_create_docs,
    onboarding_admin_invites_delete_docs,
    onboarding_admin_invites_resend_docs,
    onboarding_admin_invite_roles_docs,
    onboarding_admin_invites_skip_docs,
    onboarding_audiences_docs,
    onboarding_audiences_create_docs,
    onboarding_audience_delete_docs,
    onboarding_audience_members_create_docs,
    onboarding_audience_members_docs,
    onboarding_audience_members_import_docs,
    onboarding_audience_update_docs,
    onboarding_complete_step_docs,
    onboarding_detail_docs,
    onboarding_launch_checklist_docs,
    onboarding_launch_docs,
    onboarding_profile_get_docs,
    onboarding_profile_patch_docs,
    onboarding_review_docs,
    onboarding_skip_step_docs,
    onboarding_units_docs,
    onboarding_units_create_docs,
    onboarding_unit_delete_docs,
    onboarding_unit_update_docs,
)
from api.models import AudienceMember, Invitations, OrganizationAudience, OrganizationRole, OrganizationUserIdentifier, OrganizationUserRole, OrganizationUsers, Unit, Users
from api.permissions import (
    PLATFORM_SYSTEM_ADMIN,
    TENANT_AUDIENCE_ADMIN,
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    get_active_membership,
    get_onboarding_viewable_admin_invites,
    get_onboarding_viewable_audiences,
    get_onboarding_viewable_units,
    user_can_manage_onboarding_audience,
    user_can_update_onboarding,
    user_has_organization_role,
    user_has_platform_role,
)
from api.serializers import (
    InvitationSerializer,
    AudienceMemberSerializer,
    OrganizationAudienceSerializer,
    OnboardingStepMutationSerializer,
    OnboardingAdminInviteSerializer,
    OnboardingAdminInviteSkipSerializer,
    OnboardingAudienceMembersAddSerializer,
    OnboardingAudienceMembersImportSerializer,
    OnboardingAudienceSetupSerializer,
    OrganizationOnboardingSerializer,
    OrganizationOnboardingReviewSerializer,
    OrganizationProfileOnboardingSerializer,
    OrganizationRoleOptionSerializer,
    OnboardingUnitSetupSerializer,
)
from api.services.onboarding_service import (
    can_launch_organization,
    complete_step,
    get_onboarding_launch_checklist,
    get_onboarding_status,
    get_onboarding_review,
    launch_organization,
    mark_step_active,
    skip_step,
    sync_audience_setup_step,
    sync_admin_invites_step,
    sync_organization_profile_step,
    sync_unit_setup_step,
)
from api.services.audit_service import log_tenant_action
from api.services.invitation_service import create_invitation, revoke_invitation, resend_invitation, expire_stale_invitations
from api.services.organization_service import build_unique_username, get_or_create_org_role
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise
from api.services.tenant_context_service import require_tenant_context
from api.utils.api_errors import error_response
from api.views.base import StandardizedErrorAPIView


def _platform_mutation_denied_response(
    *,
    request,
    organization,
    action,
    target_entity_type,
    target_display=None,
    unit=None,
    audience=None,
):
    if not user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}):
        return None

    log_tenant_action(
        organization=organization,
        actor_user=request.user,
        action=action,
        action_category="onboarding",
        target_entity_type=target_entity_type,
        target_entity_id=getattr(organization, "organization_id", None),
        target_display=target_display or organization.name,
        unit=unit,
        audience=audience,
        result="denied",
        reason="Platform admins are read-only on tenant onboarding routes.",
        request=request,
    )
    return error_response(
        "PLATFORM_READ_ONLY_ON_TENANT_ROUTE",
        "Platform admins cannot mutate tenant onboarding from this endpoint.",
        status_code=status.HTTP_403_FORBIDDEN,
    )


class OrganizationOnboardingDetailView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrganizationOnboardingSerializer

    @onboarding_detail_docs
    def get(self, request, organization_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )

        onboarding = get_onboarding_status(organization)
        return Response(OrganizationOnboardingSerializer(onboarding).data)


class OrganizationOnboardingProfileView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrganizationProfileOnboardingSerializer

    @onboarding_profile_get_docs
    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)
        serializer = OrganizationProfileOnboardingSerializer(
            organization,
            context={"is_platform_admin": is_platform_admin, "request": request},
        )
        return Response(serializer.data)

    @onboarding_profile_patch_docs
    def patch(self, request, organization_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action="Denied organization profile update by platform admin",
            target_entity_type="organization",
        )
        if platform_denied:
            return platform_denied
        membership = get_active_membership(request.user, organization=organization)

        if not user_can_update_onboarding(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied organization profile update",
                action_category="onboarding",
                target_entity_type="organization",
                target_entity_id=organization.organization_id,
                target_display=organization.name,
                result="denied",
                reason="Insufficient tenant onboarding permission",
                request=request,
                metadata={"organization_id": organization.organization_id},
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to update onboarding profile.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        before_data = OrganizationProfileOnboardingSerializer(organization).data
        serializer = OrganizationProfileOnboardingSerializer(
            organization,
            data=request.data,
            partial=True,
            context={"is_platform_admin": False, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()

        onboarding = sync_organization_profile_step(organization, user=request.user)
        response_serializer = OrganizationProfileOnboardingSerializer(
            organization,
            context={"request": request},
        )
        after_data = response_serializer.data
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action="Updated organization onboarding profile",
            action_category="onboarding",
            target_entity_type="organization",
            target_entity_id=organization.organization_id,
            target_display=organization.name,
            result="success",
            request=request,
            before_data=before_data,
            after_data=after_data,
            metadata={
                "membership_type": getattr(membership, "membership_type", None),
                "organization_profile_step_status": onboarding.steps.get(
                    step_key="organization_profile"
                ).status,
            },
        )
        return Response(response_serializer.data)


class OrganizationOnboardingReviewView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrganizationOnboardingReviewSerializer

    @onboarding_review_docs
    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)
        review_data = get_onboarding_review(organization)
        serializer = OrganizationOnboardingReviewSerializer({
            "organization": review_data["organization"],
            "primary_admin": review_data["primary_admin"],
            "subscription": review_data["subscription"],
            "onboarding": review_data["onboarding"],
            "unit_count": review_data["unit_count"],
            "audience_count": review_data["audience_count"],
            "invited_admin_count": review_data["invited_admin_count"],
            "pending_admin_invite_count": review_data["pending_admin_invite_count"],
            "accepted_admin_invite_count": review_data["accepted_admin_invite_count"],
            "revoked_admin_invite_count": review_data["revoked_admin_invite_count"],
            "admin_invites_skipped": review_data["admin_invites_skipped"],
            "blocking_issues": review_data["blocking_issues"],
            "can_launch": review_data["can_launch"],
        }, context={"request": request})
        return Response(serializer.data)


class OrganizationOnboardingUnitListCreateView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingUnitSetupSerializer

    @onboarding_units_docs
    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)
        units = get_onboarding_viewable_units(
            request.user,
            organization,
        ).order_by("name", "unit_id")
        onboarding = sync_unit_setup_step(organization)
        return Response({
            "count": units.count(),
            "unit_setup_completed": onboarding.steps.get(step_key="unit_setup").status == "completed",
            "results": OnboardingUnitSetupSerializer(units, many=True).data,
        })

    @onboarding_units_create_docs
    def post(self, request, organization_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action="Denied onboarding unit creation by platform admin",
            target_entity_type="unit",
        )
        if platform_denied:
            return platform_denied

        if not user_can_update_onboarding(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied onboarding unit creation",
                action_category="onboarding",
                target_entity_type="unit",
                result="denied",
                reason="Insufficient onboarding unit setup permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to create onboarding units.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        enforce_plan_limit_or_raise(
            organization,
            "create_unit",
            user=request.user,
            request=request,
        )

        serializer = OnboardingUnitSetupSerializer(
            data=request.data,
            context={"organization": organization, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        unit = serializer.save(
            organization=organization,
            created_by=request.user,
            updated_by=request.user,
        )
        onboarding = sync_unit_setup_step(organization, user=request.user)
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Created onboarding unit '{unit.name}'",
            action_category="onboarding",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            after_data=OnboardingUnitSetupSerializer(unit).data,
            metadata={
                "unit_setup_step_status": onboarding.steps.get(step_key="unit_setup").status,
            },
        )
        return Response(
            OnboardingUnitSetupSerializer(unit).data,
            status=status.HTTP_201_CREATED,
        )


class OrganizationOnboardingUnitDetailView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingUnitSetupSerializer

    def _get_unit(self, request, organization_id, unit_id, allow_platform=False):
        organization = require_tenant_context(request, allow_platform=allow_platform)
        unit = Unit.objects.filter(
            organization=organization,
            unit_id=unit_id,
        ).first()
        if not unit:
            raise PermissionDenied("Requested unit is outside the resolved organization scope.")
        return organization, unit

    @onboarding_unit_update_docs
    def patch(self, request, organization_id, unit_id):
        organization, unit = self._get_unit(
            request,
            organization_id,
            unit_id,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action=f"Denied onboarding unit update for '{unit.name}' by platform admin",
            target_entity_type="unit",
            target_display=unit.name,
            unit=unit,
        )
        if platform_denied:
            return platform_denied

        if not user_can_update_onboarding(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Denied onboarding unit update for '{unit.name}'",
                action_category="onboarding",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="denied",
                reason="Insufficient onboarding unit setup permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to update onboarding units.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        before_data = OnboardingUnitSetupSerializer(unit).data
        serializer = OnboardingUnitSetupSerializer(
            unit,
            data=request.data,
            partial=True,
            context={"organization": organization, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        updated_unit = serializer.save(updated_by=request.user)
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Updated onboarding unit '{updated_unit.name}'",
            action_category="onboarding",
            target_entity_type="unit",
            target_entity_id=updated_unit.unit_id,
            target_display=updated_unit.name,
            unit=updated_unit,
            result="success",
            request=request,
            before_data=before_data,
            after_data=OnboardingUnitSetupSerializer(updated_unit).data,
        )
        return Response(OnboardingUnitSetupSerializer(updated_unit).data)

    @onboarding_unit_delete_docs
    def delete(self, request, organization_id, unit_id):
        organization, unit = self._get_unit(
            request,
            organization_id,
            unit_id,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action=f"Denied onboarding unit archive for '{unit.name}' by platform admin",
            target_entity_type="unit",
            target_display=unit.name,
            unit=unit,
        )
        if platform_denied:
            return platform_denied

        if not user_can_update_onboarding(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Denied onboarding unit archive for '{unit.name}'",
                action_category="onboarding",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="denied",
                reason="Insufficient onboarding unit setup permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to archive onboarding units.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        onboarding = get_onboarding_status(organization)
        active_units = Unit.objects.filter(
            organization=organization,
            is_archived=False,
            is_active=True,
        )
        if (
            onboarding.status != "completed"
            and active_units.count() == 1
            and active_units.filter(unit_id=unit.unit_id).exists()
        ):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Blocked archive of last active onboarding unit '{unit.name}'",
                action_category="onboarding",
                target_entity_type="unit",
                target_entity_id=unit.unit_id,
                target_display=unit.name,
                unit=unit,
                result="failed",
                reason="At least one active unit is required before launch.",
                request=request,
            )
            return error_response(
                "LAST_ACTIVE_UNIT_REQUIRED",
                "At least one active unit is required before launch.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        before_data = OnboardingUnitSetupSerializer(unit).data
        unit.is_archived = True
        unit.is_active = False
        unit.updated_by = request.user
        unit.save()
        onboarding = sync_unit_setup_step(organization, user=request.user)
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Archived onboarding unit '{unit.name}'",
            action_category="onboarding",
            target_entity_type="unit",
            target_entity_id=unit.unit_id,
            target_display=unit.name,
            unit=unit,
            result="success",
            request=request,
            before_data=before_data,
            after_data=OnboardingUnitSetupSerializer(unit).data,
            metadata={
                "unit_setup_step_status": onboarding.steps.get(step_key="unit_setup").status,
            },
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


def _sync_audience_admin_assignments(*, organization, audience, actor_user, assigned_admin_ids, request=None):
    audience_admin_role = OrganizationRole.objects.filter(
        organization=organization,
        name="Audience Admin",
    ).first()
    if not audience_admin_role:
        return

    desired_ids = set(assigned_admin_ids or [])
    existing_assignments = OrganizationUserRole.objects.filter(
        organization=organization,
        role=audience_admin_role,
        audience=audience,
    )
    existing_ids = set(existing_assignments.values_list("user_id", flat=True))

    remove_ids = existing_ids - desired_ids
    add_ids = desired_ids - existing_ids

    if remove_ids:
        existing_assignments.filter(user_id__in=remove_ids).delete()

    active_memberships = OrganizationUsers.objects.filter(
        organization=organization,
        user_id__in=add_ids,
        membership_status="active",
        is_active=True,
    )
    for membership in active_memberships:
        OrganizationUserRole.objects.update_or_create(
            organization=organization,
            user=membership.user,
            role=audience_admin_role,
            audience=audience,
            defaults={"unit": audience.unit},
        )
        log_tenant_action(
            organization=organization,
            actor_user=actor_user,
            action=f"Assigned audience admin '{membership.user.email}'",
            action_category="organization_role_assignment",
            target_entity_type="organization_user_role",
            target_display=membership.user.email,
            unit=audience.unit,
            audience=audience,
            result="success",
            request=request,
            after_data={"role": "Audience Admin", "audience_id": audience.audience_id},
        )


def _column_letters_to_index(value):
    index = 0
    for char in value:
        if not char.isalpha():
            break
        index = (index * 26) + (ord(char.upper()) - ord("A") + 1)
    return max(index - 1, 0)


def _parse_xlsx_rows(uploaded_file):
    uploaded_file.seek(0)
    with zipfile.ZipFile(uploaded_file) as workbook:
        shared_strings = []
        if "xl/sharedStrings.xml" in workbook.namelist():
            root = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
            namespace = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            for string_item in root.findall("main:si", namespace):
                text_chunks = []
                for text_node in string_item.findall(".//main:t", namespace):
                    text_chunks.append(text_node.text or "")
                shared_strings.append("".join(text_chunks))

        worksheet_name = "xl/worksheets/sheet1.xml"
        if worksheet_name not in workbook.namelist():
            raise ValueError("The uploaded spreadsheet does not contain a readable first worksheet.")

        root = ET.fromstring(workbook.read(worksheet_name))
        namespace = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        rows = []
        for row_node in root.findall(".//main:sheetData/main:row", namespace):
            row_cells = {}
            for cell in row_node.findall("main:c", namespace):
                reference = cell.attrib.get("r", "")
                column_index = _column_letters_to_index(reference)
                cell_type = cell.attrib.get("t")
                value_node = cell.find("main:v", namespace)
                inline_text_node = cell.find("main:is/main:t", namespace)

                if inline_text_node is not None:
                    cell_value = inline_text_node.text or ""
                elif value_node is None or value_node.text is None:
                    cell_value = ""
                elif cell_type == "s":
                    shared_index = int(value_node.text)
                    cell_value = shared_strings[shared_index] if shared_index < len(shared_strings) else ""
                else:
                    cell_value = value_node.text

                row_cells[column_index] = cell_value.strip() if isinstance(cell_value, str) else cell_value

            if not row_cells:
                continue

            max_index = max(row_cells.keys())
            rows.append([row_cells.get(index, "") for index in range(max_index + 1)])

    return rows


def _parse_csv_rows(uploaded_file):
    uploaded_file.seek(0)
    raw = uploaded_file.read()
    decoded = raw.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(decoded))
    return [[(cell or "").strip() for cell in row] for row in reader if any((cell or "").strip() for cell in row)]


def _parse_member_import_rows(uploaded_file):
    filename = (getattr(uploaded_file, "name", "") or "").lower()
    if filename.endswith(".csv"):
        return _parse_csv_rows(uploaded_file), "csv"
    if filename.endswith(".xlsx"):
        return _parse_xlsx_rows(uploaded_file), "xlsx"
    raise ValueError("Upload a CSV or XLSX file.")


def _normalize_member_rows(raw_rows):
    if not raw_rows:
        return [], [{"row": 1, "error": "The uploaded file is empty."}]

    header = [str(value or "").strip().lower() for value in raw_rows[0]]
    expected = {"first_name", "last_name", "email", "identifier"}
    header_index = {column_name: idx for idx, column_name in enumerate(header) if column_name}

    if "email" not in header_index:
        return [], [{"row": 1, "error": "The file must include an email column."}]

    normalized_rows = []
    errors = []
    for row_number, row in enumerate(raw_rows[1:], start=2):
        payload = {}
        for column_name in expected:
            index = header_index.get(column_name)
            payload[column_name] = (
                str(row[index]).strip()
                if index is not None and index < len(row) and row[index] is not None
                else ""
            )
        if not any(payload.values()):
            continue
        normalized_rows.append({"row_number": row_number, **payload})

    if not normalized_rows and not errors:
        errors.append({"row": 2, "error": "The uploaded file has no member rows."})
    return normalized_rows, errors


def _create_or_attach_audience_members(*, organization, audience, actor_user, members, request=None):
    summary = {
        "created_users": 0,
        "added_memberships": 0,
        "added_to_audience": 0,
        "reactivated_audience_members": 0,
        "skipped_duplicates": 0,
        "errors": [],
        "results": [],
    }

    member_role = get_or_create_org_role(organization, "Member")

    for index, member_payload in enumerate(members, start=1):
        row_number = member_payload.get("row_number", index)
        email = (member_payload.get("email") or "").strip().lower()
        first_name = (member_payload.get("first_name") or "").strip()
        last_name = (member_payload.get("last_name") or "").strip()
        identifier = (member_payload.get("identifier") or "").strip()
        identifier_type = (member_payload.get("identifier_type") or "custom").strip() or "custom"

        if not email:
            summary["errors"].append({"row": row_number, "email": email, "error": "Email is required."})
            continue

        try:
            user = Users.objects.filter(email__iexact=email).first()
            created_user = False
            membership = OrganizationUsers.objects.filter(
                organization=organization,
                user=user,
            ).first() if user else None

            if identifier:
                duplicate_identifier = OrganizationUserIdentifier.objects.filter(
                    organization=organization,
                    identifier_value__iexact=identifier,
                    is_active=True,
                ).first()
                if duplicate_identifier and (user is None or duplicate_identifier.user_id != user.user_id):
                    summary["errors"].append({
                        "row": row_number,
                        "email": email,
                        "identifier": identifier,
                        "error": "Identifier already exists in this organization.",
                    })
                    continue

            if user is None:
                enforce_plan_limit_or_raise(
                    organization,
                    "create_member",
                    user=actor_user,
                    request=request,
                    metadata={"audience_id": audience.audience_id, "email": email},
                )
                username = build_unique_username(
                    identifier or first_name or email.split("@")[0],
                    last_name,
                    email,
                )
                user = Users.objects.create(
                    email=email,
                    username=username,
                    first_name=first_name or None,
                    last_name=last_name or None,
                    is_active=True,
                    is_verified=False,
                )
                user.set_unusable_password()
                user.save(update_fields=["password"])
                created_user = True
                summary["created_users"] += 1

            if membership is None:
                enforce_plan_limit_or_raise(
                    organization,
                    "create_member",
                    user=actor_user,
                    request=request,
                    metadata={"audience_id": audience.audience_id, "email": email},
                ) if not created_user else None
                membership = OrganizationUsers.objects.create(
                    organization=organization,
                    user=user,
                    unit=audience.unit,
                    is_active=True,
                    membership_status="active",
                    membership_type="member",
                    joined_at=timezone.now(),
                    invited_at=timezone.now(),
                    accepted_at=timezone.now(),
                    invited_by=actor_user,
                )
                OrganizationUserRole.objects.get_or_create(
                    organization=organization,
                    user=user,
                    role=member_role,
                )
                summary["added_memberships"] += 1
            elif membership.membership_status != "active" or not membership.is_active:
                summary["errors"].append({
                    "row": row_number,
                    "email": email,
                    "error": "User belongs to this organization but is not an active member.",
                })
                continue
            elif membership.unit_id is None:
                membership.unit = audience.unit
                membership.save(update_fields=["unit"])
            if identifier:
                current_match = OrganizationUserIdentifier.objects.filter(
                    organization=organization,
                    user=user,
                    identifier_value__iexact=identifier,
                    is_active=True,
                ).first()
                if current_match:
                    OrganizationUserIdentifier.objects.filter(
                        organization=organization,
                        user=user,
                        is_primary=True,
                        is_active=True,
                    ).exclude(pk=current_match.pk).update(is_primary=False, updated_at=timezone.now())
                    current_match.identifier_type = identifier_type
                    current_match.is_primary = True
                    current_match.metadata = {
                        **(current_match.metadata or {}),
                        "source": "onboarding_audience_member",
                    }
                    current_match.save(update_fields=["identifier_type", "is_primary", "metadata", "updated_at"])
                else:
                    OrganizationUserIdentifier.objects.filter(
                        organization=organization,
                        user=user,
                        is_primary=True,
                        is_active=True,
                    ).update(is_primary=False, updated_at=timezone.now())
                    OrganizationUserIdentifier.objects.create(
                        organization=organization,
                        user=user,
                        identifier_type=identifier_type,
                        identifier_value=identifier,
                        is_primary=True,
                        is_active=True,
                        metadata={"source": "onboarding_audience_member"},
                    )

            audience_member, created = AudienceMember.objects.get_or_create(
                audience=audience,
                user=user,
                defaults={"is_active": True},
            )
            if created:
                summary["added_to_audience"] += 1
                result_status = "added"
            elif not audience_member.is_active:
                audience_member.is_active = True
                audience_member.save(update_fields=["is_active"])
                summary["reactivated_audience_members"] += 1
                result_status = "reactivated"
            else:
                summary["skipped_duplicates"] += 1
                result_status = "duplicate"

            summary["results"].append({
                "row": row_number,
                "email": email,
                "user_id": user.user_id,
                "status": result_status,
                "identifier_type": identifier_type if identifier else None,
                "identifier": identifier or None,
            })
        except Exception as exc:
            summary["errors"].append({"row": row_number, "email": email, "error": str(exc)})

    return summary


class OrganizationOnboardingAudienceListCreateView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingAudienceSetupSerializer

    @onboarding_audiences_docs
    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)
        audiences = get_onboarding_viewable_audiences(
            request.user,
            organization,
        ).order_by("unit_id", "name", "audience_id")
        onboarding = sync_audience_setup_step(organization)
        return Response({
            "count": audiences.count(),
            "audience_setup_completed": onboarding.steps.get(step_key="audience_setup").status == "completed",
            "results": OrganizationAudienceSerializer(audiences, many=True).data,
        })

    @onboarding_audiences_create_docs
    def post(self, request, organization_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action="Denied onboarding audience creation by platform admin",
            target_entity_type="organization_audience",
        )
        if platform_denied:
            return platform_denied
        serializer = OnboardingAudienceSetupSerializer(
            data=request.data,
            context={"organization": organization, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        unit = serializer.validated_data["resolved_unit"]

        if not user_can_manage_onboarding_audience(request.user, organization, unit=unit):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied onboarding audience creation",
                action_category="onboarding",
                target_entity_type="organization_audience",
                unit=unit,
                result="denied",
                reason="Insufficient onboarding audience setup permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to create onboarding audiences.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        enforce_plan_limit_or_raise(
            organization,
            "create_audience",
            user=request.user,
            request=request,
            metadata={"unit_id": unit.unit_id},
        )

        assigned_admin_ids = serializer.validated_data.pop("assigned_admin_ids", [])
        serializer.validated_data.pop("resolved_unit", None)
        serializer.validated_data.pop("unit_id", None)
        audience = serializer.save(
            organization=organization,
            unit=unit,
        )
        _sync_audience_admin_assignments(
            organization=organization,
            audience=audience,
            actor_user=request.user,
            assigned_admin_ids=assigned_admin_ids,
            request=request,
        )
        onboarding = sync_audience_setup_step(organization, user=request.user)
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Created onboarding audience '{audience.name}'",
            action_category="onboarding",
            target_entity_type="organization_audience",
            target_entity_id=audience.audience_id,
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
            result="success",
            request=request,
            after_data=OrganizationAudienceSerializer(audience).data,
            metadata={"audience_setup_step_status": onboarding.steps.get(step_key="audience_setup").status},
        )
        return Response(OrganizationAudienceSerializer(audience).data, status=status.HTTP_201_CREATED)


class OrganizationOnboardingAudienceDetailView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingAudienceSetupSerializer

    def _get_audience(self, request, organization_id, audience_id, allow_platform=False):
        organization = require_tenant_context(request, allow_platform=allow_platform)
        audience = OrganizationAudience.objects.filter(
            organization=organization,
            audience_id=audience_id,
        ).select_related("unit").first()
        if not audience:
            raise PermissionDenied("Requested audience is outside the resolved organization scope.")
        return organization, audience

    @onboarding_audience_update_docs
    def patch(self, request, organization_id, audience_id):
        organization, audience = self._get_audience(
            request,
            organization_id,
            audience_id,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action=f"Denied onboarding audience update for '{audience.name}' by platform admin",
            target_entity_type="organization_audience",
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
        )
        if platform_denied:
            return platform_denied
        serializer = OnboardingAudienceSetupSerializer(
            audience,
            data=request.data,
            partial=True,
            context={"organization": organization, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        target_unit = serializer.validated_data.get("resolved_unit", audience.unit)

        if not user_can_manage_onboarding_audience(request.user, organization, unit=target_unit, audience=audience):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Denied onboarding audience update for '{audience.name}'",
                action_category="onboarding",
                target_entity_type="organization_audience",
                target_entity_id=audience.audience_id,
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient onboarding audience setup permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to update onboarding audiences.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        before_data = OrganizationAudienceSerializer(audience).data
        assigned_admin_ids = serializer.validated_data.pop("assigned_admin_ids", None)
        serializer.validated_data.pop("resolved_unit", None)
        serializer.validated_data.pop("unit_id", None)
        updated_audience = serializer.save(unit=target_unit)
        if assigned_admin_ids is not None:
            _sync_audience_admin_assignments(
                organization=organization,
                audience=updated_audience,
                actor_user=request.user,
                assigned_admin_ids=assigned_admin_ids,
                request=request,
            )
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Updated onboarding audience '{updated_audience.name}'",
            action_category="onboarding",
            target_entity_type="organization_audience",
            target_entity_id=updated_audience.audience_id,
            target_display=updated_audience.name,
            unit=updated_audience.unit,
            audience=updated_audience,
            result="success",
            request=request,
            before_data=before_data,
            after_data=OrganizationAudienceSerializer(updated_audience).data,
        )
        return Response(OrganizationAudienceSerializer(updated_audience).data)

    @onboarding_audience_delete_docs
    def delete(self, request, organization_id, audience_id):
        organization, audience = self._get_audience(
            request,
            organization_id,
            audience_id,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action=f"Denied onboarding audience archive for '{audience.name}' by platform admin",
            target_entity_type="organization_audience",
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
        )
        if platform_denied:
            return platform_denied

        if not user_can_manage_onboarding_audience(request.user, organization, unit=audience.unit, audience=audience):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Denied onboarding audience archive for '{audience.name}'",
                action_category="onboarding",
                target_entity_type="organization_audience",
                target_entity_id=audience.audience_id,
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient onboarding audience setup permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to archive onboarding audiences.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        onboarding = get_onboarding_status(organization)
        active_audiences = OrganizationAudience.objects.filter(
            organization=organization,
            is_archived=False,
            is_active=True,
        )
        if (
            onboarding.status != "completed"
            and active_audiences.count() == 1
            and active_audiences.filter(audience_id=audience.audience_id).exists()
        ):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Blocked archive of last active onboarding audience '{audience.name}'",
                action_category="onboarding",
                target_entity_type="organization_audience",
                target_entity_id=audience.audience_id,
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="failed",
                reason="At least one active audience is required before launch.",
                request=request,
            )
            return error_response(
                "LAST_ACTIVE_AUDIENCE_REQUIRED",
                "At least one active audience is required before launch.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        before_data = OrganizationAudienceSerializer(audience).data
        audience.is_archived = True
        audience.is_active = False
        audience.save()
        onboarding = sync_audience_setup_step(organization, user=request.user)
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Archived onboarding audience '{audience.name}'",
            action_category="onboarding",
            target_entity_type="organization_audience",
            target_entity_id=audience.audience_id,
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
            result="success",
            request=request,
            before_data=before_data,
            after_data=OrganizationAudienceSerializer(audience).data,
            metadata={"audience_setup_step_status": onboarding.steps.get(step_key="audience_setup").status},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class OrganizationOnboardingAudienceMembersView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingAudienceMembersAddSerializer

    def _get_audience(self, request, organization_id, audience_id, allow_platform=False):
        organization = require_tenant_context(request, allow_platform=allow_platform)
        audience = OrganizationAudience.objects.filter(
            organization=organization,
            audience_id=audience_id,
        ).select_related("unit").first()
        if not audience:
            raise PermissionDenied("Requested audience is outside the resolved organization scope.")
        return organization, audience

    @onboarding_audience_members_docs
    def get(self, request, organization_id, audience_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization, audience = self._get_audience(
            request,
            organization_id,
            audience_id,
            allow_platform=is_platform_admin,
        )
        if not is_platform_admin and not get_onboarding_viewable_audiences(request.user, organization).filter(
            audience_id=audience.audience_id
        ).exists():
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to view onboarding audience members.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        members = AudienceMember.objects.filter(
            audience=audience,
            is_active=True,
        ).select_related("user")
        return Response({
            "count": members.count(),
            "results": AudienceMemberSerializer(members, many=True).data,
        })

    @onboarding_audience_members_create_docs
    def post(self, request, organization_id, audience_id):
        organization, audience = self._get_audience(
            request,
            organization_id,
            audience_id,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action=f"Denied onboarding audience member add for '{audience.name}' by platform admin",
            target_entity_type="audience_member",
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
        )
        if platform_denied:
            return platform_denied

        if not user_can_manage_onboarding_audience(request.user, organization, unit=audience.unit, audience=audience):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Denied onboarding audience members add for '{audience.name}'",
                action_category="onboarding",
                target_entity_type="audience_member",
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient onboarding audience member permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to add onboarding audience members.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        serializer = OnboardingAudienceMembersAddSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        summary = _create_or_attach_audience_members(
            organization=organization,
            audience=audience,
            actor_user=request.user,
            members=serializer.validated_data["members"],
            request=request,
        )
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Added onboarding audience members to '{audience.name}'",
            action_category="onboarding",
            target_entity_type="audience_member",
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
            result="success" if not summary["errors"] else "failed",
            request=request,
            after_data={
                "created_users": summary["created_users"],
                "added_memberships": summary["added_memberships"],
                "added_to_audience": summary["added_to_audience"],
                "reactivated_audience_members": summary["reactivated_audience_members"],
                "skipped_duplicates": summary["skipped_duplicates"],
            },
            metadata={"errors": summary["errors"]},
        )
        return Response(summary, status=status.HTTP_200_OK)


class OrganizationOnboardingAudienceMembersImportView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingAudienceMembersImportSerializer

    def _get_audience(self, request, organization_id, audience_id, allow_platform=False):
        organization = require_tenant_context(request, allow_platform=allow_platform)
        audience = OrganizationAudience.objects.filter(
            organization=organization,
            audience_id=audience_id,
        ).select_related("unit").first()
        if not audience:
            raise PermissionDenied("Requested audience is outside the resolved organization scope.")
        return organization, audience

    @onboarding_audience_members_import_docs
    def post(self, request, organization_id, audience_id):
        organization, audience = self._get_audience(
            request,
            organization_id,
            audience_id,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action=f"Denied onboarding audience member import for '{audience.name}' by platform admin",
            target_entity_type="audience_member_import",
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
        )
        if platform_denied:
            return platform_denied

        if not user_can_manage_onboarding_audience(request.user, organization, unit=audience.unit, audience=audience):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Denied onboarding audience member import for '{audience.name}'",
                action_category="onboarding",
                target_entity_type="audience_member_import",
                target_display=audience.name,
                unit=audience.unit,
                audience=audience,
                result="denied",
                reason="Insufficient onboarding audience member import permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to import onboarding audience members.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        uploaded_file = request.FILES.get("file")
        if not uploaded_file:
            return error_response(
                "FILE_REQUIRED",
                "Upload a CSV or XLSX file.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        try:
            raw_rows, detected_format = _parse_member_import_rows(uploaded_file)
            normalized_rows, initial_errors = _normalize_member_rows(raw_rows)
        except ValueError as exc:
            return error_response(
                "INVALID_IMPORT_FILE",
                str(exc),
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        except zipfile.BadZipFile:
            return error_response(
                "INVALID_IMPORT_FILE",
                "The uploaded XLSX file is invalid or corrupted.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        except UnicodeDecodeError:
            return error_response(
                "INVALID_IMPORT_FILE",
                "The uploaded CSV file must be UTF-8 encoded.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        summary = _create_or_attach_audience_members(
            organization=organization,
            audience=audience,
            actor_user=request.user,
            members=normalized_rows,
            request=request,
        )
        if initial_errors:
            summary["errors"] = initial_errors + summary["errors"]
        summary["file_name"] = uploaded_file.name
        summary["format"] = detected_format
        summary["processed_rows"] = len(normalized_rows)

        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action=f"Imported onboarding audience members into '{audience.name}'",
            action_category="onboarding",
            target_entity_type="audience_member_import",
            target_display=audience.name,
            unit=audience.unit,
            audience=audience,
            result="success" if not summary["errors"] else "failed",
            request=request,
            after_data={
                "created_users": summary["created_users"],
                "added_memberships": summary["added_memberships"],
                "added_to_audience": summary["added_to_audience"],
                "reactivated_audience_members": summary["reactivated_audience_members"],
                "skipped_duplicates": summary["skipped_duplicates"],
                "processed_rows": summary["processed_rows"],
            },
            metadata={
                "file_name": uploaded_file.name,
                "format": detected_format,
                "errors": summary["errors"],
            },
        )
        return Response(summary, status=status.HTTP_200_OK)


class OrganizationOnboardingAdminInviteListCreateView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = InvitationSerializer

    @onboarding_admin_invites_docs
    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)
        membership = get_active_membership(request.user, organization=organization)
        can_view = (
            is_platform_admin or
            bool(getattr(membership, "is_primary_admin", False)) or
            user_has_organization_role(request.user, organization, {TENANT_SUPER_ADMIN}) or
            user_has_organization_role(request.user, organization, {TENANT_UNIT_ADMIN}) or
            user_has_organization_role(request.user, organization, {TENANT_AUDIENCE_ADMIN})
        )
        if not can_view:
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to view onboarding admin invites.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        expire_stale_invitations(organization=organization)
        invites = get_onboarding_viewable_admin_invites(
            request.user,
            organization,
        ).order_by("-created_at", "-invite_id")
        onboarding = sync_admin_invites_step(organization)
        return Response({
            "count": invites.count(),
            "pending_count": invites.filter(status=Invitations.STATUS_PENDING).count(),
            "accepted_count": invites.filter(status=Invitations.STATUS_ACCEPTED).count(),
            "revoked_count": invites.filter(status=Invitations.STATUS_REVOKED).count(),
            "expired_count": invites.filter(status=Invitations.STATUS_EXPIRED).count(),
            "admin_invites_step_status": onboarding.steps.get(step_key="admin_invites").status,
            "results": InvitationSerializer(invites, many=True).data,
        })

    @onboarding_admin_invites_create_docs
    def post(self, request, organization_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action="Denied onboarding admin invite creation by platform admin",
            target_entity_type="invitation",
        )
        if platform_denied:
            return platform_denied

        serializer = OnboardingAdminInviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invite_data = {
            **serializer.validated_data,
            "organization_id": organization.organization_id,
        }
        result, status_code = create_invitation(
            request.user,
            invite_data,
            request=request,
        )
        if isinstance(result, dict):
            if "code" in result and "message" in result:
                return error_response(
                    result["code"],
                    result["message"],
                    status_code=status_code,
                    details={k: v for k, v in result.items() if k not in {"code", "message"}},
                )
            message = result.get("error") or result.get("message") or "Invitation could not be created."
            details = {k: v for k, v in result.items() if k != 'error'}
            return error_response(
                "INVITATION_CREATE_FAILED",
                message,
                status_code=status_code,
                details=details,
            )

        onboarding = sync_admin_invites_step(organization, user=request.user)
        response_data = InvitationSerializer(result).data
        response_data["admin_invites_step_status"] = onboarding.steps.get(step_key="admin_invites").status
        return Response(response_data, status=status_code)


class OrganizationOnboardingAdminInviteRoleListView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrganizationRoleOptionSerializer

    @onboarding_admin_invite_roles_docs
    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)
        membership = get_active_membership(request.user, organization=organization)
        can_view = (
            is_platform_admin or
            bool(getattr(membership, "is_primary_admin", False)) or
            user_has_organization_role(request.user, organization, {TENANT_SUPER_ADMIN}) or
            user_has_organization_role(request.user, organization, {TENANT_UNIT_ADMIN}) or
            user_has_organization_role(request.user, organization, {TENANT_AUDIENCE_ADMIN})
        )
        if not can_view:
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to view onboarding admin invite roles.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        role_order = {
            TENANT_SUPER_ADMIN: 1,
            TENANT_UNIT_ADMIN: 2,
            TENANT_AUDIENCE_ADMIN: 3,
            "Read-Only Admin": 4,
            "Member": 5,
        }
        roles = list(
            OrganizationRole.objects.filter(organization=organization)
            .order_by("name", "id")
        )
        roles.sort(key=lambda role: (role_order.get(role.name, 999), role.name, role.id))

        return Response({
            "count": len(roles),
            "results": OrganizationRoleOptionSerializer(roles, many=True).data,
        })


class OrganizationOnboardingAdminInviteDetailView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = InvitationSerializer

    @onboarding_admin_invites_resend_docs
    def post(self, request, organization_id, invite_id):
        organization = require_tenant_context(
            request, allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request, organization=organization,
            action="Denied onboarding admin invite resend by platform admin",
            target_entity_type="invitation",
        )
        if platform_denied:
            return platform_denied
        invitation = Invitations.objects.filter(
            organization=organization, invite_id=invite_id,
        ).select_related('organization', 'invited_role', 'invited_unit', 'invited_audience').first()
        if invitation is None:
            raise PermissionDenied("Requested invitation is outside the resolved organization scope.")
        result, status_code = resend_invitation(invitation, request.user, request=request)
        if isinstance(result, dict):
            return error_response(
                'INVITATION_RESEND_FAILED', result['error'], status_code=status_code,
                details={k: v for k, v in result.items() if k != 'error'},
            )
        return Response(InvitationSerializer(result).data, status=status_code)

    @onboarding_admin_invites_delete_docs
    def delete(self, request, organization_id, invite_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action="Denied onboarding admin invite revoke by platform admin",
            target_entity_type="invitation",
        )
        if platform_denied:
            return platform_denied

        invitation = Invitations.objects.filter(
            organization=organization,
            invite_id=invite_id,
        ).select_related(
            "organization",
            "invited_by",
            "invited_role",
            "invited_unit",
            "invited_audience",
        ).first()
        if not invitation:
            raise PermissionDenied("Requested invitation is outside the resolved organization scope.")

        result, status_code = revoke_invitation(
            invitation,
            request.user,
            request=request,
        )
        if status_code >= 400:
            if "code" in result and "message" in result:
                return error_response(
                    result["code"],
                    result["message"],
                    status_code=status_code,
                    details={k: v for k, v in result.items() if k not in {"code", "message"}},
                )
            message = result.get("error") or result.get("message") or "Invitation could not be revoked."
            details = result if "error" not in result else {}
            return error_response(
                "INVITATION_REVOKE_FAILED",
                message,
                status_code=status_code,
                details=details,
            )

        onboarding = sync_admin_invites_step(organization, user=request.user)
        result["admin_invites_step_status"] = onboarding.steps.get(step_key="admin_invites").status
        return Response(result, status=status_code)


class OrganizationOnboardingAdminInviteSkipView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingAdminInviteSkipSerializer

    @onboarding_admin_invites_skip_docs
    def post(self, request, organization_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action="Denied admin invites onboarding skip by platform admin",
            target_entity_type="organization_onboarding_step",
            target_display="admin_invites",
        )
        if platform_denied:
            return platform_denied
        if not user_can_update_onboarding(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied admin invites onboarding skip",
                action_category="onboarding",
                target_entity_type="organization_onboarding_step",
                target_display="admin_invites",
                result="denied",
                reason="Insufficient tenant onboarding permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to skip onboarding admin invites.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        serializer = OnboardingAdminInviteSkipSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        onboarding = skip_step(
            organization,
            "admin_invites",
            request.user,
            reason=serializer.validated_data.get("reason"),
            request=request,
        )
        return Response(OrganizationOnboardingSerializer(onboarding).data)


class OrganizationOnboardingStepActionView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingStepMutationSerializer

    action_name = None

    def post(self, request, organization_id, step_key):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action=f"Denied onboarding {self.action_name} for step '{step_key}' by platform admin",
            target_entity_type="organization_onboarding_step",
            target_display=step_key,
        )
        if platform_denied:
            return platform_denied

        if not user_can_update_onboarding(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action=f"Denied onboarding {self.action_name} for step '{step_key}'",
                action_category="onboarding",
                target_entity_type="organization_onboarding_step",
                target_display=step_key,
                result="denied",
                reason="Insufficient tenant onboarding permission",
                request=request,
                metadata={"step_key": step_key, "action": self.action_name},
            )
            return error_response(
                "ACCESS_DENIED",
                f"You do not have permission to {self.action_name} onboarding step '{step_key}'.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        serializer = OnboardingStepMutationSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)

        if self.action_name == "activate":
            onboarding = mark_step_active(organization, step_key, request.user, request=request)
        elif self.action_name == "complete":
            onboarding = complete_step(
                organization,
                step_key,
                request.user,
                metadata=serializer.validated_data.get("metadata"),
                request=request,
            )
        elif self.action_name == "skip":
            onboarding = skip_step(
                organization,
                step_key,
                request.user,
                reason=serializer.validated_data.get("reason"),
                request=request,
            )
        else:
            return error_response(
                "UNSUPPORTED_ONBOARDING_ACTION",
                "Unsupported onboarding action.",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={"action": self.action_name, "step_key": step_key},
            )

        return Response(OrganizationOnboardingSerializer(onboarding).data)


class OrganizationOnboardingActivateStepView(OrganizationOnboardingStepActionView):
    action_name = "activate"

    @onboarding_activate_step_docs
    def post(self, request, organization_id, step_key):
        return super().post(request, organization_id, step_key)


class OrganizationOnboardingCompleteStepView(OrganizationOnboardingStepActionView):
    action_name = "complete"

    @onboarding_complete_step_docs
    def post(self, request, organization_id, step_key):
        return super().post(request, organization_id, step_key)


class OrganizationOnboardingSkipStepView(OrganizationOnboardingStepActionView):
    action_name = "skip"

    @onboarding_skip_step_docs
    def post(self, request, organization_id, step_key):
        return super().post(request, organization_id, step_key)


class OrganizationOnboardingLaunchChecklistView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingStepMutationSerializer

    @onboarding_launch_checklist_docs
    def get(self, request, organization_id):
        is_platform_admin = user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})
        organization = require_tenant_context(request, allow_platform=is_platform_admin)
        membership = get_active_membership(request.user, organization=organization)
        if not is_platform_admin and membership is None:
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to view the onboarding launch checklist.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return Response(get_onboarding_launch_checklist(organization))


class OrganizationOnboardingLaunchView(StandardizedErrorAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OnboardingStepMutationSerializer

    @onboarding_launch_docs
    def post(self, request, organization_id):
        organization = require_tenant_context(
            request,
            allow_platform=user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}),
        )
        platform_denied = _platform_mutation_denied_response(
            request=request,
            organization=organization,
            action="Denied organization launch by platform admin",
            target_entity_type="organization_onboarding",
        )
        if platform_denied:
            return platform_denied

        if not user_can_update_onboarding(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied organization launch",
                action_category="onboarding",
                target_entity_type="organization_onboarding",
                target_entity_id=organization.organization_id,
                target_display=organization.name,
                result="denied",
                reason="Insufficient tenant onboarding permission",
                request=request,
            )
            return error_response(
                "ACCESS_DENIED",
                "You do not have permission to launch this organization.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        checklist = get_onboarding_launch_checklist(organization)
        if checklist["blocking_issues"]:
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Launch blocked due to unmet onboarding checklist",
                action_category="onboarding",
                target_entity_type="organization_onboarding",
                target_entity_id=organization.organization_id,
                target_display=organization.name,
                result="failed",
                reason="Onboarding launch checklist contains blocking issues",
                request=request,
                metadata={"blocking_issues": checklist["blocking_issues"]},
            )
            return error_response(
                "ONBOARDING_LAUNCH_BLOCKED",
                "Organization cannot be launched until all required onboarding conditions are met.",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={
                    "blocking_issues": checklist["blocking_issues"],
                    "warnings": checklist["warnings"],
                },
                extra={
                    "blocking_issues": checklist["blocking_issues"],
                    "warnings": checklist["warnings"],
                },
            )

        result, created = launch_organization(organization, request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

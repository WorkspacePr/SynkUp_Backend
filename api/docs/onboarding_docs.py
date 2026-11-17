"""
Onboarding API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import serializers

from api.serializers import (
    AudienceMemberSerializer,
    InvitationSerializer,
    OnboardingAdminInviteSerializer,
    OnboardingAudienceMembersAddSerializer,
    OnboardingAudienceMembersImportSerializer,
    OnboardingAudienceSetupSerializer,
    OnboardingStepMutationSerializer,
    OnboardingUnitSetupSerializer,
    OrganizationOnboardingReviewSerializer,
    OrganizationOnboardingSerializer,
    OrganizationRoleOptionSerializer,
    OrganizationProfileOnboardingSerializer,
)


class OnboardingUnitListResponse(serializers.Serializer):
    count = serializers.IntegerField()
    unit_setup_completed = serializers.BooleanField()
    results = OnboardingUnitSetupSerializer(many=True)


class OnboardingAudienceListResponse(serializers.Serializer):
    count = serializers.IntegerField()
    audience_setup_completed = serializers.BooleanField()
    results = OnboardingAudienceSetupSerializer(many=True)


class OnboardingAudienceMembersListResponse(serializers.Serializer):
    count = serializers.IntegerField()
    results = AudienceMemberSerializer(many=True)


class OnboardingAudienceMembersMutationResponse(serializers.Serializer):
    created_users = serializers.IntegerField()
    added_memberships = serializers.IntegerField()
    added_to_audience = serializers.IntegerField()
    reactivated_audience_members = serializers.IntegerField()
    skipped_duplicates = serializers.IntegerField()
    errors = serializers.ListField(child=serializers.JSONField())
    results = serializers.ListField(child=serializers.JSONField())


class OnboardingAdminInviteListResponse(serializers.Serializer):
    count = serializers.IntegerField()
    pending_count = serializers.IntegerField()
    accepted_count = serializers.IntegerField()
    revoked_count = serializers.IntegerField()
    expired_count = serializers.IntegerField()
    admin_invites_step_status = serializers.CharField()
    results = InvitationSerializer(many=True)


class OnboardingIssueSerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    step_key = serializers.CharField()
    severity = serializers.CharField(required=False)


class OnboardingLaunchChecklistResponse(serializers.Serializer):
    organization_id = serializers.IntegerField()
    organization_name = serializers.CharField()
    organization_profile = serializers.JSONField()
    primary_admin = serializers.JSONField()
    plan_selection = serializers.JSONField()
    review_details = serializers.JSONField()
    unit_setup = serializers.JSONField()
    admin_invites = serializers.JSONField()
    audience_setup = serializers.JSONField()
    launch = serializers.JSONField()
    blocking_issues = OnboardingIssueSerializer(many=True)
    warnings = OnboardingIssueSerializer(many=True)
    can_launch = serializers.BooleanField()
    subscription_status = serializers.CharField(allow_null=True)
    plan_name = serializers.CharField(allow_null=True)
    unit_count = serializers.IntegerField()
    audience_count = serializers.IntegerField()
    active_admin_count = serializers.IntegerField()
    pending_invite_count = serializers.IntegerField()
    onboarding_status = serializers.CharField()
    launch_completed_at = serializers.DateTimeField(allow_null=True)
    onboarding_completed_at = serializers.DateTimeField(allow_null=True)


class OnboardingLaunchResponse(serializers.Serializer):
    message = serializers.CharField()
    already_launched = serializers.BooleanField()
    launch_summary = OnboardingLaunchChecklistResponse()
    completed_by = serializers.CharField(allow_null=True, required=False)
    completed_at = serializers.DateTimeField(allow_null=True, required=False)


class DeleteSuccessResponse(serializers.Serializer):
    detail = serializers.CharField(required=False)


class OnboardingAdminInviteDeleteResponse(serializers.Serializer):
    message = serializers.CharField()
    invite_id = serializers.IntegerField(required=False)
    status = serializers.CharField(required=False)
    admin_invites_step_status = serializers.CharField(required=False)


class OnboardingAdminInviteRoleListResponse(serializers.Serializer):
    count = serializers.IntegerField()
    results = OrganizationRoleOptionSerializer(many=True)


onboarding_detail_docs = extend_schema(
    tags=["Onboarding"],
    summary="Get organization onboarding status",
    description="Returns the organization's onboarding record, including the current step, overall status, and step-by-step progress.",
    responses={200: OrganizationOnboardingSerializer},
    examples=[
        OpenApiExample(
            "Onboarding Status Response",
            response_only=True,
            value={
                "id": 12,
                "organization": 45,
                "organization_name": "Acme School",
                "status": "in_progress",
                "current_step": "review_details",
                "started_by": 88,
                "started_by_email": "owner@acme.example",
                "completed_by": None,
                "completed_by_email": None,
                "started_at": "2026-06-23T08:15:00Z",
                "completed_at": None,
                "abandoned_at": None,
                "metadata": {},
                "created_at": "2026-06-23T08:15:00Z",
                "updated_at": "2026-06-23T08:25:00Z",
                "steps": [
                    {
                        "id": 101,
                        "onboarding": 12,
                        "organization": 45,
                        "step_key": "organization_profile",
                        "status": "completed",
                        "order": 1,
                        "required": True,
                        "completed_by": 88,
                        "completed_by_email": "owner@acme.example",
                        "completed_at": "2026-06-23T08:16:00Z",
                        "skipped_by": None,
                        "skipped_by_email": None,
                        "skipped_at": None,
                        "blocked_reason": None,
                        "metadata": {},
                        "created_at": "2026-06-23T08:15:00Z",
                        "updated_at": "2026-06-23T08:16:00Z"
                    },
                    {
                        "id": 104,
                        "onboarding": 12,
                        "organization": 45,
                        "step_key": "review_details",
                        "status": "active",
                        "order": 4,
                        "required": True,
                        "completed_by": None,
                        "completed_by_email": None,
                        "completed_at": None,
                        "skipped_by": None,
                        "skipped_by_email": None,
                        "skipped_at": None,
                        "blocked_reason": None,
                        "metadata": {},
                        "created_at": "2026-06-23T08:15:00Z",
                        "updated_at": "2026-06-23T08:25:00Z"
                    }
                ]
            },
        )
    ],
)


onboarding_profile_get_docs = extend_schema(
    tags=["Onboarding"],
    summary="Get onboarding organization profile",
    description="Returns the organization profile payload currently being edited during onboarding.",
    responses={200: OrganizationProfileOnboardingSerializer},
)


onboarding_profile_patch_docs = extend_schema(
    tags=["Onboarding"],
    summary="Update onboarding organization profile",
    description="Updates the onboarding organization profile fields and returns the saved profile state.",
    request=OrganizationProfileOnboardingSerializer,
    responses={
        200: OrganizationProfileOnboardingSerializer,
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_review_docs = extend_schema(
    tags=["Onboarding"],
    summary="Get onboarding review payload",
    description=(
        "Returns the review wrapper consumed by onboarding review screens, "
        "including organization details, summary counts, blocking issues, and "
        "the nested onboarding state."
    ),
    responses={200: OrganizationOnboardingReviewSerializer},
    examples=[
        OpenApiExample(
            "Onboarding Review Response",
            response_only=True,
            value={
                "organization": {
                    "organization_id": 45,
                    "name": "Acme School",
                    "organization_type": "School",
                    "industry_sector": "Education",
                    "official_email": "hello@acme.example",
                    "country": "Nigeria",
                    "city": "Lagos",
                    "subdomain": "acme-school",
                    "slug": "acme-school",
                    "logo": None,
                    "timezone": "Africa/Lagos",
                    "phone": "+2348000000000",
                    "address": "12 Marina Road",
                    "status": "trial",
                    "created_at": "2026-06-23T08:15:00Z",
                    "updated_at": "2026-06-23T08:25:00Z"
                },
                "primary_admin": {
                    "user_id": 88,
                    "email": "owner@acme.example",
                    "first_name": "Ada",
                    "last_name": "Okafor",
                    "membership_type": "owner",
                    "joined_at": "2026-06-23T08:15:00Z",
                    "accepted_at": "2026-06-23T08:15:00Z"
                },
                "subscription": {
                    "plan": "Growth",
                    "status": "trialing",
                    "trial_ends_at": "2026-07-07T00:00:00Z",
                    "next_billing_date": None
                },
                "onboarding": {
                    "id": 12,
                    "organization": 45,
                    "organization_name": "Acme School",
                    "status": "in_progress",
                    "current_step": "review_details",
                    "started_by": 88,
                    "started_by_email": "owner@acme.example",
                    "completed_by": None,
                    "completed_by_email": None,
                    "started_at": "2026-06-23T08:15:00Z",
                    "completed_at": None,
                    "abandoned_at": None,
                    "metadata": {},
                    "created_at": "2026-06-23T08:15:00Z",
                    "updated_at": "2026-06-23T08:25:00Z",
                    "steps": []
                },
                "unit_count": 1,
                "audience_count": 2,
                "invited_admin_count": 1,
                "pending_admin_invite_count": 1,
                "accepted_admin_invite_count": 0,
                "revoked_admin_invite_count": 0,
                "admin_invites_skipped": False,
                "blocking_issues": [
                    {
                        "code": "review_details_required_incomplete",
                        "message": "Required onboarding step 'review_details' is incomplete.",
                        "step_key": "review_details"
                    }
                ],
                "can_launch": False
            },
        )
    ],
)


onboarding_units_docs = extend_schema(
    tags=["Onboarding"],
    summary="List onboarding units",
    description="Returns the onboarding units wrapper with completion state and results.",
    responses={200: OnboardingUnitListResponse},
    examples=[
        OpenApiExample(
            "Onboarding Units Response",
            response_only=True,
            value={
                "count": 1,
                "unit_setup_completed": True,
                "results": [
                    {
                        "unit_id": 7,
                        "organization": 45,
                        "name": "HQ",
                        "type": "Campus",
                        "description": "",
                        "location": "12 Marina Road",
                        "city": "Lagos",
                        "state_region": "Lagos",
                        "country": "Nigeria",
                        "is_active": True,
                        "is_archived": False,
                        "created_by": 88,
                        "updated_by": 88,
                        "created_at": "2026-06-23T08:20:00Z",
                        "updated_at": "2026-06-23T08:20:00Z"
                    }
                ]
            },
        )
    ],
)


onboarding_units_create_docs = extend_schema(
    tags=["Onboarding"],
    summary="Create onboarding unit",
    description="Creates a new organizational unit during onboarding and returns the saved unit record.",
    request=OnboardingUnitSetupSerializer,
    responses={
        201: OnboardingUnitSetupSerializer,
        400: OpenApiResponse(description="Validation failed or plan limits blocked the action"),
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_unit_update_docs = extend_schema(
    tags=["Onboarding"],
    summary="Update onboarding unit",
    description="Updates an existing onboarding unit within the resolved tenant scope.",
    request=OnboardingUnitSetupSerializer,
    responses={
        200: OnboardingUnitSetupSerializer,
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Unit not found in resolved tenant scope"),
    },
)


onboarding_unit_delete_docs = extend_schema(
    tags=["Onboarding"],
    summary="Archive onboarding unit",
    description="Archives an onboarding unit instead of permanently deleting it, subject to launch readiness rules.",
    responses={
        204: OpenApiResponse(description="Unit archived"),
        400: OpenApiResponse(description="Cannot archive the last active unit before launch"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Unit not found in resolved tenant scope"),
    },
)


onboarding_audiences_docs = extend_schema(
    tags=["Onboarding"],
    summary="List onboarding audiences",
    description="Returns the onboarding audiences wrapper with completion state and results.",
    responses={200: OnboardingAudienceListResponse},
    examples=[
        OpenApiExample(
            "Onboarding Audiences Response",
            response_only=True,
            value={
                "count": 1,
                "audience_setup_completed": True,
                "results": [
                    {
                        "audience_id": 11,
                        "organization": 45,
                        "name": "JSS 1",
                        "audience_type": "class",
                        "unit": 7,
                        "description": "Junior secondary students",
                        "expected_member_count": 120,
                        "metadata": {},
                        "is_active": True,
                        "is_archived": False,
                        "created_at": "2026-06-23T08:22:00Z",
                        "updated_at": "2026-06-23T08:22:00Z"
                    }
                ]
            },
        )
    ],
)


onboarding_audiences_create_docs = extend_schema(
    tags=["Onboarding"],
    summary="Create onboarding audience",
    description=(
        "Creates a new audience record during onboarding and returns the saved audience payload. "
        "audience_type must be an active item returned by GET /api/reference-data/audience_type/. "
        "Seeded codes are class, department, team, service_group, event_group, cohort, unit_group, and other."
    ),
    request=OnboardingAudienceSetupSerializer,
    responses={
        201: OnboardingAudienceSetupSerializer,
        400: OpenApiResponse(description="Validation failed or plan/module enforcement blocked the action"),
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_audience_update_docs = extend_schema(
    tags=["Onboarding"],
    summary="Update onboarding audience",
    description=(
        "Updates an existing onboarding audience within the resolved tenant scope. "
        "audience_type must be an active item returned by GET /api/reference-data/audience_type/."
    ),
    request=OnboardingAudienceSetupSerializer,
    responses={
        200: OnboardingAudienceSetupSerializer,
        400: OpenApiResponse(description="Validation failed, including an invalid or inactive audience_type"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Audience not found in resolved tenant scope"),
    },
)


onboarding_audience_delete_docs = extend_schema(
    tags=["Onboarding"],
    summary="Archive onboarding audience",
    description="Archives an onboarding audience instead of permanently deleting it, subject to launch readiness rules.",
    responses={
        204: OpenApiResponse(description="Audience archived"),
        400: OpenApiResponse(description="Cannot archive the last active audience before launch"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Audience not found in resolved tenant scope"),
    },
)


onboarding_audience_members_docs = extend_schema(
    tags=["Onboarding"],
    summary="List onboarding audience members",
    responses={200: OnboardingAudienceMembersListResponse},
)


onboarding_audience_members_create_docs = extend_schema(
    tags=["Onboarding"],
    summary="Add onboarding audience members manually",
    request=OnboardingAudienceMembersAddSerializer,
    responses={
        200: OnboardingAudienceMembersMutationResponse,
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_audience_members_import_docs = extend_schema(
    tags=["Onboarding"],
    summary="Import onboarding audience members from CSV or XLSX",
    request=OnboardingAudienceMembersImportSerializer,
    responses={
        200: OnboardingAudienceMembersMutationResponse,
        400: OpenApiResponse(description="Invalid file or validation failed"),
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_admin_invites_docs = extend_schema(
    tags=["Onboarding"],
    summary="List onboarding admin invites",
    description=(
        "Returns the onboarding admin invites wrapper with aggregate counts and "
        "the current step status."
    ),
    responses={200: OnboardingAdminInviteListResponse},
    examples=[
        OpenApiExample(
            "Onboarding Admin Invites Response",
            response_only=True,
            value={
                "count": 1,
                "pending_count": 1,
                "accepted_count": 0,
                "revoked_count": 0,
                "expired_count": 0,
                "admin_invites_step_status": "active",
                "results": [
                    {
                        "invite_id": 19,
                        "organization": 45,
                        "organization_name": "Acme School",
                        "invited_email": "admin2@acme.example",
                        "invited_by": 88,
                        "invited_by_username": "ada.owner",
                        "invited_role": 5,
                        "invited_role_name": "Super Admin",
                        "invited_unit": None,
                        "invited_unit_name": None,
                        "invited_audience": None,
                        "invited_audience_name": None,
                        "message": "Join the onboarding team.",
                        "status": "pending",
                        "token": "redacted-token",
                        "expires_at": "2026-06-30T08:30:00Z",
                        "accepted_at": None,
                        "declined_at": None,
                        "revoked_at": None,
                        "revoked_by": None,
                        "created_at": "2026-06-23T08:30:00Z",
                        "updated_at": "2026-06-23T08:30:00Z"
                    }
                ]
            },
        )
    ],
)


onboarding_admin_invite_roles_docs = extend_schema(
    tags=["Onboarding"],
    summary="List onboarding admin invite roles",
    description="Returns tenant-scoped organization roles for mapping onboarding invite role names to role IDs.",
    responses={200: OnboardingAdminInviteRoleListResponse},
    examples=[
        OpenApiExample(
            "Onboarding Admin Invite Roles Response",
            response_only=True,
            value={
                "count": 5,
                "results": [
                    {"role_id": 12, "name": "Super Admin"},
                    {"role_id": 13, "name": "Unit Admin"},
                    {"role_id": 14, "name": "Audience Admin"},
                    {"role_id": 15, "name": "Read-Only Admin"},
                    {"role_id": 16, "name": "Member"},
                ],
            },
        )
    ],
)


onboarding_admin_invites_create_docs = extend_schema(
    tags=["Onboarding"],
    summary="Create onboarding admin invite",
    description="Creates a new admin invite for onboarding collaboration and returns the created invitation payload.",
    request=OnboardingAdminInviteSerializer,
    responses={
        201: InvitationSerializer,
        400: OpenApiResponse(description="Validation failed, scope blocked, or plan limits blocked the action"),
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_admin_invites_delete_docs = extend_schema(
    tags=["Onboarding"],
    summary="Revoke onboarding admin invite",
    description="Revokes a pending onboarding admin invitation when the invite is still eligible for cancellation.",
    responses={
        200: OnboardingAdminInviteDeleteResponse,
        400: OpenApiResponse(description="Invite cannot be revoked"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Invite not found in resolved tenant scope"),
    },
)


onboarding_admin_invites_skip_docs = extend_schema(
    tags=["Onboarding"],
    summary="Skip onboarding admin invites step",
    description="Marks the admin invites step as skipped and returns the updated onboarding state.",
    request=OnboardingStepMutationSerializer,
    responses={
        200: OrganizationOnboardingSerializer,
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_activate_step_docs = extend_schema(
    tags=["Onboarding"],
    summary="Activate an onboarding step",
    description="Sets the supplied onboarding step as active when the workflow transition is allowed.",
    request=OnboardingStepMutationSerializer,
    responses={
        200: OrganizationOnboardingSerializer,
        400: OpenApiResponse(description="Invalid step transition"),
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_complete_step_docs = extend_schema(
    tags=["Onboarding"],
    summary="Complete an onboarding step",
    description=(
        "Marks the supplied onboarding step as completed and returns the full "
        "onboarding wrapper response. For review completion flows, use "
        "`step_key=review_details` on this endpoint."
    ),
    request=OnboardingStepMutationSerializer,
    responses={
        200: OrganizationOnboardingSerializer,
        400: OpenApiResponse(description="Invalid step transition"),
        403: OpenApiResponse(description="Access denied"),
    },
    examples=[
        OpenApiExample(
            "Review Details Completion Request",
            request_only=True,
            value={
                "metadata": {
                    "checked": True,
                    "source": "review_screen"
                }
            },
        ),
        OpenApiExample(
            "Review Details Completion Response",
            response_only=True,
            value={
                "id": 12,
                "organization": 45,
                "organization_name": "Acme School",
                "status": "in_progress",
                "current_step": "unit_setup",
                "started_by": 88,
                "started_by_email": "owner@acme.example",
                "completed_by": None,
                "completed_by_email": None,
                "started_at": "2026-06-23T08:15:00Z",
                "completed_at": None,
                "abandoned_at": None,
                "metadata": {},
                "created_at": "2026-06-23T08:15:00Z",
                "updated_at": "2026-06-23T08:27:00Z",
                "steps": [
                    {
                        "id": 104,
                        "onboarding": 12,
                        "organization": 45,
                        "step_key": "review_details",
                        "status": "completed",
                        "order": 4,
                        "required": True,
                        "completed_by": 88,
                        "completed_by_email": "owner@acme.example",
                        "completed_at": "2026-06-23T08:27:00Z",
                        "skipped_by": None,
                        "skipped_by_email": None,
                        "skipped_at": None,
                        "blocked_reason": None,
                        "metadata": {
                            "checked": True,
                            "source": "review_screen"
                        },
                        "created_at": "2026-06-23T08:15:00Z",
                        "updated_at": "2026-06-23T08:27:00Z"
                    },
                    {
                        "id": 105,
                        "onboarding": 12,
                        "organization": 45,
                        "step_key": "unit_setup",
                        "status": "active",
                        "order": 5,
                        "required": True,
                        "completed_by": None,
                        "completed_by_email": None,
                        "completed_at": None,
                        "skipped_by": None,
                        "skipped_by_email": None,
                        "skipped_at": None,
                        "blocked_reason": None,
                        "metadata": {},
                        "created_at": "2026-06-23T08:15:00Z",
                        "updated_at": "2026-06-23T08:27:00Z"
                    }
                ]
            },
        )
    ],
)


onboarding_skip_step_docs = extend_schema(
    tags=["Onboarding"],
    summary="Skip an onboarding step",
    description="Skips the supplied onboarding step when that step is optional and the transition is allowed.",
    request=OnboardingStepMutationSerializer,
    responses={
        200: OrganizationOnboardingSerializer,
        400: OpenApiResponse(description="Required steps cannot be skipped"),
        403: OpenApiResponse(description="Access denied"),
    },
)


onboarding_launch_checklist_docs = extend_schema(
    tags=["Onboarding"],
    summary="Get onboarding launch checklist",
    description="Returns the launch readiness checklist, including blocking issues, warnings, counts, and launch eligibility.",
    responses={200: OnboardingLaunchChecklistResponse},
)


onboarding_launch_docs = extend_schema(
    tags=["Onboarding"],
    summary="Launch organization onboarding",
    description="Attempts to complete the onboarding flow and launch the organization when checklist requirements are satisfied.",
    responses={
        200: OnboardingLaunchResponse,
        400: OpenApiResponse(description="Launch is blocked by checklist issues"),
        403: OpenApiResponse(description="Access denied"),
    },
)

"""Tenant Audience API documentation for drf-spectacular."""
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers


AUDIENCE_TAG = "Tenant - Audiences"


class AudienceUserSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    email = serializers.EmailField()
    status = serializers.CharField(allow_null=True)


class AudienceUnitSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class AudienceActionAvailabilitySerializer(serializers.Serializer):
    view = serializers.BooleanField()
    edit = serializers.BooleanField()
    archive = serializers.BooleanField()
    reactivate = serializers.BooleanField()


class AudienceListItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    identifier = serializers.CharField(allow_null=True)
    unit = AudienceUnitSummarySerializer()
    type = serializers.CharField()
    typeLabel = serializers.CharField()
    status = serializers.ChoiceField(choices=("active", "inactive", "archived"))
    assignedAdmins = AudienceUserSummarySerializer(many=True)
    assignedAdmin = AudienceUserSummarySerializer(allow_null=True)
    memberCount = serializers.IntegerField()
    pendingCount = serializers.IntegerField()
    createdAt = serializers.DateTimeField()
    updatedAt = serializers.DateTimeField()
    availableActions = AudienceActionAvailabilitySerializer()


class AudienceDetailSerializer(AudienceListItemSerializer):
    description = serializers.CharField(allow_null=True)
    expectedMemberCount = serializers.IntegerField(allow_null=True)
    metadata = serializers.JSONField()
    activity = serializers.ListField(child=serializers.JSONField())


class AudienceWriteSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=255)
    unit_id = serializers.IntegerField(required=False, min_value=1)
    identifier = serializers.CharField(required=False, allow_blank=True, max_length=100)
    type = serializers.ChoiceField(required=False, choices=("class", "department", "service", "team"))
    audience_type = serializers.ChoiceField(required=False, choices=("class", "department", "service", "team"))
    description = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(required=False, choices=("active", "inactive", "archived"))
    assigned_admin_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False)


class AudienceMemberMutationSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(required=False, min_value=1)
    user_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False)


class AudienceMemberItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    user = AudienceUserSummarySerializer()
    status = serializers.ChoiceField(choices=("active", "removed"))
    joinedAt = serializers.DateTimeField()


class AudiencePaginationSerializer(serializers.Serializer):
    page = serializers.IntegerField()
    pageSize = serializers.IntegerField()
    total = serializers.IntegerField()
    totalPages = serializers.IntegerField()
    hasNext = serializers.BooleanField()
    hasPrevious = serializers.BooleanField()


class AudienceListResponseSerializer(serializers.Serializer):
    data = AudienceListItemSerializer(many=True)
    meta = serializers.JSONField()


class AudienceDetailResponseSerializer(serializers.Serializer):
    data = AudienceDetailSerializer()


class AudienceOverviewResponseSerializer(serializers.Serializer):
    data = serializers.DictField(child=serializers.IntegerField())


class AudienceMembersResponseSerializer(serializers.Serializer):
    data = AudienceMemberItemSerializer(many=True)
    meta = serializers.JSONField()


list_audiences_docs = extend_schema(
    tags=[AUDIENCE_TAG], summary="List audiences",
    description=("Returns the paginated Audience screen list. Super Admin results cover the resolved "
                 "tenant and may filter by unit or Audience Admin; Unit Admin results are locked to "
                 "assigned Unit Admin scopes server-side."),
    parameters=[
        OpenApiParameter("q", str, description="Search name, identifier, or assigned admin"),
        OpenApiParameter("type", str, description="Audience type"),
        OpenApiParameter("status", str, description="active, inactive, or archived"),
        OpenApiParameter("unit_id", int, description="Super Admin-only unit filter"),
        OpenApiParameter("admin_id", int, description="Super Admin-only Audience Admin filter"),
        OpenApiParameter("sort", str, description="name, identifier, createdAt, members, or status"),
        OpenApiParameter("page", int), OpenApiParameter("page_size", int),
    ], responses={200: AudienceListResponseSerializer},
)

create_audience_docs = extend_schema(
    tags=[AUDIENCE_TAG], summary="Create audience",
    description="Creates an audience in an allowed unit and atomically applies its initial Audience Admin assignments.",
    request=AudienceWriteSerializer,
    responses={201: AudienceDetailResponseSerializer, 400: OpenApiResponse(description="Validation error"), 403: OpenApiResponse(description="Access denied")},
)

retrieve_audience_docs = extend_schema(tags=[AUDIENCE_TAG], summary="Retrieve audience details", responses={200: AudienceDetailResponseSerializer, 404: OpenApiResponse(description="Audience is outside the caller scope or does not exist")})

update_audience_docs = extend_schema(
    tags=[AUDIENCE_TAG], summary="Update audience or lifecycle status",
    description="Archived audiences only accept an explicit reactivation to active status; all other mutations are denied.",
    request=AudienceWriteSerializer,
    responses={200: AudienceDetailResponseSerializer, 400: OpenApiResponse(description="Validation error"), 403: OpenApiResponse(description="Access denied")},
)

overview_audiences_docs = extend_schema(tags=[AUDIENCE_TAG], summary="Get audience overview metrics", responses={200: AudienceOverviewResponseSerializer})

list_audience_admins_docs = extend_schema(tags=[AUDIENCE_TAG], summary="List assigned Audience Admins", responses={200: serializers.Serializer})
add_audience_admins_docs = extend_schema(tags=[AUDIENCE_TAG], summary="Assign Audience Admins", request=AudienceMemberMutationSerializer, responses={200: serializers.Serializer, 400: OpenApiResponse(description="Duplicate or invalid assignment")})
remove_audience_admins_docs = extend_schema(tags=[AUDIENCE_TAG], summary="Remove Audience Admins", request=AudienceMemberMutationSerializer, responses={200: serializers.Serializer, 400: OpenApiResponse(description="Cannot remove the last required admin")})
list_audience_members_docs = extend_schema(tags=[AUDIENCE_TAG], summary="List audience members", parameters=[OpenApiParameter("q", str), OpenApiParameter("status", str), OpenApiParameter("page", int), OpenApiParameter("page_size", int)], responses={200: AudienceMembersResponseSerializer})
add_audience_members_docs = extend_schema(tags=[AUDIENCE_TAG], summary="Add audience members", request=AudienceMemberMutationSerializer, responses={204: OpenApiResponse(description="Members added"), 400: OpenApiResponse(description="Duplicate, inactive, or wrong-unit user")})
remove_audience_members_docs = extend_schema(tags=[AUDIENCE_TAG], summary="Remove audience members", request=AudienceMemberMutationSerializer, responses={204: OpenApiResponse(description="Members soft-removed")})

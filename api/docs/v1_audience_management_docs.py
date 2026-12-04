"""OpenAPI contract for production tenant audience management."""

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers

from api.audience_management_serializers import (
    AudienceCreateRequestSerializer,
    AudienceUpdateRequestSerializer,
    AudienceUserIdsRequestSerializer,
)


TAG = 'Tenant - Audiences v1'


class UnitSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class AudienceUserSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    full_name = serializers.CharField()
    email = serializers.EmailField(allow_null=True)
    matric_or_staff_id = serializers.CharField(allow_null=True, required=False)


class AvailableActionsSerializer(serializers.Serializer):
    can_edit = serializers.BooleanField()
    can_archive = serializers.BooleanField()
    can_manage_members = serializers.BooleanField()
    can_manage_admins = serializers.BooleanField()


class AudienceDetailSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    audience_type = serializers.CharField()
    description = serializers.CharField()
    status = serializers.ChoiceField(choices=('active', 'inactive', 'archived'))
    unit = UnitSummarySerializer()
    member_count = serializers.IntegerField()
    expected_member_count = serializers.IntegerField(allow_null=True)
    admins = AudienceUserSerializer(many=True)
    available_actions = AvailableActionsSerializer()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class AssignmentResultSerializer(serializers.Serializer):
    assigned = serializers.ListField(child=serializers.IntegerField())
    already_assigned = serializers.ListField(child=serializers.IntegerField())
    rejected = serializers.ListField(child=serializers.JSONField())


class PaginatedAudienceSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = AudienceDetailSerializer(many=True)


class PaginatedUsersSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = AudienceUserSerializer(many=True)


class EligibleUserSerializer(AudienceUserSerializer):
    unit = UnitSummarySerializer()
    role = serializers.CharField()
    status = serializers.CharField()
    audiences = serializers.ListField(child=serializers.JSONField())


class PaginatedEligibleUsersSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = EligibleUserSerializer(many=True)


list_v1_audiences_docs = extend_schema(
    tags=[TAG], summary='List production tenant audiences',
    description=('Tenant-scoped list. Super Admins see the organization, Unit Admins see assigned units, '
                 'and Audience Admins see only explicitly assigned audiences.'),
    parameters=[
        OpenApiParameter('search', str), OpenApiParameter('unit_id', int),
        OpenApiParameter('status', str, enum=('active', 'inactive', 'archived')),
        OpenApiParameter('page', int), OpenApiParameter('page_size', int),
    ], responses={200: PaginatedAudienceSerializer, 400: OpenApiResponse(description='Invalid filter'),
                  403: OpenApiResponse(description='Scope denied')},
)

create_v1_audience_docs = extend_schema(
    tags=[TAG], summary='Create an audience with initial assignments',
    description=('Creates the audience, existing-user member links, and audience-scoped admin roles in one '
                 'transaction. No user or invitation is created. All users must be active members of the selected unit.'),
    request=AudienceCreateRequestSerializer,
    responses={201: AudienceDetailSerializer, 400: OpenApiResponse(description='Field or per-user validation error'),
               403: OpenApiResponse(description='Unit scope denied')},
)

retrieve_v1_audience_docs = extend_schema(
    tags=[TAG], summary='Retrieve audience management details',
    responses={200: AudienceDetailSerializer, 404: OpenApiResponse(description='Outside tenant or role scope')},
)

update_v1_audience_docs = extend_schema(
    tags=[TAG], summary='Update an audience', request=AudienceUpdateRequestSerializer,
    responses={200: AudienceDetailSerializer, 400: OpenApiResponse(description='Validation error'),
               403: OpenApiResponse(description='Mutation denied'), 404: OpenApiResponse(description='Not found'),
               409: OpenApiResponse(description='Archived audience conflict')},
)

list_audience_members_docs = extend_schema(
    methods=['GET'], tags=[TAG], summary='List audience members',
    parameters=[OpenApiParameter('search', str), OpenApiParameter('page', int), OpenApiParameter('page_size', int)],
    responses={200: PaginatedUsersSerializer, 404: OpenApiResponse(description='Audience outside scope')},
)
add_audience_members_docs = extend_schema(
    methods=['POST'], tags=[TAG], summary='Assign existing users as audience members',
    request=AudienceUserIdsRequestSerializer, responses={200: AssignmentResultSerializer,
    400: OpenApiResponse(description='Per-user validation errors'), 403: OpenApiResponse(description='Permission denied'),
    409: OpenApiResponse(description='Archived audience conflict')},
)
delete_audience_member_docs = extend_schema(
    tags=[TAG], summary='Remove one audience member scope',
    responses={204: None, 403: OpenApiResponse(description='Permission denied'),
               404: OpenApiResponse(description='Member or audience not found'),
               409: OpenApiResponse(description='Archived audience conflict')},
)

list_audience_admins_docs = extend_schema(
    methods=['GET'], tags=[TAG], summary='List audience-scoped administrators',
    parameters=[OpenApiParameter('page', int), OpenApiParameter('page_size', int)],
    responses={200: PaginatedUsersSerializer},
)
add_audience_admins_docs = extend_schema(
    methods=['POST'], tags=[TAG], summary='Assign existing users as audience-scoped administrators',
    description='Creates only an audience-scoped role assignment; broader and unrelated roles are preserved.',
    request=AudienceUserIdsRequestSerializer, responses={200: AssignmentResultSerializer,
    400: OpenApiResponse(description='Per-user validation errors'), 403: OpenApiResponse(description='Permission denied'),
    409: OpenApiResponse(description='Archived audience conflict')},
)
delete_audience_admin_docs = extend_schema(
    tags=[TAG], summary='Remove one audience-scoped administrator assignment',
    description='Other audience assignments and broader Unit Admin or Super Admin roles are preserved.',
    responses={204: None, 403: OpenApiResponse(description='Permission denied'),
               404: OpenApiResponse(description='Assignment or audience not found'),
               409: OpenApiResponse(description='Archived audience conflict')},
)

eligible_audience_users_docs = extend_schema(
    tags=[TAG], summary='List existing unit users eligible for audience assignment',
    description=('Returns existing active organization memberships from the selected unit. It never creates users, '
                 'onboarding invitations, or emails.'),
    parameters=[
        OpenApiParameter('search', str), OpenApiParameter('page', int), OpenApiParameter('page_size', int),
        OpenApiParameter('audience_id', int),
        OpenApiParameter('assignment_type', str, enum=('member', 'admin'), default='member'),
        OpenApiParameter('exclude_assigned', bool, default=False),
        OpenApiParameter('status', str, enum=('active',), default='active'),
    ],
    responses={200: PaginatedEligibleUsersSerializer, 400: OpenApiResponse(description='Invalid query parameter'),
               403: OpenApiResponse(description='Unit scope denied'), 404: OpenApiResponse(description='Unit or audience not found')},
)

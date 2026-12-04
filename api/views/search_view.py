"""Tenant administrative search. Scope is resolved before any matching."""
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiResponse

from api.models import AttendanceSession, AudienceMember, OrganizationAudience, OrganizationUserIdentifier, OrganizationUsers, Unit
from api.services.tenant_context_service import require_tenant_context
from api.services.tenant_scope_service import resolve_tenant_scope, permitted_audience_ids


def positive_int(params, name, default, maximum=None):
    value = params.get(name, default)
    try:
        number = int(value)
        if number < 1 or (maximum and number > maximum):
            raise ValueError
    except (ValueError, TypeError):
        raise ValidationError({name: [f"Enter a positive integer{f' up to {maximum}' if maximum else ''}."]})
    return number


class TenantSearchView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Tenant search"],
        parameters=[OpenApiParameter("q", str, description="Search text (2–100 characters); blank returns no results"), OpenApiParameter("page", int), OpenApiParameter("page_size", int, description="Maximum 50"), OpenApiParameter("unit_id", int), OpenApiParameter("audience_id", int)],
        responses={200: OpenApiResponse(description="{success, data: {results: [{type, id, title, subtitle, unit_id, audience_id, status, route}], count, page, page_size, total_pages}, message, errors}"), 403: OpenApiResponse(description="Outside administrative scope")},
    )
    def get(self, request):
        organization = require_tenant_context(request)
        scope = resolve_tenant_scope(request)
        if not (scope.is_super_admin or scope.is_unit_admin or scope.is_audience_admin):
            raise PermissionDenied("Administrative access is required.")
        page = positive_int(request.query_params, "page", 1)
        size = positive_int(request.query_params, "page_size", 10, 50)
        query = request.query_params.get("q", "").strip()
        if len(query) > 100:
            raise ValidationError({"q": ["Search text must be at most 100 characters."]})
        if query and len(query) < 2:
            raise ValidationError({"q": ["Enter at least 2 characters."]})

        unit_ids = set(Unit.objects.filter(organization=organization).values_list("pk", flat=True)) if scope.is_super_admin else set(scope.unit_ids)
        audience_ids = set(permitted_audience_ids(scope))
        audiences = OrganizationAudience.objects.filter(organization=organization, pk__in=audience_ids, is_archived=False)
        allowed_units = unit_ids | set(audiences.values_list("unit_id", flat=True))
        if "unit_id" in request.query_params:
            uid = positive_int(request.query_params, "unit_id", None)
            if uid not in allowed_units:
                raise PermissionDenied("Unit is outside your accessible scope.")
            unit_ids &= {uid}
            audiences = audiences.filter(unit_id=uid)
        if "audience_id" in request.query_params:
            aid = positive_int(request.query_params, "audience_id", None)
            if aid not in audience_ids or not audiences.filter(pk=aid).exists():
                raise PermissionDenied("Audience is outside your accessible scope.")
            audiences = audiences.filter(pk=aid)
            unit_ids = set()  # An audience filter excludes standalone unit results.
        audience_ids = set(audiences.values_list("pk", flat=True))
        results = []
        if query:
            if unit_ids and not scope.is_audience_admin and "audience_id" not in request.query_params:
                for unit in Unit.objects.filter(organization=organization, pk__in=unit_ids, is_archived=False, name__icontains=query).order_by("name", "pk"):
                    results.append(dict(type="unit", id=str(unit.pk), title=unit.name, subtitle="Unit", unit_id=unit.pk, audience_id=None, status="active" if unit.is_active else "inactive", route=f"/units/{unit.pk}"))
            for audience in audiences.filter(Q(name__icontains=query) | Q(identifier__icontains=query)).order_by("name", "pk"):
                results.append(dict(type="audience", id=str(audience.pk), title=audience.name, subtitle="Audience", unit_id=audience.unit_id, audience_id=audience.pk, status="active" if audience.is_active else "inactive", route=f"/audiences/{audience.pk}"))
            memberships = OrganizationUsers.objects.filter(organization=organization, is_active=True, membership_status="active", access_status="active")
            if not scope.is_super_admin:
                matched_users = AudienceMember.objects.filter(audience_id__in=audience_ids, is_active=True).values_list("user_id", flat=True)
                if scope.is_unit_admin and unit_ids:
                    memberships = memberships.filter(Q(unit_id__in=unit_ids) | Q(user_id__in=matched_users))
                else:
                    memberships = memberships.filter(user_id__in=matched_users)
            if "audience_id" in request.query_params or scope.is_audience_admin or "unit_id" in request.query_params:
                memberships = memberships.filter(user_id__in=AudienceMember.objects.filter(audience_id__in=audience_ids, is_active=True).values_list("user_id", flat=True)) if not (scope.is_unit_admin and "unit_id" in request.query_params and "audience_id" not in request.query_params) else memberships
            identifiers = OrganizationUserIdentifier.objects.filter(organization=organization, is_active=True, identifier_value__icontains=query).values_list("user_id", flat=True)
            memberships = memberships.filter(Q(display_name__icontains=query) | Q(contact_email__icontains=query) | Q(user__first_name__icontains=query) | Q(user__last_name__icontains=query) | Q(user__email__icontains=query) | Q(user_id__in=identifiers)).select_related("user").order_by("user_id")
            for member in memberships:
                visible_audience = audiences.filter(members__user_id=member.user_id, members__is_active=True).order_by("pk").first()
                results.append(dict(type="user", id=str(member.user_id), title=member.display_name or f"{member.user.first_name} {member.user.last_name}".strip() or member.user.email, subtitle=member.contact_email or member.user.email, unit_id=visible_audience.unit_id if visible_audience else member.unit_id, audience_id=visible_audience.pk if visible_audience else None, status="active", route=f"/users/{member.user_id}"))
            sessions = AttendanceSession.objects.filter(organization=organization, audience_id__in=audience_ids, is_archived=False, name__icontains=query).order_by("name", "pk")
            for session in sessions:
                results.append(dict(type="session", id=str(session.pk), title=session.name, subtitle="Session", unit_id=session.unit_id, audience_id=session.audience_id, status=session.status.lower(), route=f"/sessions/{session.pk}"))
        results.sort(key=lambda item: (item["title"].casefold(), item["type"], item["id"]))
        count = len(results)
        return Response({"success": True, "data": {"results": results[(page-1)*size:page*size], "count": count, "page": page, "page_size": size, "total_pages": (count+size-1)//size}, "message": "Search results retrieved", "errors": None})

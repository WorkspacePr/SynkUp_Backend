from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from api.docs.public_onboarding_docs import (
    reference_data_category_docs,
    reference_data_list_docs,
)
from api.serializers import ReferenceCategorySerializer, ReferenceItemSerializer
from api.services.reference_data_service import get_reference_category, get_reference_data
from api.utils.api_errors import error_response
from api.views.base import StandardizedErrorAPIView


class ReferenceDataListView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]

    @reference_data_list_docs
    def get(self, request):
        return Response(get_reference_data(), status=status.HTTP_200_OK)


class ReferenceDataCategoryDetailView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]

    @reference_data_category_docs
    def get(self, request, category_code):
        category = get_reference_category(category_code)
        if not category:
            return error_response(
                "REFERENCE_CATEGORY_NOT_FOUND",
                "Reference category not found.",
                status_code=status.HTTP_404_NOT_FOUND,
                details={"category_code": category_code},
            )

        serializer = ReferenceItemSerializer(
            category.items.filter(is_active=True).order_by("sort_order", "label"),
            many=True,
        )
        return Response(
            {
                "category": ReferenceCategorySerializer(category).data,
                "items": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

from rest_framework.views import APIView

from api.utils.api_errors import api_exception_response


class StandardizedErrorAPIView(APIView):
    def handle_exception(self, exc):
        response = api_exception_response(exc)
        if response is not None:
            return response
        return super().handle_exception(exc)

from rest_framework import status
from rest_framework.exceptions import APIException, NotAuthenticated, NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response


def _normalize_error_detail(detail):
    if isinstance(detail, dict):
        return {key: _normalize_error_detail(value) for key, value in detail.items()}
    if isinstance(detail, (list, tuple)):
        return [_normalize_error_detail(value) for value in detail]
    return str(detail)


def build_error_payload(code, message, details=None, extra=None):
    payload = {
        "code": code,
        "message": message,
        "details": details or {},
    }
    if extra:
        payload.update(extra)
    return payload


def error_response(code, message, *, status_code=status.HTTP_400_BAD_REQUEST, details=None, extra=None):
    return Response(
        build_error_payload(code, message, details=details, extra=extra),
        status=status_code,
    )


def api_exception_response(exc):
    if isinstance(exc, ValidationError):
        return error_response(
            "VALIDATION_ERROR",
            "Validation failed.",
            status_code=getattr(exc, "status_code", status.HTTP_400_BAD_REQUEST),
            details=_normalize_error_detail(exc.detail),
        )

    if isinstance(exc, NotAuthenticated):
        return error_response(
            "AUTHENTICATION_REQUIRED",
            str(exc.detail),
            status_code=getattr(exc, "status_code", status.HTTP_401_UNAUTHORIZED),
        )

    if isinstance(exc, PermissionDenied):
        return error_response(
            "ACCESS_DENIED",
            str(exc.detail),
            status_code=getattr(exc, "status_code", status.HTTP_403_FORBIDDEN),
        )

    if isinstance(exc, NotFound):
        return error_response(
            "RESOURCE_NOT_FOUND",
            str(exc.detail),
            status_code=getattr(exc, "status_code", status.HTTP_404_NOT_FOUND),
        )

    if isinstance(exc, APIException):
        normalized_detail = _normalize_error_detail(exc.detail)
        if isinstance(normalized_detail, dict) and "code" in normalized_detail and "message" in normalized_detail:
            details = {
                key: value
                for key, value in normalized_detail.items()
                if key not in {"code", "message"}
            }
            return error_response(
                normalized_detail["code"],
                normalized_detail["message"],
                status_code=getattr(exc, "status_code", status.HTTP_400_BAD_REQUEST),
                details=details,
            )

        if isinstance(normalized_detail, str):
            message = normalized_detail
            details = {}
        else:
            message = str(getattr(exc, "default_detail", "Request failed."))
            details = normalized_detail

        return error_response(
            str(getattr(exc, "default_code", "api_error")).upper(),
            message,
            status_code=getattr(exc, "status_code", status.HTTP_400_BAD_REQUEST),
            details=details,
        )

    return None

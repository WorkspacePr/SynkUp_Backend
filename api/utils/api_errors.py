import logging
import uuid

from django.db import DatabaseError
from rest_framework import status
from rest_framework.exceptions import APIException, NotAuthenticated, NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


logger = logging.getLogger(__name__)


def _normalize_error_detail(detail):
    if isinstance(detail, dict):
        return {key: _normalize_error_detail(value) for key, value in detail.items()}
    if isinstance(detail, (list, tuple)):
        return [_normalize_error_detail(value) for value in detail]
    return str(detail)


def _field_errors(details):
    return details if isinstance(details, dict) else {}


def _correlation_id(request=None):
    if request is None:
        return str(uuid.uuid4())
    return (
        request.headers.get("X-Correlation-ID")
        or request.META.get("HTTP_X_CORRELATION_ID")
        or str(uuid.uuid4())
    )


def build_error_payload(code, message, details=None, extra=None, request=None):
    details = details or {}
    payload = {
        "code": code,
        "message": message,
        "fieldErrors": _field_errors(details),
        "details": details,
        "actionHint": None,
        "correlationId": _correlation_id(request),
    }
    if isinstance(details, dict):
        for key, value in details.items():
            if key not in payload:
                payload[key] = value
    if extra:
        payload.update(extra)
    return payload


def error_response(
    code,
    message,
    *,
    status_code=status.HTTP_400_BAD_REQUEST,
    details=None,
    extra=None,
    action_hint=None,
    request=None,
):
    merged_extra = dict(extra or {})
    if action_hint is not None:
        merged_extra["actionHint"] = action_hint
    return Response(
        build_error_payload(code, message, details=details, extra=merged_extra, request=request),
        status=status_code,
    )


def api_exception_response(exc, request=None):
    if isinstance(exc, DatabaseError):
        logger.exception("Database error while processing API request.", exc_info=exc)
        return error_response(
            "SERVICE_UNAVAILABLE",
            "We're unable to complete this request right now. Please try again.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            request=request,
        )

    if isinstance(exc, ValidationError):
        return error_response(
            "VALIDATION_ERROR",
            "Validation failed.",
            status_code=getattr(exc, "status_code", status.HTTP_400_BAD_REQUEST),
            details=_normalize_error_detail(exc.detail),
            request=request,
        )

    if isinstance(exc, NotAuthenticated):
        return error_response(
            "AUTHENTICATION_REQUIRED",
            str(exc.detail),
            status_code=getattr(exc, "status_code", status.HTTP_401_UNAUTHORIZED),
            request=request,
        )

    if isinstance(exc, PermissionDenied):
        return error_response(
            "ACCESS_DENIED",
            str(exc.detail),
            status_code=getattr(exc, "status_code", status.HTTP_403_FORBIDDEN),
            request=request,
        )

    if isinstance(exc, NotFound):
        return error_response(
            "RESOURCE_NOT_FOUND",
            str(exc.detail),
            status_code=getattr(exc, "status_code", status.HTTP_404_NOT_FOUND),
            request=request,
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
                extra={"subscription_url": normalized_detail["subscription_url"]} if "subscription_url" in normalized_detail else None,
                request=request,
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
            request=request,
        )

    return None


def standardized_exception_handler(exc, context):
    response = api_exception_response(exc, request=context.get("request"))
    if response is not None:
        return response
    return drf_exception_handler(exc, context)

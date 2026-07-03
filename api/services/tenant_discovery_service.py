import re
from urllib.parse import urljoin

from django.conf import settings

from api.models import Organizations


SUBDOMAIN_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])?$")
DISCOVERY_ALLOWED_STATUSES = {"trial", "active", "grace"}


def normalize_subdomain(value):
    normalized = (value or "").strip().lower()
    suffix = ".synkup.app"
    if normalized.endswith(suffix):
        normalized = normalized[: -len(suffix)]
    return normalized.strip()


def validate_subdomain(value):
    normalized = normalize_subdomain(value)

    if not normalized:
        return None, "Subdomain is required."
    if len(normalized) < 3 or len(normalized) > 63:
        return None, "Subdomain must be between 3 and 63 characters."
    if "--" in normalized:
        return None, "Subdomain cannot contain consecutive hyphens."
    if ".." in normalized:
        return None, "Subdomain cannot contain dots."
    if " " in normalized:
        return None, "Subdomain cannot contain spaces."
    if not SUBDOMAIN_PATTERN.match(normalized):
        return None, "Subdomain can only contain lowercase letters, numbers, and hyphens."

    return normalized, None


def find_organization(subdomain):
    organization = Organizations.objects.filter(subdomain=subdomain).first()
    if organization is None:
        return None, {
            "code": "organization_not_found",
            "message": "We couldn't find your organization. Check the subdomain and try again.",
        }

    status = (organization.status or "").lower()
    if status == "suspended":
        return None, {
            "code": "organization_suspended",
            "message": "Your organization's account has been suspended. Please contact your administrator.",
        }

    if status not in DISCOVERY_ALLOWED_STATUSES:
        return None, {
            "code": "organization_not_found",
            "message": "We couldn't find your organization. Check the subdomain and try again.",
        }

    return organization, None


def build_discovery_response(organization):
    tenant_domain_suffix = getattr(settings, "TENANT_APP_DOMAIN", "synkup.app")
    logo_url = None
    if getattr(organization, "logo", None):
        relative_logo_url = organization.logo.url
        public_base_url = getattr(settings, "BACKEND_PUBLIC_BASE_URL", "").strip()
        logo_url = (
            urljoin(f"{public_base_url.rstrip('/')}/", relative_logo_url.lstrip("/"))
            if public_base_url else
            relative_logo_url
        )

    return {
        "success": True,
        "organization": {
            "organization_id": organization.organization_id,
            "name": organization.name,
            "subdomain": organization.subdomain,
            "domain": f"{organization.subdomain}.{tenant_domain_suffix}",
            "logo": logo_url,
            "status": organization.status,
        },
        "authentication": {
            "email_password": True,
            "google_sso": False,
            "microsoft_sso": False,
        },
        "next_step": "login",
    }

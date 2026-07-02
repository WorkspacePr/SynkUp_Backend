import os
from urllib.parse import urljoin

from django.conf import settings


def get_email_asset_base_url():
    """Return the public base URL to use for email-hosted assets."""
    configured_base_url = (
        os.getenv("EMAIL_ASSET_BASE_URL")
        or os.getenv("BACKEND_PUBLIC_URL")
        or os.getenv("RENDER_EXTERNAL_URL")
        or "https://synkup-backend.onrender.com"
    )
    return configured_base_url.rstrip("/") + "/"


def get_brand_logo_url():
    """Return the absolute URL for the bundled SyncUp email logo."""
    return urljoin(get_email_asset_base_url(), "static/email/syncup-logo.png")


def build_email_brand_context():
    """Shared brand context for HTML email templates."""
    return {
        "brand_name": "Synkup",
        "brand_logo_url": get_brand_logo_url(),
    }

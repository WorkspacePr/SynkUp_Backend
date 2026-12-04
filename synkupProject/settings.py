"""
Django settings for your project.
"""
import os
import sys
from pathlib import Path
from datetime import timedelta
from importlib.util import find_spec
import dj_database_url
from decouple import config

# Build paths inside the project
BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = config('SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = config('DEBUG', cast=bool)

ALLOWED_HOSTS = config('ALLOWED_HOSTS').split(',')
if 'test' in sys.argv:
    ALLOWED_HOSTS = list({*ALLOWED_HOSTS, 'testserver', 'localhost', '127.0.0.1', '.localhost'})

CSRF_TRUSTED_ORIGINS = os.getenv(
    "CSRF_TRUSTED_ORIGINS",
    "https://synkup-backend.onrender.com,https://localhost,https://127.0.0.1"
).split(",")

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third party apps
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    "drf_spectacular",
    "drf_spectacular_sidecar",
    'corsheaders',
    'django_filters',
    # "anymail",

    # Your app
    'api',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'api.middleware.tenant_middleware.TenantContextMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

if find_spec("whitenoise") is not None:
    MIDDLEWARE.insert(1, 'whitenoise.middleware.WhiteNoiseMiddleware')

STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
if find_spec("whitenoise") is not None:
    STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
ROOT_URLCONF = 'synkupProject.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'synkupProject.wsgi.application'

# Database - use a local sqlite database for test runs to avoid flaky remote DB
# connections during the backend suite, and the configured primary database
# elsewhere.
if 'test' in sys.argv:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'test_db.sqlite3',
        }
    }
else:
    DATABASES = {
        'default': dj_database_url.config(
            default=config('DATABASE_URL'),
            conn_max_age=60,
        )
    }

# DATABASES = {
#     'default': {
#         'ENGINE': 'django.db.backends.postgresql',
#         'NAME': 'synkup_db',
#         'USER': 'root',
#         'PASSWORD': '',  # Default Laragon MySQL password is empty
#         'HOST': '127.0.0.1',
#         'PORT': '3306',
#         'OPTIONS': {
#             'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
#             'charset': 'utf8mb4',
#         },
#     }
# }

# Custom User Model
AUTH_USER_MODEL = 'api.Users'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 8,
        }
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

MEDIA_URL = '/media/'
MEDIA_ROOT = os.getenv("MEDIA_ROOT", os.path.join(BASE_DIR, 'media'))
# Reports are never served through MEDIA_URL. Set REPORT_STORAGE_CLASS to a
# private object-storage backend in production, or REPORT_STORAGE_ROOT locally.
REPORT_STORAGE_ROOT = os.getenv("REPORT_STORAGE_ROOT", str(BASE_DIR / 'private_reports'))
REPORT_STORAGE_CLASS = os.getenv("REPORT_STORAGE_CLASS", "") or None
BILLING_PROVIDER = os.getenv("BILLING_PROVIDER", "mock")
BILLING_WEBHOOK_SECRET = os.getenv(
    "BILLING_WEBHOOK_SECRET", "local-mock-webhook-secret" if DEBUG else ""
)
QR_SIGNING_KEY = os.getenv("QR_SIGNING_KEY", "").strip()
# Keep local development usable without duplicating secrets. Production remains
# fail-closed and must provide a dedicated, random QR_SIGNING_KEY.
if not QR_SIGNING_KEY and DEBUG:
    QR_SIGNING_KEY = SECRET_KEY
QR_CLOCK_SKEW_SECONDS = int(os.getenv("QR_CLOCK_SKEW_SECONDS", "3"))

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# REST Framework Configuration
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_RENDERER_CLASSES': (
        ['rest_framework.renderers.JSONRenderer', 'rest_framework.renderers.BrowsableAPIRenderer']
        if DEBUG else
        ['rest_framework.renderers.JSONRenderer']
    ),
    'EXCEPTION_HANDLER': 'api.utils.api_errors.standardized_exception_handler',
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "auth_login": "5/minute",
        "auth_verify_otp": "10/minute",
        "resend_otp": "3/minute",
        "password_reset_request": "5/hour",
        "password_reset_confirm": "10/hour",
        "tenant_discovery": "20/minute",
        "tenant_login": "5/minute",
        "tenant_login_otp": "10/minute",
        "tenant_login_resend": "3/minute",
        "tenant_password_reset_request": "5/hour",
        "tenant_password_reset_resend": "5/hour",
        "tenant_password_reset_confirm": "10/hour",
        "registration_verification_send": "5/hour",
        "registration_verification_resend": "5/hour",
        "registration_verification_verify": "10/hour",
        "attendance_check_in": "30/minute",
        "attendance_qr": "120/minute",
        "registration_create_organization": "10/hour",
        "settings_email_change": "5/hour",
    },
}

# Simple cache backend for development
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    }
}

# JWT Settings
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=1),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,

    'ALGORITHM': 'HS256',
    'SIGNING_KEY': SECRET_KEY,
    'VERIFYING_KEY': None,
    'AUDIENCE': None,
    'ISSUER': None,

    'AUTH_HEADER_TYPES': ('Bearer',),
    'AUTH_HEADER_NAME': 'HTTP_AUTHORIZATION',
    'USER_ID_FIELD': 'user_id',
    'USER_ID_CLAIM': 'user_id',

    'AUTH_TOKEN_CLASSES': ('rest_framework_simplejwt.tokens.AccessToken',),
    'TOKEN_TYPE_CLAIM': 'token_type',
}

# CORS Settings
CORS_ALLOWED_ORIGINS = [
    "https://synk-up-website.vercel.app",
    "http://localhost:3000",
    "http://localhost:8000",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:3001",
    "http://127.0.0.1:8000",
]

CORS_ALLOW_CREDENTIALS = True

CORS_ALLOW_METHODS = [
    'DELETE',
    'GET',
    'OPTIONS',
    'PATCH',
    'POST',
    'PUT',
]

CORS_ALLOW_HEADERS = [
    'idempotency-key',
    'accept',
    'accept-encoding',
    'authorization',
    'content-type',
    'dnt',
    'origin',
    'user-agent',
    'x-csrftoken',
    'x-requested-with',
]


def env(k, default=None):
    v = os.getenv(k)
    return v if v not in (None, "") else default


# Email Configuration (for password reset, etc.)
# EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'  # For development
# EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
# EMAIL_HOST = "in-v3.mailjet.com"
# EMAIL_PORT = 587
# EMAIL_USE_TLS = True
# EMAIL_USE_SSL = False

# EMAIL_HOST_USER = config("MAILJET_API_KEY")
# EMAIL_HOST_PASSWORD = config("MAILJET_API_SECRET")

# DEFAULT_FROM_EMAIL = f'{env("EMAIL_FROM_NAME", "SynkUp")} <{env("EMAIL_FROM", "no-reply@projectworkspace.com.ng")}>'
# EMAIL_TIMEOUT = 10

EMAIL_BACKEND = os.environ.get(
    'EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'in-v3.mailjet.com')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', 587))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') == 'True'
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False') == 'True'
EMAIL_HOST_USER = config("MAILJET_API_KEY", default=None)
EMAIL_HOST_PASSWORD = config("MAILJET_API_SECRET", default=None)
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT', 30))
DEFAULT_FROM_EMAIL = config(
    "EMAIL_FROM", 
    default="no-reply@projectworkspace.com.ng"
)

# Secure cookies on HTTPS production deployments.
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# Additional deployment controls depend on your trusted proxy and domain setup.
# SECURE_SSL_REDIRECT = True
# SESSION_COOKIE_SECURE = True
# CSRF_COOKIE_SECURE = True
# SECURE_BROWSER_XSS_FILTER = True
# SECURE_CONTENT_TYPE_NOSNIFF = True
# X_FRAME_OPTIONS = 'DENY'

# Logging Configuration
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "SynkUp API",
    "DESCRIPTION": "Multi-tenant Attendance & Organization Management API.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVERS": [
        {"url": "http://127.0.0.1:8000", "description": "Local"},
        {"url": "https://synkup-backend.onrender.com", "description": "Render"},
    ],
    "AUTHENTICATION_WHITELIST": [],
    "COMPONENT_SPLIT_REQUEST": True,
    "SECURITY": [{"bearerAuth": []}],
    "COMPONENTS": {
        "securitySchemes": {
            "bearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
        }
    },
}

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
PAYSTACK_SECRET_KEY = config('PAYSTACK_SECRET_KEY', default='')
PAYSTACK_WEBHOOK_SECRET = config('PAYSTACK_WEBHOOK_SECRET', default='')
SUBSCRIPTION_GRACE_DAYS = config('SUBSCRIPTION_GRACE_DAYS', default=3, cast=int)
PAYSTACK_FRONTEND_ORIGIN = config('PAYSTACK_FRONTEND_ORIGIN', default=FRONTEND_URL)
PAYSTACK_PLAN_CODES = {
    tier: {cycle: config(f'PAYSTACK_{tier.upper()}_{cycle.upper()}_PLAN_CODE', default='')
           for cycle in ('monthly', 'annual')}
    for tier in ('basic', 'pro', 'enterprise')
}
FRONTEND_RESET_PASSWORD_PATH = os.getenv(
    "FRONTEND_RESET_PASSWORD_PATH",
    "/reset-password",
)
FRONTEND_ACCOUNT_SETUP_PATH = os.getenv(
    "FRONTEND_ACCOUNT_SETUP_PATH",
    "/users/account-setup",
)
BACKEND_PUBLIC_BASE_URL = os.getenv(
    "BACKEND_PUBLIC_BASE_URL",
    "https://synkup-backend.onrender.com",
)

REGISTRATION_VERIFICATION_CODE_TTL_MINUTES = int(
    os.getenv("REGISTRATION_VERIFICATION_CODE_TTL_MINUTES", 10)
)
REGISTRATION_VERIFICATION_TOKEN_TTL_MINUTES = int(
    os.getenv("REGISTRATION_VERIFICATION_TOKEN_TTL_MINUTES", 15)
)
REGISTRATION_VERIFICATION_RESEND_SECONDS = int(
    os.getenv("REGISTRATION_VERIFICATION_RESEND_SECONDS", 60)
)
ALLOW_UNVERIFIED_ORGANIZATION_REGISTRATION = (
    os.getenv("ALLOW_UNVERIFIED_ORGANIZATION_REGISTRATION", "False") == "True"
)
ADMIN_PASSWORD_MAX_AGE_DAYS = int(
    os.getenv("ADMIN_PASSWORD_MAX_AGE_DAYS", 30)
)
ADMIN_PASSWORD_MAX_AGE = timedelta(days=ADMIN_PASSWORD_MAX_AGE_DAYS)

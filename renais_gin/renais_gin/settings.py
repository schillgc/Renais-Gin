"""
Django settings for renais_gin project.
"""

import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    """Parse boolean environment values without treating arbitrary text as true."""
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ImproperlyConfigured(f"{name} must be a boolean value")


def env_nonnegative_int(name, default=0):
    """Parse a non-negative integer setting and fail closed on invalid input."""
    value = os.environ.get(name)
    if value is None:
        return default

    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ImproperlyConfigured(
            f"{name} must be a non-negative integer."
        ) from exc

    if parsed < 0:
        raise ImproperlyConfigured(
            f"{name} must be a non-negative integer."
        )
    return parsed


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
if not SECRET_KEY or not SECRET_KEY.strip():
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set to a non-empty value."
    )
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be at least 50 characters and contain at least 5 distinct characters."
    )

def _parse_secret_key_fallbacks(raw):
    """Parse DJANGO_SECRET_KEY_FALLBACKS (comma-separated, oldest last).

    Fallbacks let Django verify data signed with a previous key during a
    planned rotation (Django >= 4.1 SECRET_KEY_FALLBACKS), so existing
    sessions/tokens survive until they expire. A key that was exposed
    publicly is compromised and must never be listed here: anyone who read
    it could forge signed data. Rotate a compromised key by replacing
    DJANGO_SECRET_KEY outright and accepting that old sessions end.
    """
    fallbacks = []
    for candidate in (raw or "").split(","):
        candidate = candidate.strip()
        if not candidate or candidate == SECRET_KEY or candidate in fallbacks:
            continue
        if len(candidate) < 50 or len(set(candidate)) < 5:
            raise ImproperlyConfigured(
                "Each DJANGO_SECRET_KEY_FALLBACKS entry must be at least 50 "
                "characters and contain at least 5 distinct characters."
            )
        fallbacks.append(candidate)
    return fallbacks


SECRET_KEY_FALLBACKS = _parse_secret_key_fallbacks(
    os.environ.get("DJANGO_SECRET_KEY_FALLBACKS")
)

DEBUG = env_bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]
if DEBUG and not ALLOWED_HOSTS:
    ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
elif not DEBUG and not ALLOWED_HOSTS:
    raise ImproperlyConfigured(
        "DJANGO_ALLOWED_HOSTS must list the production hostnames when DEBUG is false."
    )


INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'renais_gin.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.language_picker',
            ],
        },
    },
]

WSGI_APPLICATION = 'renais_gin.wsgi.application'

DB_ENGINE = os.environ.get("DJANGO_DB_ENGINE", "sqlite").strip().lower() or "sqlite"
if DB_ENGINE == "sqlite":
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_DB_ENGINE=postgresql (or postgres) is required when DJANGO_DEBUG is false."
        )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("DJANGO_DB_NAME") or BASE_DIR / "db.sqlite3",
        }
    }
elif DB_ENGINE in {"postgres", "postgresql"}:
    required_db_values = (
        "DJANGO_DB_NAME",
        "DJANGO_DB_USER",
        "DJANGO_DB_PASSWORD",
        "DJANGO_DB_HOST",
    )
    missing_db_values = [
        name for name in required_db_values if not os.environ.get(name, "").strip()
    ]
    if missing_db_values:
        raise ImproperlyConfigured(
            "PostgreSQL requires these environment variables: "
            + ", ".join(missing_db_values)
        )

    raw_db_port = os.environ.get("DJANGO_DB_PORT", "5432").strip() or "5432"
    try:
        db_port = int(raw_db_port)
    except ValueError as exc:
        raise ImproperlyConfigured(
            "DJANGO_DB_PORT must be an integer between 1 and 65535."
        ) from exc
    if not 1 <= db_port <= 65_535:
        raise ImproperlyConfigured(
            "DJANGO_DB_PORT must be an integer between 1 and 65535."
        )

    db_sslmode = (
        os.environ.get("DJANGO_DB_SSLMODE", "verify-full").strip().lower()
        or "verify-full"
    )
    if db_sslmode not in {"verify-ca", "verify-full"}:
        raise ImproperlyConfigured(
            "DJANGO_DB_SSLMODE must verify the server certificate "
            "(verify-ca or verify-full)."
        )

    raw_conn_max_age = (
        os.environ.get("DJANGO_DB_CONN_MAX_AGE", "60").strip() or "60"
    )
    try:
        conn_max_age = int(raw_conn_max_age)
    except ValueError as exc:
        raise ImproperlyConfigured(
            "DJANGO_DB_CONN_MAX_AGE must be an integer between 0 and 3600."
        ) from exc
    if not 0 <= conn_max_age <= 3_600:
        raise ImproperlyConfigured(
            "DJANGO_DB_CONN_MAX_AGE must be an integer between 0 and 3600."
        )

    db_options = {"sslmode": db_sslmode}
    db_sslrootcert = os.environ.get("DJANGO_DB_SSLROOTCERT", "").strip()
    if db_sslrootcert:
        db_options["sslrootcert"] = db_sslrootcert

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["DJANGO_DB_NAME"].strip(),
            "USER": os.environ["DJANGO_DB_USER"].strip(),
            "PASSWORD": os.environ["DJANGO_DB_PASSWORD"],
            "HOST": os.environ["DJANGO_DB_HOST"].strip(),
            "PORT": str(db_port),
            "CONN_MAX_AGE": conn_max_age,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": db_options,
        }
    }
else:
    raise ImproperlyConfigured("DJANGO_DB_ENGINE must be sqlite or postgresql.")

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'America/Kentucky/Louisville'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
static_dir = BASE_DIR / 'static'
STATICFILES_DIRS = [static_dir] if static_dir.is_dir() else []
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')


# Alexa skill account linking (OAuth 2.0 authorization-code grant).
# Keep credentials in the deployment secret manager, not in source control.
ALEXA_OAUTH_CLIENT_ID = os.environ.get("ALEXA_OAUTH_CLIENT_ID", "").strip()
ALEXA_OAUTH_CLIENT_SECRET = os.environ.get("ALEXA_OAUTH_CLIENT_SECRET", "")
ALEXA_OAUTH_REDIRECT_URIS = tuple(
    value.strip() for value in os.environ.get("ALEXA_OAUTH_REDIRECT_URIS", "").split(",")
    if value.strip()
)
ALEXA_OAUTH_REQUIRE_PKCE = env_bool("ALEXA_OAUTH_REQUIRE_PKCE", True)
ALEXA_OAUTH_ALLOWED_SCOPES = frozenset(
    value.strip()
    for value in os.environ.get("ALEXA_OAUTH_ALLOWED_SCOPES", "").replace(",", " ").split()
    if value.strip()
)
ALEXA_OAUTH_ACCESS_TOKEN_LIFETIME_SECONDS = 3600
ALEXA_OAUTH_REFRESH_TOKEN_LIFETIME_DAYS = 365

_alexa_oauth_values = (
    ALEXA_OAUTH_CLIENT_ID,
    ALEXA_OAUTH_CLIENT_SECRET,
    ALEXA_OAUTH_REDIRECT_URIS,
)
if any(_alexa_oauth_values) and not all(_alexa_oauth_values):
    raise ImproperlyConfigured(
        "Alexa account linking requires ALEXA_OAUTH_CLIENT_ID, "
        "ALEXA_OAUTH_CLIENT_SECRET, and ALEXA_OAUTH_REDIRECT_URIS together."
    )
for _alexa_redirect_uri in ALEXA_OAUTH_REDIRECT_URIS:
    _alexa_redirect = urlsplit(_alexa_redirect_uri)
    if (
        _alexa_redirect.scheme != "https"
        or not _alexa_redirect.hostname
        or _alexa_redirect.username
        or _alexa_redirect.password
        or _alexa_redirect.fragment
    ):
        raise ImproperlyConfigured(
            "Every ALEXA_OAUTH_REDIRECT_URIS entry must be an exact HTTPS URL "
            "without user information or a fragment."
        )

LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = 'core:dashboard'
LOGOUT_REDIRECT_URL = 'login'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',')
    if origin.strip()
]
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE", not DEBUG)
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", not DEBUG)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# Enable HSTS only after the production domain and every covered subdomain
# are verified to serve HTTPS. Do not opt into browser preload by default.
SECURE_HSTS_SECONDS = env_nonnegative_int("DJANGO_HSTS_SECONDS", 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = env_bool("DJANGO_HSTS_PRELOAD", False)

# Trust forwarded HTTPS only when the configured reverse proxy controls this header.
if env_bool("DJANGO_TRUST_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

PDF_UPLOAD_PATH = 'pdfs/user_uploads/'
PDF_REPORT_PATH = 'pdfs/generated_reports/'

AI_PROVIDER = (
    os.environ.get("AI_PROVIDER", "disabled").strip().lower() or "disabled"
)
if AI_PROVIDER not in {"disabled", "ollama", "cloudflare"}:
    raise ImproperlyConfigured(
        "AI_PROVIDER must be disabled, ollama, or cloudflare."
    )

AI_ENABLED = AI_PROVIDER != "disabled"
AI_OLLAMA_BASE_URL = (
    os.environ.get("AI_OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip().rstrip("/")
)
AI_OLLAMA_MODEL = os.environ.get("AI_OLLAMA_MODEL", "gemma3:4b").strip()
AI_CLOUDFLARE_ACCOUNT_ID = os.environ.get(
    "AI_CLOUDFLARE_ACCOUNT_ID", ""
).strip()
AI_CLOUDFLARE_API_TOKEN = os.environ.get("AI_CLOUDFLARE_API_TOKEN", "")
AI_CLOUDFLARE_MODEL = "@cf/meta/llama-3.2-3b-instruct"
AI_REQUEST_LIMIT_PER_USER_HOUR = 5
AI_REQUEST_LIMIT_PER_PROVIDER_DAY = 10
AI_USAGE_LOG_RETENTION_DAYS = 30

HOLIDAY_IMAGE_PROVIDER = (
    os.environ.get("HOLIDAY_IMAGE_PROVIDER", "auto").strip().lower() or "auto"
)
if HOLIDAY_IMAGE_PROVIDER not in {"auto", "cloudflare", "local", "disabled"}:
    raise ImproperlyConfigured(
        "HOLIDAY_IMAGE_PROVIDER must be auto, cloudflare, local, or disabled."
    )
HOLIDAY_IMAGE_LOCAL_URL = (
    os.environ.get("HOLIDAY_IMAGE_LOCAL_URL", "").strip().rstrip("/")
)
HOLIDAY_IMAGE_DAILY_LIMIT = 50
HOLIDAY_IMAGE_USER_HOURLY_LIMIT = 5
HOLIDAY_IMAGE_RETENTION_DAYS = 120

if HOLIDAY_IMAGE_LOCAL_URL:
    try:
        local_image_url = urlsplit(HOLIDAY_IMAGE_LOCAL_URL)
        _ = local_image_url.port
    except ValueError as exc:
        raise ImproperlyConfigured(
            "HOLIDAY_IMAGE_LOCAL_URL must be a loopback HTTP(S) origin."
        ) from exc
    local_image_host = (local_image_url.hostname or "").lower()
    try:
        local_image_ip = ipaddress.ip_address(local_image_host)
    except ValueError:
        local_image_ip = None

    if (
        local_image_url.scheme not in {"http", "https"}
        or not local_image_url.hostname
        or local_image_url.username
        or local_image_url.password
        or local_image_url.query
        or local_image_url.fragment
        or local_image_url.path not in {"", "/"}
        or (
            local_image_host != "localhost"
            and (local_image_ip is None or not local_image_ip.is_loopback)
        )
    ):
        raise ImproperlyConfigured(
            "HOLIDAY_IMAGE_LOCAL_URL must be a loopback HTTP(S) origin."
        )
elif HOLIDAY_IMAGE_PROVIDER == "local":
    raise ImproperlyConfigured(
        "HOLIDAY_IMAGE_LOCAL_URL is required when HOLIDAY_IMAGE_PROVIDER=local."
    )

if AI_PROVIDER == "ollama":
    try:
        ollama_url = urlsplit(AI_OLLAMA_BASE_URL)
    except ValueError as exc:
        raise ImproperlyConfigured(
            "AI_OLLAMA_BASE_URL must be a valid HTTP(S) origin."
        ) from exc
    if (
        ollama_url.scheme not in {"http", "https"}
        or not ollama_url.hostname
        or ollama_url.username
        or ollama_url.password
        or ollama_url.query
        or ollama_url.fragment
        or ollama_url.path not in {"", "/"}
    ):
        raise ImproperlyConfigured(
            "AI_OLLAMA_BASE_URL must be an HTTP(S) origin without credentials or a path."
        )
    local_ollama_hosts = {
        "localhost",
        "127.0.0.1",
        "::1",
        "ollama",
        "host.docker.internal",
    }
    if (
        ollama_url.scheme == "http"
        and ollama_url.hostname.lower() not in local_ollama_hosts
    ):
        raise ImproperlyConfigured(
            "AI_OLLAMA_BASE_URL must use HTTPS unless it targets a local Ollama host."
        )
    if not AI_OLLAMA_MODEL:
        raise ImproperlyConfigured("AI_OLLAMA_MODEL must not be empty.")

AI_CLOUDFLARE_API_TOKEN = AI_CLOUDFLARE_API_TOKEN.strip()
if (
    AI_PROVIDER == "cloudflare"
    or HOLIDAY_IMAGE_PROVIDER == "cloudflare"
    or AI_CLOUDFLARE_ACCOUNT_ID
    or AI_CLOUDFLARE_API_TOKEN
):
    if not re.fullmatch(r"[0-9a-fA-F]{32}", AI_CLOUDFLARE_ACCOUNT_ID):
        raise ImproperlyConfigured(
            "AI_CLOUDFLARE_ACCOUNT_ID must be a 32-character hexadecimal account ID."
        )
    if not AI_CLOUDFLARE_API_TOKEN.strip():
        raise ImproperlyConfigured(
            "AI_CLOUDFLARE_API_TOKEN is required when Cloudflare AI is enabled."
        )

CELERY_BROKER_URL = (
    os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/0").strip()
    or "redis://localhost:6379/0"
)
CELERY_RESULT_BACKEND = None
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 60
CELERY_TASK_TIME_LIMIT = 90
CELERY_ENABLE_UTC = True
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "refresh-movement-metrics-hourly": {
        "task": "core.tasks.refresh_movement_metrics",
        "schedule": 60 * 60,
    },
    "prune-ai-usage-daily": {
        "task": "core.tasks.prune_ai_usage_records",
        "schedule": 24 * 60 * 60,
    },
}

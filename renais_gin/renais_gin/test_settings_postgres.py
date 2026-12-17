"""Isolated settings for PostgreSQL-backed integration tests."""
import os
import tempfile
from pathlib import Path

from .settings import *  # noqa: F403

_TEST_ROOT = tempfile.TemporaryDirectory(prefix="renais-gin-postgres-tests-")

# The base settings validate production SSL configuration. The local CI service
# is an ephemeral container on the runner network, so TLS is intentionally
# disabled only in this test-only settings module.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DJANGO_DB_NAME"],
        "USER": os.environ["DJANGO_DB_USER"],
        "PASSWORD": os.environ["DJANGO_DB_PASSWORD"],
        "HOST": os.environ.get("DJANGO_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DJANGO_DB_PORT", "5432"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {"sslmode": "disable"},
    }
}
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]
MEDIA_ROOT = Path(_TEST_ROOT.name) / "media"
STATIC_ROOT = Path(_TEST_ROOT.name) / "static"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

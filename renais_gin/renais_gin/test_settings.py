"""Isolated settings for fast in-memory domain tests."""
import tempfile
from pathlib import Path

from .settings import *  # noqa: F403

_TEST_ROOT = tempfile.TemporaryDirectory(prefix="renais-gin-tests-")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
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

#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    # `runserver` is the local development entry point. Keep it usable when
    # launched from a shell that does not inherit the IDE's local env vars.
    # Explicit environment values still win, and deployed WSGI/ASGI entry
    # points continue to require production hosts and database settings.
    if sys.argv[1:2] == ['runserver']:
        os.environ.setdefault('DJANGO_DEBUG', 'true')
        os.environ.setdefault(
            'DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1,[::1]'
        )

    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'renais_gin.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()

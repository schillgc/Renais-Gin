#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    # The management CLI is the local development entry point. Provide safe
    # loopback defaults when shell/IDE environment variables are absent.
    # Explicit deployment values still win; production must set DEBUG=false,
    # its real hostnames, and PostgreSQL settings in the environment.
    debug_setting = os.environ.setdefault('DJANGO_DEBUG', 'true')
    if debug_setting.strip().lower() in {'1', 'true', 'yes', 'on'}:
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

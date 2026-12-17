#!/bin/sh
# Render/Procfile startup: collect static assets, apply DB migrations, then serve Django.
set -eu

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$REPO_ROOT/renais_gin"

python manage.py collectstatic --noinput
python manage.py migrate --noinput

exec gunicorn \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-1}" \
  --threads "${GUNICORN_THREADS:-2}" \
  --timeout "${GUNICORN_TIMEOUT:-60}" \
  --access-logfile - \
  --error-logfile - \
  renais_gin.wsgi:application

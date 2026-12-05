# Development guide

This guide covers the Django application on the default branch. The core local path uses SQLite and does not require PostgreSQL, Redis, Node.js, Celery, AI models, or external service credentials. AI and scheduled maintenance are opt-in.

## Prerequisites

- Python 3.12
- Git
- PowerShell on Windows, or a POSIX-compatible shell on macOS/Linux

## Set up a local environment

From the repository root:

```bash
git clone https://github.com/schillgc/Renais-Gin.git
cd Renais-Gin/renais_gin
python -m venv .venv
```

Activate the environment:

```bash
# macOS/Linux
source .venv/bin/activate

# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

Install the minimal runtime for the Django application:

```bash
python -m pip install "Django==6.1.4" "Pillow==13.0.0" "qrcode==8.2"
```

The core web app needs only these packages. `requirements.txt` also pins the optional background-task, PDF, PostgreSQL, and production-server dependencies. It intentionally excludes inactive blockchain, machine-learning, and REST-framework libraries. PDF report generation and the domain suite need `reportlab==5.1.3`; the domain suite also imports the optional Celery tasks, so install `celery[redis]==5.7.0` and `redis==8.2.0` to run all tests. Install `psycopg[binary]==3.3.9` only when using PostgreSQL.

## Configure Django

Settings are read directly from environment variables; the project does not automatically load `.env` files. The `manage.py` command-line entry point defaults to development mode and loopback hosts (`localhost`, `127.0.0.1`, and `[::1]`) only when `DJANGO_DEBUG` and `DJANGO_ALLOWED_HOSTS` are unset. Generate a unique local key, which remains required, and set it in your current shell:

```bash
# macOS/Linux
export DJANGO_SECRET_KEY="$(python -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())')"
export DJANGO_DEBUG=true
export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,testserver
```

```powershell
# Windows PowerShell
$env:DJANGO_SECRET_KEY = python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
$env:DJANGO_DEBUG = "true"
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,testserver"
```

The local path uses SQLite only with `DJANGO_DEBUG=true`. A deployment must explicitly set `DJANGO_DEBUG=false`, its production `DJANGO_ALLOWED_HOSTS`, `DJANGO_DB_ENGINE=postgresql`, and `DJANGO_DB_NAME`, `DJANGO_DB_USER`, `DJANGO_DB_PASSWORD`, and `DJANGO_DB_HOST`; the backend value is `postgresql` or `postgres`, not a Django engine import path. `DJANGO_DB_PORT` defaults to `5432`. Connections require certificate verification: `DJANGO_DB_SSLMODE` defaults to `verify-full` and also accepts `verify-ca`; use `DJANGO_DB_SSLROOTCERT` for a provider CA bundle. Unverified TLS modes are rejected. Never use production credentials in a development environment.

## Run the application

Run commands from `renais_gin/`:

```bash
python manage.py migrate
python manage.py runserver
```

Create an administrator account when needed:

```bash
python manage.py createsuperuser
```

The dashboard and community features require authentication. Sign-up is available at `/signup/`, and Django's login page is at `/accounts/login/`.

## Tests and checks

Run the Django domain tests against isolated in-memory SQLite settings:

```bash
python manage.py test core --settings=renais_gin.test_settings --verbosity 2
```

Run Django checks and ensure model changes have migrations:

```bash
python manage.py check --settings=renais_gin.test_settings
python manage.py makemigrations --check --dry-run --settings=renais_gin.test_settings
python -m compileall -q core renais_gin
```

The settings and API source-contract tests use only the Python standard library. Run them from the repository root:

```bash
python -m unittest discover -s renais_gin -p "test_settings_security.py" -v
python -m unittest discover -s renais_gin -p "test_api_security_contracts.py" -v
```

The GitHub Actions workflows run these test groups on changes to `master` and pull requests. The Django test settings use a disposable in-memory database; do not replace them with a real or shared database.

Lint the Python code with Ruff (configuration in `pyproject.toml`; lint only — formatting is not enforced):

```bash
python -m pip install "ruff==0.17.6"
ruff check renais_gin/
```

## Optional AI writing coach

AI is disabled unless `AI_PROVIDER` is set to `ollama` or `cloudflare`. Ollama keeps inference on the configured Ollama service; install a model and review its license before using it. The default URL is `http://127.0.0.1:11434`, and non-loopback HTTP endpoints are rejected. For Cloudflare Workers AI, set `AI_PROVIDER=cloudflare` and provide `AI_CLOUDFLARE_ACCOUNT_ID` and `AI_CLOUDFLARE_API_TOKEN` via environment variables or a secret manager. Cloudflare receives the user's draft; provider quotas, terms, and billing controls can change, and the application cannot guarantee hosted inference remains free.

The coach runs only after a signed-in user explicitly consents for that request. It returns writing suggestions only; it cannot change pledge status or verify impact. Prompt and response text are not persisted by this application. Rate-limit metadata is eligible for deletion after 30 days; that cleanup happens only if Celery beat is running or an operator runs the cleanup task manually. Without cleanup, metadata remains in the database. The GitHub Pages demo does not include this feature.

## Optional scheduled maintenance

Celery and Redis are already pinned in `requirements.txt`, but neither is needed for ordinary Django development. Install just those pinned optional dependencies with `python -m pip install "celery[redis]==5.7.0" "redis==8.2.0"`. To run scheduled maintenance, start a Redis broker, then from `renais_gin/` run:

```bash
celery -A renais_gin worker --loglevel=INFO
celery -A renais_gin beat --loglevel=INFO
```

Set `CELERY_BROKER_URL` when Redis is not available at `redis://localhost:6379/0`. On Windows, run the worker with `--pool=solo`. Beat refreshes the stored movement-metrics snapshot hourly and prunes expired AI usage metadata daily; jobs do not make AI requests or send communications. Do not start multiple beat schedulers for the same deployment.

## Test data and management commands

- The dashboard calculates current aggregate metrics without writing on page reads. `python manage.py refresh_metrics` recalculates and stores the aggregate snapshot; the public metrics endpoint only reads that stored snapshot.
- `python manage.py add_test_bottles --count 10` creates deterministic synthetic bottle records and a `test_user` account with an unusable password. It runs only with `DJANGO_DEBUG=true` and SQLite, skips existing bottle IDs, and rejects negative counts. **Use it only with a disposable local database.**
- `python manage.py initialize_ecosystem` refreshes the stored movement metrics snapshot; it does not initialize or call an AI service.

## Database changes

Create and review migrations with:

```bash
python manage.py makemigrations
python manage.py showmigrations
python manage.py migrate
```

Commit migration files with the model changes that require them. Do not delete or rewrite applied migrations to resolve conflicts. For risky schema changes, test forward migration and data preservation on a disposable copy before deployment.

## Contribution workflow

1. Open or link an issue describing the behavior to change.
2. Make a focused change and add tests for new or corrected behavior.
3. Update documentation when routes, setup, configuration, or product claims change.
4. Run the checks above and inspect `git diff --check`.
5. Open a pull request describing the motivation, behavior change, migration impact, and validation performed.

Use imperative, specific commit subjects (for example, `fix: reject duplicate pledge votes`). Do not commit credentials, local databases, uploaded files, generated coverage output, or machine-specific settings.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the project contribution checklist and [SECURITY.md](SECURITY.md) for vulnerability reporting and security boundaries.

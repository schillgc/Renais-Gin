# Renais Gin

[![CI](https://github.com/schillgc/Renais-Gin/actions/workflows/renais-gin-domain-tests.yml/badge.svg)](https://github.com/schillgc/Renais-Gin/actions/workflows/renais-gin-domain-tests.yml)

[![Python 3.12](https://img.shields.io/badge/python-3.12-blue)](https://www.python.org/)
[![Django 6.1.4](https://img.shields.io/badge/django-6.1.4-green)](https://www.djangoproject.com/)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue)](https://www.gnu.org/licenses/agpl-3.0.html)

Renais Gin is a Django prototype for registering bottle records, submitting sustainability pledges, reviewing pledges, and viewing aggregate metrics. It is not a production verification or payments platform: submitted claims and product data are not independently verified. The pledge-readiness gate and optional writing coach can use a locally configured Ollama service or Cloudflare Workers AI; AI can flag possible concerns but cannot certify legality, moral correctness, impact, or personal/company-values alignment. Holiday artwork can use optional Cloudflare or local image generation, with a styled CSS fallback. The application does not write to a blockchain.

## GitHub Pages demo

[Try the interactive browser demo](https://schillgc.github.io/Renais-Gin/). It demonstrates the bottle and pledge flow using static HTML, CSS, and JavaScript. It does not connect to Django, send form data to a server, create real accounts or reviews, or persist data; refreshing the page resets the demo.

The Django application still requires a Python host and database. GitHub Pages cannot run Django; its static demo remains AI-free and does not transmit or persist form data. See [Quick start](#quick-start) to run the application locally. See [Free test deployment: Render + Neon](docs/FREE_HOSTING_DEPLOYMENT.md) for the separate backend setup.

## What the prototype does

- **Bottle records:** Stores a bottle ID, batch, production date, and supplied terroir data. A QR image can be generated from those fields; it does not prove a bottle's authenticity or sourcing.
- **Pledges:** An authenticated user can submit one pledge per bottle registered to their account. When AI is configured, an explicitly consented readiness check assesses clarity and feasibility and flags possible harm, deception, exploitation, discrimination, privacy/consent, environmental, or legal concerns. It may miss issues and its flags are not legal or moral conclusions. A passing draft goes to a human account with the `review_trusted_pledge` permission, then to community review. The generic screening principles are not an official Renais Gin policy or a representation of Emma Watson's values.
- **Optional pledge coach:** If an operator configures a provider, an authenticated user may explicitly send a draft for writing suggestions. This app does not store prompts or outputs; only provider, feature, account, request time, and short-lived aggregate quota counters are retained for rate limiting. AI output is displayed as plain text and has no effect on pledge status.
- **Holiday-aware dashboard:** The dashboard adapts to a saved profile country, browser locale, or browser-local region choice. It shows upcoming holidays and can generate a festive image for each using an optional image provider; generated assets are shared-cache items, not personalized from account or pledge data. Precise location is never requested.
- **Goodwill news and reflection:** The authenticated dashboard shows a cached digest from Good News Network's public World RSS feed and its USA feed when the United States is selected. Stories are grouped around three journal themes Vogue reported Emma Watson uses: joy, kindness, and things done well. A user's most common pledge focus only reorders stories locally; pledge text and profile details are never sent to the publisher. This feed uses source headlines, not generative AI, and labels reporting as unverified.
- **Community review:** The dashboard surfaces up to ten eligible pledges for review. Authenticated accounts other than the pledge author may vote once per pledge. One community approval after the readiness and trusted-review gates makes a pledge eligible for rebate processing; three community rejections reject it. Additional approvals on eligible pledges are recorded as a support count only, not as a change to rebate eligibility or amount. Account uniqueness is not real-world identity verification.
- **Community circles:** Authenticated users can create, join, and leave circles. A circle leader cannot leave while they remain its leader.
- **PDFs and reports:** Users can upload PDFs and download their own files. Impact reports are generated from application records; neither uploads nor reported impacts are independently verified.
- **Movement metrics:** the Django dashboard calculates current aggregates without writing on page reads. `GET /api/metrics/` returns the last stored snapshot without recalculating it; run the `refresh_metrics` management command to update that snapshot.

The three initial approvals indicate only eligibility for a separately administered rebate process. This prototype defines no rebate amount and has no payment integration; approval never marks `rebate_processed`. The metrics are database aggregates, not independently audited impact results. In particular, the `total_rebates` field counts records marked as processed; it does not represent payments made by this prototype. The `impact_stories` field counts approved pledges, not verified stories.

## Optional AI and scheduled maintenance

AI is off unless `AI_PROVIDER` is explicitly set. Pledge submission is unavailable while AI is off because the readiness gate is required. For local inference, install Ollama, download a model whose license suits your use, and set `AI_PROVIDER=ollama`; `AI_OLLAMA_BASE_URL` and `AI_OLLAMA_MODEL` configure its endpoint and model. The default endpoint is loopback-only HTTP. Remote Ollama endpoints must use HTTPS. For hosted inference, set `AI_PROVIDER=cloudflare` and provide `AI_CLOUDFLARE_ACCOUNT_ID` and `AI_CLOUDFLARE_API_TOKEN` through the host's secret manager. Cloudflare receives draft text only after the user consents; review current provider terms, quotas, and account billing controls before enabling it. This project cannot guarantee that hosted usage stays within a provider's free allowance.

The readiness gate requires an authenticated user, explicit consent on each submission, bounded inputs, and per-account/provider rate limits (up to 10 requests per configured provider per day). A provider failure or malformed response does not approve or save the pledge. Its risk flags are best-effort triage only; every passing draft still requires trusted human review before community review. No authoritative policy source for Renais Gin or Emma Watson is configured, so the app does not claim personal or brand-value alignment. The optional coach also requires consent on each request. A configured provider may process submitted text under its own terms, so users are warned not to include sensitive personal information. The app does not fall back to another provider. Trusted-review access is granted explicitly through Django's `review_trusted_pledge` permission; no public figure's identity or participation is assumed.

Holiday images use a separate `HOLIDAY_IMAGE_PROVIDER` setting: `auto` (default) tries Cloudflare Workers AI FLUX.2 Klein 4B when credentials are configured, then a configured local image server; `cloudflare`, `local`, and `disabled` select one provider or keep the CSS-only fallback. FLUX.2 Klein 4B is Cloudflare's fast, current high-quality option and uses multipart requests for 1024x768 images. The configured provider generates a new picture for each uncached selected country, holiday, and prompt version. Prompts use the country, holiday, season, goodwill theme, and curated local details where available, while avoiding cultural mashups and claims that one tradition represents everyone. Generated images use grounded, photorealistic editorial scenes with the holiday activity, objects, and gathering as the main subject; sky-only and sky-dominant imagery is excluded. AI output is creative interpretation, not an authoritative depiction of a country's traditions. Images are cached by country, date, holiday, and prompt version to avoid repeat inference. Cloudflare uses the server-side `AI_CLOUDFLARE_ACCOUNT_ID` and `AI_CLOUDFLARE_API_TOKEN`; the local option expects an Automatic1111-compatible API at a loopback URL set with `HOLIDAY_IMAGE_LOCAL_URL` (for example `http://127.0.0.1:7860`). Never expose the Cloudflare token in browser code.

The holiday country defaults to a saved browser selection, then the user's profile, then Cloudflare's `CF-IPCountry` country code when the app is behind a trusted Cloudflare proxy, and finally the browser's preferred language region. The geolocation hint is country-level only; it is not used for authorization, and no external geolocation lookup, precise-location request, or MAC-address collection is performed. When the app is directly exposed, treat incoming `CF-IPCountry` as user-controlled and use it only as a display hint.

Cloudflare currently offers 10,000 Workers AI Neurons per day at no charge; paid accounts can bill for usage above that allowance, and other account workloads consume the same allocation. This app caps new Cloudflare holiday images at 50 per day and five generated images per user per hour, but cannot control usage outside this app. Check provider terms and usage before enabling image generation. Images are cached under `MEDIA_ROOT` and removed after 120 days by the optional daily Celery cleanup task. If no provider is configured, is unavailable, or reaches its limit, the page clearly identifies the locally styled scene as a placeholder rather than an AI-generated picture.

Optional Celery beat jobs refresh the stored movement-metrics snapshot hourly and delete AI rate-limit metadata older than 30 days. Install the pinned optional packages with `python -m pip install "celery[redis]==5.7.0" "redis==8.2.0"`. Jobs run only when an operator starts Redis, a Celery worker, and Celery beat; starting the Django app alone does not run background jobs. Set `CELERY_BROKER_URL` if Redis is not at its local default. Example commands from `renais_gin/`:

```bash
celery -A renais_gin worker --loglevel=INFO
celery -A renais_gin beat --loglevel=INFO
```

On Windows, use `celery -A renais_gin worker --pool=solo --loglevel=INFO`. These tasks do not call AI or send user communications.

## Quick start

The application and its domain tests use Python 3.12. Local SQLite is available only with `DJANGO_DEBUG=true`; non-debug settings require PostgreSQL with certificate-verifying TLS.

1. Create and activate a virtual environment:

   ```bash
   cd renais_gin
   python -m venv .venv
   # macOS/Linux
   source .venv/bin/activate
   # Windows PowerShell
   .\.venv\Scripts\Activate.ps1
   ```

2. Install the small runtime for the Django application:

   ```bash
   python -m pip install "Django==6.1.4" "Pillow==13.0.0" "qrcode==8.2"
   ```

   PDF report generation requires `reportlab` (`python -m pip install "reportlab==5.1.3"`). `requirements.txt` contains the pinned packages for active optional features and production runtimes; unused machine-learning, blockchain, and REST-framework libraries are intentionally excluded.

3. Configure local settings in the same shell:

   ```bash
   # macOS/Linux
   export DJANGO_SECRET_KEY="$(python -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())')"
   export DJANGO_DEBUG=true
   export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,testserver
   ```

   In Windows PowerShell:

   ```powershell
   $env:DJANGO_SECRET_KEY = python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
   $env:DJANGO_DEBUG = "true"
   $env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,testserver"
   ```

4. Apply migrations and start the development server:

   ```bash
   python manage.py migrate
   python manage.py runserver
   ```

   Open `http://127.0.0.1:8000/`. The dashboard requires an account; create one at `/signup/` or create an administrator with `python manage.py createsuperuser`.

The settings module reads environment variables directly; it does not load a `.env` file. Never use a development secret in production. A non-debug deployment must set `DJANGO_DB_ENGINE=postgresql` and `DJANGO_DB_NAME`, `DJANGO_DB_USER`, `DJANGO_DB_PASSWORD`, and `DJANGO_DB_HOST`. PostgreSQL connections default to `DJANGO_DB_SSLMODE=verify-full`; `verify-ca` is also accepted when the provider requires a private CA without hostname verification. Set `DJANGO_DB_SSLROOTCERT` for a provider CA bundle when needed. Unverified and plaintext TLS modes are rejected. Install the PostgreSQL driver from `requirements.txt` when using that database.

## Main routes

| Route | Access | Purpose |
|---|---|---|
| `/signup/` | Public | Create an account |
| `/accounts/login/` | Public | Sign in |
| `/` | Authenticated | View the user's bottles, pledges, and circles |
| `/register-bottle/` | Authenticated | Register an existing, unregistered bottle record |
| `/submit-pledge/<bottle_id>/` | Authenticated owner | Submit a pledge for a bottle registered to the account |
| `/ai/pledge-coach/` | Authenticated, POST + CSRF | Request optional, consent-based writing suggestions (provider must be configured) |
| `/api/goodwill/` | Authenticated, GET | Read a short, cached digest of public headlines, with USA edition and local pledge-focus ranking |
| `/validate-pledge/<pledge_id>/` | Authenticated reviewer | Review another account's pledge |
| `/circles/` | Authenticated | Browse community circles |
| `/api/metrics/` | Public, GET only | Read the stored metrics snapshot |

This is a Django server-rendered application, not a general REST API. There is no `/api/pledges/` endpoint.

## Tests and checks

Run the domain suite from `renais_gin/` using the isolated, in-memory test settings:

```bash
python manage.py test core --settings=renais_gin.test_settings --verbosity 2
python manage.py check --settings=renais_gin.test_settings
python manage.py makemigrations --check --dry-run --settings=renais_gin.test_settings
```

The domain suite also imports the optional Celery maintenance tasks; install `celery[redis]==5.7.0`, `redis==8.2.0`, and `reportlab==5.1.3` to run it locally. Neither Celery nor Redis is required just to run Django.

Run the standard-library security contract tests from the repository root:

```bash
python -m unittest discover -s renais_gin -p "test_settings_security.py" -v
python -m unittest discover -s renais_gin -p "test_api_security_contracts.py" -v
```

See [DEVELOPMENT.md](DEVELOPMENT.md) for development workflow, database configuration, test-data cautions, and contribution guidance. See [SECURITY.md](SECURITY.md) for security boundaries and reporting guidance.

## Project layout

```text
.
├── renais_gin/
│   ├── core/                 # Models, forms, views, templates, migrations, commands
│   ├── renais_gin/           # Django settings and URL configuration
│   ├── manage.py
│   ├── test_api_security_contracts.py
│   └── test_settings_security.py
├── .github/workflows/        # Domain and security contract checks
├── docs/                     # Project review records
├── DEVELOPMENT.md
├── SECURITY.md
├── pyproject.toml            # Ruff lint configuration
└── requirements.txt
```

## Database and transport safeguards

SQLite is permitted only with `DJANGO_DEBUG=true`. Every non-debug process must select `DJANGO_DB_ENGINE=postgresql` (or `postgres`) and provide database name, user, password, and host. PostgreSQL requires server-certificate verification (`verify-ca` or `verify-full`), defaulting to `verify-full` with hostname verification. Port and connection lifetime values are validated. HTTPS redirects and secure cookies remain enabled outside DEBUG; HSTS and reverse-proxy header trust are opt-in until the actual host and proxy configuration are verified. `DJANGO_HSTS_SECONDS` must be a non-negative integer; malformed and negative values fail startup. The current green CI run is not a production deployment approval.

## Status and license

This repository is an independently maintained demonstration. It does not establish product authenticity, environmental outcomes, financial rewards, or endorsement by a brand or supplier. See [LICENSE](LICENSE) for the GNU Affero General Public License version 3.

## Tech stack

Python 3.12 · Django 6.1.4 · Celery · Jekyll demo site.

## Contributing

Issues and pull requests are welcome. Keep changes small and reviewed, preserve historical/archival material unless a change explicitly targets it, never commit secrets or real `.env` values (use the example env file where one exists), and run the repository's existing checks before opening a pull request.

## License

Licensed under the [AGPL-3.0](LICENSE) license — see the `LICENSE` file for the full text.

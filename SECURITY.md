# Security policy

Renais Gin is a prototype, not a production-verified service. It does not independently verify bottle provenance, pledge outcomes, impact claims, or user identity. It does not process payments or interact with a blockchain. Its optional AI feature is disabled by default.

## Reporting a vulnerability

Do not disclose exploitable details in a public issue. If GitHub private vulnerability reporting is enabled for this repository, use the repository's **Report a vulnerability** flow. Otherwise, contact the repository maintainers privately through GitHub and include:

- Affected commit, route, or component
- Preconditions and a concise reproduction
- Potential impact and any safe mitigation

Please avoid accessing or modifying data that is not yours. This project has no published response-time guarantee.

## Deployment secrets and settings

The Django application requires a non-empty `DJANGO_SECRET_KEY` of at least 50 characters with at least 5 distinct characters and fails at startup if the key is absent or weak. Generate a unique high-entropy key for each environment with `python -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())'`, store it in a secrets manager, and never commit it.

| Variable | Requirement |
|---|---|
| `DJANGO_SECRET_KEY` | Required; 50+ characters and 5+ distinct characters. Generate a unique key per environment and rotate it if exposed. |
| `DJANGO_SECRET_KEY_FALLBACKS` | Optional comma-separated previous keys (each 50+ characters, 5+ distinct) used only to verify data signed before a planned rotation. Never list a publicly exposed/compromised key. Remove entries once old sessions/tokens have expired. |
| `DJANGO_DEBUG` | Defaults to `false`; accepted values are `true`/`false`, `yes`/`no`, `on`/`off`, and `1`/`0`. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames; explicitly set production hosts. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Optional comma-separated trusted origins for deployments that need them. |
| `DJANGO_DB_*` | SQLite is permitted only with `DJANGO_DEBUG=true`. Non-debug deployments must select `postgresql`/`postgres`, provide database name, user, password, and host, and verify the server certificate with `verify-ca` or `verify-full` (default `verify-full`). `DJANGO_DB_SSLROOTCERT` may specify the provider CA bundle. |
| `DJANGO_TRUST_PROXY` | Defaults to false. Set true only when a trusted reverse proxy controls `X-Forwarded-Proto`. |
| `DJANGO_HSTS_SECONDS` | Defaults to 0 until the production domain and HTTPS are verified; must be a non-negative integer. |
| `DJANGO_HSTS_INCLUDE_SUBDOMAINS` | Defaults to false; enable only after every covered subdomain is HTTPS-ready. |
| `DJANGO_HSTS_PRELOAD` | Defaults to false; do not enable without a deliberate domain-wide preload review. |
| `AI_PROVIDER` | Defaults to `disabled`; may be set to `ollama` or `cloudflare` to enable the optional pledge-writing coach. |
| `AI_OLLAMA_BASE_URL` / `AI_OLLAMA_MODEL` | Ollama endpoint and model; non-loopback HTTP endpoints are rejected. Review model licensing and protect any remote endpoint. |
| `AI_CLOUDFLARE_ACCOUNT_ID` / `AI_CLOUDFLARE_API_TOKEN` | Required only for the optional Cloudflare provider. Store the token in a secret manager, restrict its permissions, and review provider terms, quotas, and billing limits. |
| `HOLIDAY_IMAGE_PROVIDER` | Defaults to `auto`; uses configured Cloudflare image generation, then a configured local image server. Set to `cloudflare`, `local`, or `disabled` to select explicitly. |
| `HOLIDAY_IMAGE_LOCAL_URL` | Optional Automatic1111-compatible API base URL. HTTP is accepted only for loopback hosts; never expose this endpoint publicly without independent authentication and controls. |
| `CELERY_BROKER_URL` | Optional Redis broker URL used only when Celery worker/beat processes are started. |

With `DEBUG` disabled, the settings require PostgreSQL and reject SQLite, require certificate-verified PostgreSQL TLS, and enable HTTPS redirection, secure session and CSRF cookies, and baseline response headers. HSTS remains off until the production domain and covered subdomains are verified. A production deployment must still provide correct TLS termination, host configuration, trusted origins, database configuration, static/media storage, backups, monitoring, and operational review. The repository does not provide a complete production deployment.

The root `.env.example` contains placeholders, not usable secrets. The app reads environment variables directly and does not load a `.env` file automatically. Do not reuse production credentials in local development.

## Historical credential exposure

A historical default-branch settings file contained a hard-coded Django signing key. Treat it as compromised: rotate it in every environment where it may have been used. Removing a secret from the current tree—or rewriting Git history—does not revoke it. Repository history may still contain prior copies.

### Rotating the signing key (issue #11 runbook)

1. Generate a fresh key (command above). Never reuse the historical key.
2. In the host's secret manager (e.g. Render → service → Environment), set `DJANGO_SECRET_KEY` to the fresh key. Do **not** put the historical/compromised key in `DJANGO_SECRET_KEY_FALLBACKS` — a fallback stays valid for verification, so anyone who read the public history could still forge signed data. Sessions/tokens signed with the compromised key ending (users sign in again) is the intended security outcome.
3. Redeploy and verify the health-check route and a fresh sign-in.
4. For a future *planned* rotation where the old key was never exposed: move the old key to `DJANGO_SECRET_KEY_FALLBACKS`, set the new `DJANGO_SECRET_KEY`, redeploy, then delete the fallback after the longest session/token lifetime has passed.

## Application and data boundaries

- Pledge text is not algorithmically judged for authenticity. Form length checks are not fraud detection or proof of authenticity. Community voting is account-based and cannot establish unique real-world voters.
- Bottle and terroir fields are stored as supplied. Generated QR codes encode record data but do not authenticate a product.
- Approval changes a pledge's status; it does not issue a rebate. Metric fields are database aggregates, not verified impact or payment records.
- PDF upload checks the 10 MiB size limit, file extension, and `%PDF-` header. These checks do not scan for malware or guarantee that a document is safe to open. Treat uploaded files as untrusted.
- Avoid entering sensitive personal information in pledge, circle, or product data. Use synthetic data for development and tests.
- AI writing suggestions are opt-in per request, require authentication and CSRF protection, and are not used to approve/reject pledges or verify impacts. When Cloudflare is configured, submitted draft text is sent to that provider; the operator must review current terms and billing controls. Prompts and completions are not saved by this application, though provider-side handling follows provider terms. Rate-limit metadata contains the account, feature, provider, timestamp, and aggregate daily counters; the optional cleanup job deletes it after 30 days, but that job must be configured and running.
- AI output is untrusted. Pledge suggestions are rendered as text; generated holiday images are validated as bounded JPEG/PNG files and displayed only as images. Neither is used in authorization or consequential decisions.
- The holiday-aware dashboard uses a country selected from the saved profile or browser locale, or a user override stored in browser `localStorage`. Only the country code and client-local date are sent to this application's authenticated endpoint; no precise location is collected. If Cloudflare image generation is configured, the public holiday name, country code, and fixed decorative prompt are sent to Cloudflare; account details and pledge content are not included. Requests are CSRF-protected and capped at 50 new Cloudflare images per day and five generated images per user per hour. This application cap cannot account for other Workers AI use on the same Cloudflare account or prevent paid-account overages outside the app.
- Holiday images are cached as shared public-holiday artwork under `MEDIA_ROOT`; the daily optional maintenance task removes files and records older than 120 days. Keep media storage protected against untrusted writes and backups, and configure the cleanup task in deployments that enable image generation.

For local development, set a fresh local-only `DJANGO_SECRET_KEY`, set `DJANGO_DEBUG=true`, and allow only local/test hosts such as `localhost`, `127.0.0.1`, and `testserver`.

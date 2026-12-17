# Free test deployment: Koyeb + Neon

This guide keeps the GitHub Pages demonstration unchanged and deploys the Django application as a separate HTTPS service.

> **Free-tier warning:** Koyeb's free instance is intended for evaluation and hobby projects (512 MB RAM, 0.1 vCPU, 2 GB SSD, one free instance per organization). Neon Free currently includes 100 compute-hours and 1 GB of Postgres storage per project, with compute scaling to zero after five minutes idle. These plans are useful for testing, not a production availability guarantee. Review the live limits before deploying.

## Architecture

- GitHub Pages continues to serve the existing static demo.
- Koyeb runs the Django application and its Alexa OAuth endpoints.
- Neon stores the Django relational data, including user and Alexa authorization records.

Do not create a Koyeb PostgreSQL database for this setup: its free database allowance is limited to five active hours. Use Neon instead.

## 1. Create the Neon database

1. Sign in to Neon and create a project (choose a region close to your Koyeb region).
2. Create or use the project's primary branch and database.
3. Open **Connect** and select the database and role.
4. Copy the **direct** PostgreSQL connection string for migrations. Keep it private. It has this general form:

   `postgresql://ROLE:PASSWORD@HOST/DBNAME?sslmode=require&channel_binding=require`

5. Split the connection string into the database name, role/user, password, and host. Use port `5432`. The app's production settings require certificate-verifying TLS; configure `DJANGO_DB_SSLMODE=verify-full`. Neon supports `verify-full`.

Use the direct (non-pooler) hostname for this single-instance deployment because the startup command applies migrations. A pooled endpoint can be considered later if request concurrency grows.

## 2. Deploy the Django service to Koyeb

1. Sign in to Koyeb and choose **Create Web Service**.
2. Select **GitHub**, connect the GitHub account if prompted, and choose `schillgc/Renais-Gin`.
3. Deploy the `master` branch after this deployment PR has been merged.
4. Keep **Buildpack** selected.
5. Set the Run command to:

   `sh scripts/start-web.sh`

6. Expose port `8000` using HTTP.
7. Choose the free instance in Washington, D.C. (if available for your organization).
8. Add the environment variables below, then deploy.

The root `requirements.txt`, `.python-version`, and Procfile are already configured for the repository. The startup script collects static files, applies migrations, and starts Gunicorn. The service binds to Koyeb's `PORT` environment variable.

## 3. Koyeb environment variables

Set these in the Koyeb service's **Environment variables and files** section. Use Koyeb's public-domain variable interpolation for `DJANGO_ALLOWED_HOSTS`.

| Variable | Value |
|---|---|
| `DJANGO_DEBUG` | `false` |
| `DJANGO_SECRET_KEY` | Generate a unique Django key; never reuse a development key |
| `DJANGO_ALLOWED_HOSTS` | `{{ KOYEB_PUBLIC_DOMAIN }}` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://{{ KOYEB_PUBLIC_DOMAIN }}` |
| `DJANGO_SECURE_SSL_REDIRECT` | `false` |
| `DJANGO_SESSION_COOKIE_SECURE` | `true` |
| `DJANGO_CSRF_COOKIE_SECURE` | `true` |
| `DJANGO_TRUST_PROXY` | `false` |
| `DJANGO_DB_ENGINE` | `postgresql` |
| `DJANGO_DB_NAME` | Database name copied from Neon |
| `DJANGO_DB_USER` | Neon role |
| `DJANGO_DB_PASSWORD` | Neon role password |
| `DJANGO_DB_HOST` | Neon endpoint hostname (without port or path) |
| `DJANGO_DB_PORT` | `5432` |
| `DJANGO_DB_SSLMODE` | `verify-full` |
| `DJANGO_DB_CONN_MAX_AGE` | `60` |
| `ALEXA_OAUTH_REQUIRE_PKCE` | `true` |

The Koyeb edge terminates TLS. Its documented edge headers include `X-Forwarded-For` and `X-Forwarded-Host`, but do not document `X-Forwarded-Proto`; therefore this configuration does not tell Django to trust that header. The `.app` top-level domain is on the browser HSTS preload list, so browsers upgrade the Koyeb service hostname to HTTPS. Alexa's authorization and token URLs must also be entered with explicit `https://`.

Set `DJANGO_SECURE_SSL_REDIRECT=false` only for the Koyeb `.koyeb.app` hostname under this documented TLS/HSTS setup. Do not reuse that setting for a different hosting provider or a custom domain without reviewing proxy HTTPS detection. Keep secure session and CSRF cookies enabled.

Generate a Django secret locally with:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Never paste real secrets into source files, GitHub Actions variables, or chat.

## 4. Enable Alexa account linking

After Koyeb deploys, copy the public hostname it assigns, for example `your-service-your-org.koyeb.app`.

In Alexa Developer Console → your skill → **Build → Account Linking**, configure:

| Alexa field | Value |
|---|---|
| Account linking | Enabled |
| Grant type | Authorization Code Grant |
| PKCE | Enabled, S256 |
| Authorization URI | `https://YOUR-KOYEB-HOST/alexa/oauth/authorize/` |
| Access Token URI | `https://YOUR-KOYEB-HOST/alexa/oauth/token/` |
| Client ID | `renais-gin-alexa-prod` |
| Client secret | Generate a unique secret and store the same value in Koyeb |
| Client authentication | Send client credentials in the token request body |
| Scopes | Leave blank initially |

Generate the Alexa secret using:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Add the matching values to Koyeb:

- `ALEXA_OAUTH_CLIENT_ID=renais-gin-alexa-prod`
- `ALEXA_OAUTH_CLIENT_SECRET=<the generated secret>`
- `ALEXA_OAUTH_REDIRECT_URIS=<every exact Alexa Redirect URL, comma-separated>`
- `ALEXA_OAUTH_REQUIRE_PKCE=true`

Copy every regional URL from Alexa's **Alexa Redirect URLs** field exactly. These are callback URLs supplied by Amazon; they are not your Koyeb authorization or token URLs. Save the Alexa configuration and redeploy Koyeb after adding these variables.

## 5. Verify the deployment

1. Open `https://YOUR-KOYEB-HOST/` and confirm the Django app loads.
2. Visit `https://YOUR-KOYEB-HOST/accounts/login/` and `/signup/`.
3. Confirm login, logout, and CSRF-protected forms work over HTTPS.
4. Confirm Koyeb logs show successful `collectstatic`, migrations, and Gunicorn startup.
5. In Alexa Developer Console, test account linking using an existing Renais-Gin account.
6. Confirm consent, authorization-code exchange, refresh, and unlink/revoke flows.

## Storage limitation before real use

Koyeb's free service has no persistent application disk. This app stores uploaded PDFs, generated reports, bottle QR images, and generated holiday images through Django's default file storage. Those files can disappear when the service restarts or redeploys. Neon protects relational records, but it does not store these files.

This deployment is suitable for testing login and Alexa OAuth with non-production data. Before using document uploads, generated reports, or other media with important data, configure durable S3-compatible object storage (for example, Cloudflare R2) and migrate Django's default media storage. Do not treat the free instance as a production service for valuable user files.

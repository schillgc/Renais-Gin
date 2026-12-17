# Free test deployment: Render + Neon

This guide deploys the Django application as a separate HTTPS backend while leaving the GitHub Pages demo where it is.

> **Free-tier warning:** Render explicitly says not to use its free instances for production. Free web services spin down after 15 minutes without inbound traffic; the next request takes about a minute to wake. Free web services also have ephemeral filesystems, and any file changes are lost after restart, redeploy, or spin-down. They share 750 free instance-hours per workspace each month. Neon Free includes 100 projects, 10 branches per project, 100 CU-hours, 1 GB database storage, and 5 GB egress per project. Treat this as a development/test deployment, not a reliable production endpoint for Alexa users or valuable documents.

## Architecture

- GitHub Pages continues serving the static browser demo.
- Render runs Django and the Renais-Gin OAuth authorization/token endpoints.
- Neon provides persistent PostgreSQL storage for application and Alexa account-link records.
- This setup does not yet provide durable storage for uploaded PDFs, generated reports, QR images, or generated holiday artwork. Render's free filesystem is temporary. Do not use those media features with irreplaceable files until S3-compatible object storage is configured.

## 1. Create the Neon PostgreSQL database

1. Sign in to Neon and create a PostgreSQL project. Choose the US East / Ohio region if available to keep it close to the Render Ohio service.
2. Create or use the default branch, database, and role.
3. Open **Connect**. Select the intended branch, database, and role, and copy the direct connection string (not the pooled URL for first deployment).
4. The connection string has a structure similar to:

   `postgresql://ROLE:PASSWORD@HOST/DBNAME?sslmode=require`

5. In the Render Blueprint setup form, split this connection string into the following values:
   - `DJANGO_DB_NAME`: database name
   - `DJANGO_DB_USER`: role/user
   - `DJANGO_DB_PASSWORD`: role password
   - `DJANGO_DB_HOST`: hostname only, with no scheme, port, or path

The service configures port `5432` and certificate-verifying TLS with `verify-full`. Neon connection details are under its **Connect** dialog. Do not paste the full connection string into the repository or a public issue.

## 2. Create the Render service from the Blueprint

1. Sign in to Render.
2. Open **Blueprints** and choose **New Blueprint Instance**.
3. Connect GitHub if prompted and select `schillgc/Renais-Gin`.
4. First merge the deployment pull request into `master`. Then select `master` as the Blueprint's source branch; both `render.yaml` and the startup script must be present on the service's configured branch.
5. Review the Blueprint named `renais-gin-alexa-oauth`. It creates one Python web service on Render's Free plan in Ohio; it does not create a Render Postgres database.
6. When prompted, enter the four Neon values listed above and a new `DJANGO_SECRET_KEY` generated locally with Django's key generator (the project validates for at least 50 characters).
7. Apply the Blueprint and inspect the first deploy logs.

The committed startup command runs `collectstatic`, applies database migrations, and starts Gunicorn bound to Render's assigned `PORT`. The root `requirements.txt` and `.python-version` keep the deployment aligned with the tested Python 3.12 dependency set.

The expected service URL is:

`https://renais-gin-alexa-oauth.onrender.com`

If Render assigns a different hostname, update `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS` in the service environment before testing.

## 3. Environment variables

The Blueprint sets the following baseline values:

| Variable | Value |
|---|---|
| `DJANGO_DEBUG` | `false` |
| `DJANGO_SECRET_KEY` | Generate locally with Django's `get_random_secret_key()` and enter it as a secret |
| `DJANGO_ALLOWED_HOSTS` | `renais-gin-alexa-oauth.onrender.com` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://renais-gin-alexa-oauth.onrender.com` |
| `DJANGO_TRUST_PROXY` | `true` |
| `DJANGO_DB_ENGINE` | `postgresql` |
| `DJANGO_DB_PORT` | `5432` |
| `DJANGO_DB_SSLMODE` | `verify-full` |
| `DJANGO_DB_CONN_MAX_AGE` | `60` |
| `ALEXA_OAUTH_CLIENT_ID` | `renais-gin-alexa-prod` |
| `ALEXA_OAUTH_REQUIRE_PKCE` | `true` |

Render prompts for the Django secret and Neon database name, username, password, and hostname. Generate the Django key with `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`; enter it only in Render's secret field. Keep the key and database credentials in Render's environment settings; never add them to Git.

Render terminates inbound TLS at its load balancer and forwards traffic to the service over HTTP. This deployment trusts the forwarded HTTPS indicator so Django can correctly enforce HTTPS redirects, secure cookies, and CSRF checks. Keep this setting for Render's managed proxy; do not copy it to a different host without verifying that host's proxy strips and sets the forwarded header safely.

## 4. Configure Alexa account linking

After the Render service is live:

1. Open Alexa Developer Console → your Renais-Gin skill → **Build → Account Linking**.
2. Enable account linking and choose **Authorization Code Grant**.
3. Enable PKCE and choose **S256**.
4. Set the authorization URL to `https://renais-gin-alexa-oauth.onrender.com/alexa/oauth/authorize/`.
5. Set the access token URL to `https://renais-gin-alexa-oauth.onrender.com/alexa/oauth/token/`.
6. Set client ID to `renais-gin-alexa-prod`.
7. Generate an Alexa client secret locally and enter it in the Alexa console.
8. Choose client authentication that sends client credentials in the token request body (Renais-Gin also accepts HTTP Basic).
9. Leave scopes blank initially.
10. Copy **every** regional URL from Alexa's **Alexa Redirect URLs** field.

Then add these variables to the Render service:

- `ALEXA_OAUTH_CLIENT_ID=renais-gin-alexa-prod`
- `ALEXA_OAUTH_CLIENT_SECRET=<the generated client secret>`
- `ALEXA_OAUTH_REDIRECT_URIS=<all exact regional Alexa Redirect URLs, separated by commas>`
- `ALEXA_OAUTH_REQUIRE_PKCE=true`

The Alexa OAuth integration stays disabled until the client ID, secret, and exact redirect URI allowlist are all configured. Do not substitute the Render authorization/token URLs for Alexa's callback URLs.

Generate the secret locally with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Do not put this secret in GitHub, this documentation, or chat.

## 5. Verify the deployment

1. Open `https://renais-gin-alexa-oauth.onrender.com/accounts/login/` and confirm the Django login page loads.
2. Open `/signup/` and confirm the signup page loads.
3. Confirm the Render logs show successful static collection, migrations, and Gunicorn startup.
4. Test login/logout and a CSRF-protected form.
5. After configuring Alexa, use the Alexa app's Link Account action with an existing Renais-Gin account.
6. Test consent, authorization-code exchange, refresh rotation, and unlink/revoke behavior.

Free Render services sleep after inactivity, so the first Alexa link may take around a minute to wake the backend. This can make account linking feel unreliable. For a public Alexa skill, upgrade the web service to an always-on plan before inviting users.

## 6. Media storage and production readiness

The Django app stores QR images, user-uploaded PDFs, generated reports, and holiday images through Django's default file storage. Render Free has no persistent disk. Files created on that filesystem disappear when the service restarts, redeploys, or spins down. PostgreSQL preserves relational records, not uploaded file bytes.

Before using those features with important data, configure S3-compatible object storage and set Django's default file storage to use it. Neon offers S3-compatible Object Storage, but this repository's current deployment branch does not provision or configure an object-storage bucket. Do not assume the database project alone protects media files.

The Free service is only a test backend. Before production, use an always-on Render plan and durable object storage, then test the Alexa flow again with the exact production hostname.

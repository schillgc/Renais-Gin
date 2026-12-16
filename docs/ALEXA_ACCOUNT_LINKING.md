# Alexa account linking for Renais Gin

This integration lets each person link their own Renais Gin user account from the Alexa app. It uses the person's existing Renais Gin credentials on the website; it does not use their Amazon password and does not create or publish an Alexa skill.

## Deployment settings

Deploy Django on a public HTTPS domain and run the database migration. Create an OAuth client for the Alexa skill, then place these values in the hosting provider's secret manager:

- ALEXA_OAUTH_CLIENT_ID: client ID configured for the skill.
- ALEXA_OAUTH_CLIENT_SECRET: client secret configured for the skill.
- ALEXA_OAUTH_REDIRECT_URIS: comma-separated exact HTTPS URLs in the Alexa Developer Console's Alexa Redirect URLs field. Include every regional redirect URL Alexa may send.
- ALEXA_OAUTH_REQUIRE_PKCE=true: keep the secure default.
- ALEXA_OAUTH_ALLOWED_SCOPES: optional space- or comma-separated allowlist for the scopes configured for the skill.

The server stays disabled unless the client ID, secret, and redirect allowlist are all present. Each redirect URL is exact-match checked; wildcards and arbitrary return URLs are not accepted.

## Alexa Developer Console

Open the skill and navigate to Build → Account Linking. Configure:

| Setting | Value |
|---|---|
| Enable account linking | On |
| Authorization grant type | Authorization Code Grant |
| PKCE authorization | Enabled, SHA-256 (S256) |
| Authorization URI | https://YOUR-DOMAIN/alexa/oauth/authorize/ |
| Access Token URI | https://YOUR-DOMAIN/alexa/oauth/token/ |
| Client ID / secret | Same values as ALEXA_OAUTH_CLIENT_ID and ALEXA_OAUTH_CLIENT_SECRET |
| Client authentication | Send client credentials in the token request body; HTTP Basic is also supported |
| Alexa Redirect URLs | Copy every regional URL into ALEXA_OAUTH_REDIRECT_URIS |

Enable the standard website/browser account-linking flow. The authorization endpoint uses the existing Renais Gin login screen when a person is not already signed in.

## User flow

1. A person chooses Link Account for the Renais Gin skill in the Alexa app.
2. Alexa opens the authorization endpoint with its client ID, state, redirect URI, and PKCE challenge.
3. The person signs in to their existing Renais Gin account.
4. Renais Gin shows an explicit consent screen. Only the Approve Alexa access action creates an authorization code.
5. Alexa exchanges the single-use code and PKCE verifier for an access token and rotating refresh token.
6. Alexa includes the bearer access token in skill requests. The token identifies the Renais Gin account that approved the link.

Users can inspect or revoke the connection at Alexa link in the authenticated Renais Gin navigation.

## Skill-side token lookup

Alexa supplies the linked-service token in the skill request JSON at `context.System.user.accessToken`, not in the HTTP Authorization header. A skill handler running in this Django service can resolve that token with the helper below:

~~~python
from core.alexa_oauth import get_user_for_alexa_access_token

def handle_alexa_request(request_envelope):
    context = request_envelope.get("context") or {}
    system = context.get("System") or {}
    alexa_user = system.get("user") or {}
    access_token = alexa_user.get("accessToken")
    user = get_user_for_alexa_access_token(access_token)
    if user is None:
        # Reject the request or return an Alexa account-link card.
        ...
    # The returned user is the Renais Gin account linked by this Alexa user.
    ...
~~~

No Alexa skill request handler/Lambda is included in this repository yet. If the skill runtime is hosted separately, implement token introspection in trusted server-side infrastructure rather than exposing the token database or logging bearer tokens.

## Security behavior

- Authorization codes expire after five minutes and are single-use.
- PKCE uses SHA-256; missing or incorrect verifiers are rejected.
- Access tokens expire after one hour; refresh tokens expire after one year and rotate on successful refresh.
- Only token hashes are stored. Raw codes, access tokens, refresh tokens, and client secrets are not persisted.
- Token responses use Cache-Control: no-store.
- Only the machine-to-machine token endpoint is CSRF-exempt. Browser authorization and unlink forms retain CSRF protection.
- Users explicitly approve access and can revoke the link from their own account.
- Redirect URLs are exact-match allowlisted.

Before launch, test linking and unlinking with the Alexa app and a development skill, verify all regional redirect URLs, and ensure the skill rejects missing, expired, revoked, or invalid bearer tokens.

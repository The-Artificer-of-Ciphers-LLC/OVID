# How to configure OAuth and authentication

This guide shows you how to configure OVID's OAuth sign-in providers, `OVID_ENV`, Apple key rotation, and optional IndieAuth support.

OVID supports four **headline** sign-in providers — **GitHub**, **Google**, **Apple**, and **Mastodon** — plus opt-in **IndieAuth**. Every provider activates only when its environment variables are present.

!!! danger "Breaking change on upgrade — `OVID_ENV` is now required"
    Existing self-hosted instances **must** set `OVID_ENV` (`development` or `production`) before the API will boot. This guarantees the IndieAuth localhost bypass is structurally unreachable in production.

---

## The `OVID_ENV` requirement (required)

`OVID_ENV` declares the deployment environment. It has **no default** — the API refuses to boot until an operator sets it explicitly. This fail-fast mirrors the existing `OVID_SECRET_KEY` behavior so that "someone forgot to flip the dev bypass off in production" is structurally impossible.

| Variable | Accepted values | Behavior |
|----------|-----------------|----------|
| `OVID_ENV` | `development`, `production` | Required. Any other value (or unset) causes the API to raise a `RuntimeError` at import time and **refuse to boot**. |

Behavioral effects:

- **`OVID_ENV=development`** — the IndieAuth localhost bypass is permitted (`validate_url(..., allow_localhost=True)`), so you can point IndieAuth at `http://localhost` endpoints while developing.
- **`OVID_ENV=production`** — the localhost bypass is disabled by construction. `ALLOW_LOCALHOST_BYPASS` is derived solely from `OVID_ENV` and is always `False` in production; an explicit import-time invariant assertion enforces this.
- **Unset or unrecognized** — the API raises at import time and does not start. There is no silent fallback.

!!! warning "Upgrading an existing deployment"
    Set `OVID_ENV` in every compose file / environment before upgrading:

    - `docker-compose.yml` (dev) → `OVID_ENV=development`
    - `docker-compose.test.yml` (CI/test) → `OVID_ENV=development`
    - `docker-compose.prod.yml` (production) → `OVID_ENV=production`

    A production deployment that omits `OVID_ENV` will fail to start rather than run with an unsafe default.

---

## Provider environment variables

All provider variables are read from the environment (via `.env` or your compose file). Names below match the code exactly (`api/app/auth/config.py`, `api/app/auth/routes.py`).

| Provider | Variables | Required for that provider |
|----------|-----------|----------------------------|
| GitHub | `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | Both |
| Google | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Both |
| Apple | `APPLE_CLIENT_ID`, `APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY` | **All four** — setting only a subset or an invalid PEM raises `RuntimeError` at boot |
| Mastodon | *(none — dynamic per-instance registration)* | — |
| IndieAuth | `OVID_ENABLE_INDIEAUTH` | Opt-in flag only |

Supporting variables:

| Variable | Purpose |
|----------|---------|
| `OVID_SECRET_KEY` | Required. Signs OVID's own session JWTs. The API refuses to boot without it. |
| `OVID_ENV` | Required. See [above](#the-ovid_env-requirement-required). |
| `OVID_API_URL` | Public base URL of this API (default `http://localhost:8000`). Used to construct each provider's OAuth **redirect URI**. |
| `OVID_WEB_URL` | Public base URL of the Web UI (used for post-login redirects and client links). |

Each provider's OAuth **redirect (callback) URI** is `{OVID_API_URL}/v1/auth/<provider>/callback`, for example:

- GitHub: `http://localhost:8000/v1/auth/github/callback`
- Google: `http://localhost:8000/v1/auth/google/callback`
- Apple: `http://localhost:8000/v1/auth/apple/callback`
- Mastodon: `http://localhost:8000/v1/auth/mastodon/callback`

In production, set `OVID_API_URL` to your public HTTPS URL (e.g. `https://api.oviddb.org`) so the redirect URIs you register with each provider match what OVID sends.

!!! danger "`web_redirect_uri` hosts must be listed in `CORS_ORIGINS` (except CLI loopback)"
    Every `*_login` endpoint accepts an optional `web_redirect_uri` query param so a
    browser client can receive a single-use 60-second `?code=...` (never a raw JWT) and
    exchange it via `POST /v1/auth/exchange` for an `HttpOnly` `ovid_session` cookie.
    OVID validates that URL's **host** against `CORS_ORIGINS` (which defaults to
    `http://localhost:3000` when unset) and unconditionally allows `http://127.0.0.1:<port>`
    for the `ovid login` CLI listener. Any unlisted host or `*` wildcard rejects with
    `400 invalid_redirect_uri`. Add your frontend origin(s) to `CORS_ORIGINS`.

---

## Per-provider registration

### GitHub OAuth App

1. Go to **GitHub → Settings → Developer settings → OAuth Apps → New OAuth App** (`https://github.com/settings/developers`).
2. Set **Homepage URL** to your OVID web URL and **Authorization callback URL** to `{OVID_API_URL}/v1/auth/github/callback`.
3. Register the app and copy the **Client ID** and generate a **Client secret**.
4. Set the env vars:

   ```bash
   GITHUB_CLIENT_ID=Iv1.xxxxxxxxxxxx
   GITHUB_CLIENT_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   ```

OVID requests the `user:email read:user` scope. The `user:email` scope is required so OVID can read the **verified primary email** from `GET /user/emails` — the verified-email signal used for safe account linking. No additional scope configuration is needed.

### Google Cloud OAuth Client

1. In the **Google Cloud Console → APIs & Services → Credentials**, create an **OAuth client ID** of type **Web application**.
2. Add `{OVID_API_URL}/v1/auth/google/callback` to **Authorized redirect URIs**.
3. Copy the **Client ID** and **Client secret**.
4. Set the env vars:

   ```bash
   GOOGLE_CLIENT_ID=xxxxxxxxxxxx.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=xxxxxxxxxxxxxxxxxxxxxxxx
   ```

OVID uses Google's OpenID Connect discovery document (`https://accounts.google.com/.well-known/openid-configuration`) with the `openid email profile` scope. The ID token — including the `email_verified` claim — is verified by authlib's OIDC client; OVID does not hand-roll ID-token verification.

### Apple Sign-In (Service ID + Key)

!!! tip "Step-by-step walkthrough"
    For a click-by-click setup guide (Apple Developer portal, base64 `.p8` encoding, Docker Compose recreate, and live verification), see [How to enable Sign in with Apple](apple-signin-setup.md).

Apple requires four coordinated values. Configure them in the [Apple Developer](https://developer.apple.com/account/resources) portal:

1. Create an **App ID** (or use an existing one) with **Sign in with Apple** enabled.
2. Create a **Services ID** — its identifier becomes your `APPLE_CLIENT_ID`. Configure its **Return URL** to `{OVID_API_URL}/v1/auth/apple/callback`.
3. Note your **Team ID** (`APPLE_TEAM_ID`) from the top-right of the developer portal.
4. Create a **Key** with **Sign in with Apple** enabled, then **download the `.p8` private key file** (Apple lets you download it only once). Record the **Key ID** (`APPLE_KEY_ID`).
5. Set the env vars:

   ```bash
   APPLE_CLIENT_ID=com.example.ovid.service
   APPLE_TEAM_ID=ABCDE12345
   APPLE_KEY_ID=FGHIJ67890
   # The .p8 contents — either raw PEM text, or base64-encoded PEM:
   APPLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----"
   ```

`APPLE_PRIVATE_KEY` accepts either the PEM text directly or a base64-encoded PEM (OVID detects and decodes base64 automatically). Set **all four** variables together — configuring only a subset (or a malformed PEM) raises `RuntimeError` at boot.

Apple's OAuth `client_secret` is itself a short-lived ES256 JWT that OVID **regenerates on every token exchange** (see the [Apple client-secret rotation](#apple-key-rotation-runbook) section) — you never store or manually rotate a client secret.

### Mastodon (automatic per-instance registration)

Unlike the other three providers, **Mastodon requires no manual app registration.** When a user signs in with a Mastodon instance for the first time, OVID dynamically registers an OAuth app on that instance via `POST https://<instance>/api/v1/apps` and caches the resulting client credentials in its database (`MastodonOAuthClient`). There are no `MASTODON_*` environment variables.

Because the instance URL is user-supplied, OVID validates it against SSRF before making any outbound request — see [Mastodon SSRF posture](#mastodon-ssrf-posture-and-the-httpx-note) below.

---

## Apple key rotation runbook

Apple's `client_secret` is a JWT minted from your `.p8` key with a **~5-minute (`exp = now + 300s`) lifetime, regenerated on every token exchange**. Per-exchange regeneration *is* the automated rotation of the client secret — there is no long-lived secret to rotate.

Rotating the underlying **`.p8` signing key** (for example, if the key is compromised or you follow a periodic rotation policy) is a simple ops step with **no code change**:

1. In the Apple Developer portal, create a **new Key** with **Sign in with Apple** enabled and download its `.p8` file. Note the new **Key ID**.
2. Update the two env vars on the API host:

   ```bash
   APPLE_KEY_ID=<new key id>
   APPLE_PRIVATE_KEY=<new .p8 PEM or base64-encoded PEM>
   ```

3. Restart the API (e.g. `docker compose restart api`).

On the next token exchange, `generate_apple_client_secret()` rebuilds the client-secret JWT from the current env values — the new key takes effect immediately. Once traffic confirms the new key works, **revoke the old key** in the Apple Developer portal.

!!! note "In-app multi-key rotation is deferred"
    OVID uses a single configured `.p8` key. In-app rotation with an overlapping-`kid` window is intentionally deferred; the runbook above is the supported rotation path.

---

## Mastodon SSRF posture and the `httpx` note

### SSRF validation & IP-pinning

`validate_mastodon_domain()` resolves the user-supplied Mastodon domain dual-stack (IPv4 + IPv6) via `socket.getaddrinfo()`, rejects private/loopback/link-local/multicast/reserved addresses, and returns a **pinned IP** (`(domain, pinned_ip)`). `get_or_register_client()` and the OAuth callback connect directly to `https://{pinned_ip}/...` with explicit `Host` and TLS `sni_hostname` headers and `follow_redirects=False`, preventing DNS-rebinding TOCTOU and open redirects.

(OVID uses `httpx` directly for Mastodon OAuth to match the rest of the async API stack rather than pulling `requests` via `Mastodon.py`. IndieAuth callbacks use the same SSRF IP-pinning guard, and browser form-POST redirects return `303 See Other` with `Cache-Control: no-store` on `/v1/auth/*` — see [API Reference](api-reference.md) for wire details.)

---

## IndieAuth (opt-in, disabled by default)

IndieAuth is **not** one of the four headline providers. Its routes are **disabled by default** and return `404` unless an operator explicitly opts in.

To enable IndieAuth, set the opt-in flag:

```bash
OVID_ENABLE_INDIEAUTH=true
```

Accepted truthy values (case-insensitive): `1`, `true`, `yes`. Any other value (or unset) leaves IndieAuth off, and its login/callback routes (`/v1/auth/indieauth/login`, `/v1/auth/indieauth/callback`) return `404`.

When enabled in `OVID_ENV=development`, IndieAuth may target `localhost` endpoints (the localhost bypass is permitted in development). In `OVID_ENV=production`, the localhost bypass is disabled regardless of this flag — the two settings are independent, so enabling IndieAuth in production never re-opens the localhost bypass.

!!! note "IndieAuth is not surfaced in the default UI"
    Because IndieAuth is off by default, it is not one of the providers surfaced in the web UI or elsewhere in the docs. Enable it only if you specifically need IndieWeb sign-in.

---

## See also

- [Self-Hosting Guide](self-hosting.md) — running an OVID mirror node.
- [Deployment](deployment.md) — full stack deployment runbook (dev / production / test environments and ports).

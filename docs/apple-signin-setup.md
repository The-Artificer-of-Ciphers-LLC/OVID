# How to enable Sign in with Apple

This guide walks you through registering an App ID, Services ID, and ES256 signing key in the Apple Developer portal, encoding the `.p8` key for Docker Compose, and verifying Sign in with Apple on an OVID instance.

For key rotation after initial setup, see [Apple key rotation runbook](auth-setup.md#apple-key-rotation-runbook).

---

## Prerequisites

Before you start, confirm you have:

- An active **Apple Developer Program** account with permission to manage Certificates, Identifiers & Profiles.
- A publicly reachable HTTPS OVID API (`OVID_API_URL`, for example `https://api.oviddb.org`). Apple rejects non-HTTPS or `localhost` callback URLs.
- `CORS_ORIGINS` on the API server including your Web UI origin (for example `https://oviddb.org`).
- SSH or host shell access to the server's `.env` file and Docker Compose stack (`docker-compose.prod.yml`).

---

## Step 1 — Record your Apple Team ID

1. Sign in to [developer.apple.com/account](https://developer.apple.com/account).
2. Open **Membership details** (or check the top-right corner of the portal).
3. Copy the 10-character **Team ID** (for example `ABCDE12345`). You will set this as `APPLE_TEAM_ID`.

---

## Step 2 — Create or enable an App ID

A Services ID (Step 3) must be bound to a Primary App ID that has Sign in with Apple enabled.

1. Go to **Certificates, Identifiers & Profiles → Identifiers** and click **+** (or select an existing App ID).
2. Select **App IDs** → **Continue**, then select **App** → **Continue**.
3. Enter a **Description** (for example `OVID`) and an **Explicit** Bundle ID in reverse-DNS format (for example `org.oviddb.app`).
4. Under **Capabilities**, check **Sign in with Apple**.
5. Click **Continue** → **Register** (or **Save** if updating an existing App ID).

---

## Step 3 — Create and configure a Services ID

The Services ID identifier is your OAuth `client_id` (`APPLE_CLIENT_ID`).

1. Under **Identifiers**, click **+** → select **Services IDs** → **Continue**.
2. Enter a **Description** (for example `OVID Web`) and an **Identifier** (for example `org.oviddb.web`). Save this identifier as `APPLE_CLIENT_ID`.
3. Click **Continue** → **Register**.
4. Re-open the newly created Services ID from the **Identifiers** list.
5. Check **Sign in with Apple**, then click **Configure**.
6. Fill in the **Web Authentication Configuration** modal:
   - **Primary App ID**: Select the App ID from Step 2 (`org.oviddb.app`).
   - **Domains and Subdomains**: Enter your API hostname only, with no scheme or path (for example `api.oviddb.org`).
   - **Return URLs**: Enter the exact callback URL `{OVID_API_URL}/v1/auth/apple/callback` (for example `https://api.oviddb.org/v1/auth/apple/callback`).
7. Click **Next** → **Done**, then click **Continue** → **Save** on the Services ID page.

!!! note "Email Relay configuration is not required"
    You do not need to configure Apple's **Sign in with Apple for Email Communication** (Email Relay / Email Sources) unless you later add outbound email delivery. OVID does not send outbound emails to `@privaterelay.appleid.com` addresses.

---

## Step 4 — Create a Sign in with Apple Key

1. Go to **Certificates, Identifiers & Profiles → Keys** and click **+**.
2. Enter a **Key Name** (for example `OVID Sign in with Apple`).
3. Check **Sign in with Apple**, then click **Configure**.
4. Select your **Primary App ID** from Step 2 and click **Save**.
5. Click **Continue** → **Register**.
6. Record the **Key ID** shown on the confirmation page (`APPLE_KEY_ID`).
7. Click **Download** to save `AuthKey_<KEY_ID>.p8` to a secure location.

!!! warning "One-time download"
    Apple lets you download `AuthKey_<KEY_ID>.p8` **only once**. If you lose the file, you must create a new key and revoke the old one.

---

## Step 5 — Base64-encode the `.p8` key

Base64 encoding is strongly recommended for Docker Compose `.env` files. `_load_apple_private_key()` in `api/app/auth/routes.py` automatically detects and decodes base64-encoded PEMs, whereas literal `\n` escapes inside a single-line `.env` string fail PEM parsing.

Run the command for your local machine:

=== "macOS"

    ```bash
    base64 -i AuthKey_<KEY_ID>.p8 | tr -d '\n'
    ```

=== "Linux"

    ```bash
    base64 -w 0 AuthKey_<KEY_ID>.p8
    ```

Copy the single-line base64 output for the next step.

---

## Step 6 — Configure `.env` and recreate the API container

1. On the OVID host, open `.env` and set **all four** Apple variables together (and confirm `OVID_API_URL` and `CORS_ORIGINS`):

   ```bash
   OVID_API_URL=https://api.oviddb.org
   CORS_ORIGINS=https://oviddb.org

   APPLE_CLIENT_ID=org.oviddb.web
   APPLE_TEAM_ID=ABCDE12345
   APPLE_KEY_ID=<KEY_ID>
   APPLE_PRIVATE_KEY=<single-line base64 output from Step 5>
   ```

2. Recreate the API container so Docker Compose reads the updated `.env`:

   ```bash
   docker compose -f docker-compose.prod.yml up -d api
   ```

   !!! danger "Use `up -d`, not `restart`"
       `docker compose restart api` restarts the existing container with its old environment and **does not** re-read `.env`. Always use `docker compose -f docker-compose.prod.yml up -d api`.

---

## Step 7 — Verify the live integration

1. **Check API startup logs** to confirm there are no `RuntimeError` configuration failures:

   ```bash
   docker compose -f docker-compose.prod.yml logs --tail=50 api
   ```

2. **Run a redirect smoke check** against `/v1/auth/apple/login`:

   ```bash
   curl -sSI "https://api.oviddb.org/v1/auth/apple/login" | grep -iE "^(http/|location:)"
   ```

   Expect a `307` or `302` response whose `location:` header points to `https://appleid.apple.com/auth/authorize?...`. A `501` response means one or more of the four `APPLE_*` variables did not load into the container.

3. **Test in a browser**:
   - Sign in as a new or existing user via **Login → Sign in with Apple** on `https://oviddb.org`.
   - Or link Apple to an already-signed-in account via **`/settings` → Continue with Apple**.

4. **Test via the CLI** (optional):

   ```bash
   ovid login --provider apple --api-url https://api.oviddb.org
   ```

---

## Troubleshooting

| Symptom / Error | Likely Cause | Fix |
|---|---|---|
| `invalid_client` on Apple's authorization page | `APPLE_CLIENT_ID` does not match the Services ID identifier, or the Services ID is not enabled for **Sign in with Apple** with a Primary App ID. | Verify `APPLE_CLIENT_ID` matches the **Services ID** (not the App ID) and that **Sign in with Apple** is checked and saved on that Services ID. |
| `invalid_redirect_uri` from Apple or OVID | Apple's **Return URLs** do not match `{OVID_API_URL}/v1/auth/apple/callback`, or your Web UI origin is missing from `CORS_ORIGINS`. | Ensure `OVID_API_URL` has no trailing slash, Apple's Return URL is `https://api.oviddb.org/v1/auth/apple/callback`, and `CORS_ORIGINS` includes `https://oviddb.org`. |
| `RuntimeError` at API boot | Only a subset of the four `APPLE_*` variables is set, or `APPLE_PRIVATE_KEY` failed PEM/base64 decoding. | Set all four (`APPLE_CLIENT_ID`, `APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY`) and re-encode `AuthKey_<KEY_ID>.p8` as single-line base64 (Step 5). |
| `"not configured on this server yet"` / HTTP `501` | The API container is still running with an older environment (for example after `docker compose restart api`). | Recreate the container with `docker compose -f docker-compose.prod.yml up -d api` and re-run the `curl` check. |

---

## See also

- [How to configure OAuth and authentication](auth-setup.md) — full provider variable reference and [Apple key rotation runbook](auth-setup.md#apple-key-rotation-runbook).

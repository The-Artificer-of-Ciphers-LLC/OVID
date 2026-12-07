# Web UI User Guide (`oviddb.org`)

## Searching & Looking Up Discs

- **Title Search**: Enter a movie or show title (and optional year) on `/` and click any disc link on the result card to open `/disc/<fingerprint>`.
- **Direct Fingerprint or UPC Lookup**: Use the **Fingerprint or UPC Lookup** bar on `/` to jump directly to a disc by `dvdread1-*` / `bd2-*` fingerprint or 12-digit UPC barcode.
- **Box Sets**: Browse multi-disc sets at `/sets` and view/link member discs at `/set/<id>`.

## Signing In & Linking Providers

Click **Login** in the navigation bar to sign in via **GitHub**, **Google**, **Apple**, or **Mastodon** (enter your instance domain). Manage linked providers in `/settings` (at least one login method must remain linked).

## Editing & Flagging Disputes

Authenticated users can update edition/region/UPC metadata via **Edit Metadata** or flag inaccurate entries via **Flag Dispute** on any `/disc/<fingerprint>` page. Every change is logged in **Edit History**.

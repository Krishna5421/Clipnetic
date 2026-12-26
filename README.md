# Clipnetic — Phase 1

Clipnetic is an online clipboard. Senders add files, images, text and code to one share, choose a 4-digit or 6-digit access code and an expiry time, and share the code, a private link or its QR code. Receivers open the content in the browser. When a share expires or is revoked, its code and link stop working and stored files are deleted.

This repository contains **Phase 1 only**: Quick Share (guest and Google sign-in), access by code or link, sender management, account page, cleanup job and automated tests.

## Stack

- Python 3.14, Django 6.1, Django REST Framework 3.18, Django Auth
- django-allauth 65 (Google Sign-In only, automatic account creation, no email)
- PyJWT 2 with cryptography (Google ID-token signature verification, installed through `PyJWT[crypto]`)
- Supabase PostgreSQL (database) and private Supabase Storage (files)
- HTML5, CSS3 and vanilla JavaScript (no framework, no build step, no syntax highlighting)
- Fetch API and XMLHttpRequest (real upload progress)
- Vercel deployment with a protected cleanup cron

Large files never pass through Django or Vercel. After the backend authorizes an upload, the browser sends the file directly to Supabase Storage with a short-lived signed upload URL for one object. The backend then verifies the stored object (size, stored content type, file signature) before the file becomes part of the share.

## Project structure

```
manage.py
requirements.txt
.python-version
vercel.json
.env.example
config/
  env.py                    local-only .env loader (skips Vercel and production)
  settings/base.py          shared settings, limits and DATABASE_URL parsing
  settings/development.py   local development (PostgreSQL required, opt-in SQLite)
  settings/production.py    required env vars, fail-closed PostgreSQL, HTTPS
  settings/test.py          isolated tests (in-memory SQLite, fake storage)
  urls.py, wsgi.py, asgi.py
apps/
  core/      landing, about, health, database check command, error handlers,
             CSP middleware
  accounts/  Google-only login/logout, account page, allauth adapter
  shares/    models, constants, file type policy, code/token crypto, services,
             cleanup, page views, templatetags, cleanup management command
  storage/   Supabase Storage REST client (server-side only) and exceptions
  api/       DRF views, serializers, CSRF-enforcing authentication, errors
templates/
  layouts/ components/ pages/ authentication/ errors/
static/
  css/app.css
  js/{theme-init,common,theme,landing,send,share-view,access,link,manage,account}.js
  icons/{favicon,logo-icon,logo-full}.svg
tests/
  base.py (fake storage), test_codes_and_models.py, test_api_flow.py,
  test_security.py, test_pages.py, test_storage_cleanup.py
```

## Limits and rules

| Rule | Guest | Signed in |
| --- | --- | --- |
| Combined share size | 10 MB | 50 MB |
| Maximum file size | 10 MB | 25 MB |
| Files per share | 5 | 10 |
| Text item | 1 MB | 1 MB |
| Code item | 1 MB | 1 MB |
| Default expiry | 1 hour | 1 hour |
| Maximum expiry | 24 hours | 48 hours |

- Expiry starts when the share is finalized, not when the draft is created.
- Expiry options: 5 min, 15 min, 30 min, 1 h, 6 h, 12 h, 24 h; signed-in users also get 48 h.
- Access codes are generated on the server with `secrets`, keep leading zeros, and are unique among active shares of the same length. Only an HMAC-SHA256 digest is stored. If all 10,000 four-digit codes are in use, the API returns `code_space_exhausted` and the UI offers a 6-digit code.
- The sharing link uses a separate 256-bit token, not the numeric code. Senders also get a management token. Receivers never receive the management token or the link token (when they use a code).
- Failed retrievals are rate limited per IP (10 failures in 10 minutes locks retrieval for 15 minutes). Invalid, expired and revoked codes return the same error.
- Pasted text and code are stored as the exact string received. Code is displayed with `textContent` in a plain `<pre>` element. No syntax highlighting, no reformatting, no execution of uploaded HTML or scripts (text-like file types are stored as `text/plain; charset=utf-8`).

## Local development

```bash
# Python 3.14 is expected (see .python-version)
uv venv --python 3.14 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt

# Copy .env.example to .env and fill in real values (DATABASE_URL is required).
.venv/Scripts/python.exe manage.py migrate
.venv/Scripts/python.exe manage.py check_db
.venv/Scripts/python.exe manage.py runserver 127.0.0.1:8000
```

`manage.py` defaults to `config.settings.development`. That module loads the root `.env` file first (through `python-dotenv`) and then reads the environment. The loader never runs on Vercel and never runs for the production or test settings, so a local file cannot change a deployment.

Development **requires** `DATABASE_URL` and uses Supabase PostgreSQL. Without it the settings raise `ImproperlyConfigured` instead of quietly opening a SQLite file. To work offline on purpose, set `CLIPNETIC_ALLOW_SQLITE=1`; this is the only path that creates `db.sqlite3`, and production settings never use SQLite.

`manage.py check_db` prints the real database vendor and fails unless it is PostgreSQL:

```bash
.venv/Scripts/python.exe manage.py check_db
# Database: postgresql
# Database name: postgres
# Connected role: postgres
# Server: PostgreSQL 17.12 on x86_64-pc-linux-gnu
# Supabase PostgreSQL connection successful.
```

The command runs `SELECT current_database(), current_user, version()` and `SELECT 1` on the configured connection. It never prints the URL, the password or the service key.

`manage.py test` uses `config.settings.test` automatically unless `DJANGO_SETTINGS_MODULE` is already set, so tests run with isolated settings, in-memory SQLite and fake storage.

Endpoints that need Supabase (`/api/uploads/authorize/`, upload completion, content downloads) require valid `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_STORAGE_BUCKET` values. Google Sign-In needs the Google variables below.

## Environment variables

| Name | Required in production | Purpose |
| --- | --- | --- |
| `DJANGO_SETTINGS_MODULE` | Yes (set to `config.settings.production`) | Settings module |
| `DJANGO_SECRET_KEY` | Yes (40+ characters) | Django secret key |
| `DJANGO_ALLOWED_HOSTS` | Yes | Comma-separated host names |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Yes | Comma-separated `https://` origins |
| `DATABASE_URL` | Yes | Supabase PostgreSQL URI (pooler, port 6543 recommended) |
| `DATABASE_CONN_MAX_AGE` | No (default `300`) | Bounded connection reuse in seconds per warm process. Set to `0` to open a fresh connection per request. |
| `SUPABASE_URL` | Yes | `https://<project>.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Server-side only; never sent to the browser. A legacy `service_role` JWT or a new `sb_secret_...` key |
| `SUPABASE_STORAGE_BUCKET` | No (default `clipnetic-shares`) | Private storage bucket |
| `CLIPNETIC_HMAC_KEY` | Yes (32+ characters) | Key for code, token and IP digests |
| `GOOGLE_CLIENT_ID` | Yes | Google OAuth web client ID |
| `GOOGLE_CLIENT_SECRET` | Yes | Google OAuth web client secret |
| `CRON_SECRET` | Yes | Bearer secret for `/api/cron/cleanup/` |

Production settings raise `ImproperlyConfigured` at startup when any required variable is missing, too short, or not a PostgreSQL/HTTPS URL. The app fails safely instead of falling back to insecure defaults.

Local-only variables (never needed on Vercel):

| Name | Purpose |
| --- | --- |
| `CLIPNETIC_ALLOW_SQLITE` | Set to `1` to use an offline SQLite file on purpose. Unset means PostgreSQL is required. |
| `DATABASE_CONNECT_TIMEOUT` | Optional connect timeout in seconds (default 10). |

`DATABASE_URL` parsing:

- The scheme must be `postgresql://` or `postgres://`; anything else is rejected.
- Host and database name are required; the URL is trimmed, and `%40`-style escapes in the user name and password are decoded.
- `sslmode` defaults to `require`, because Supabase rejects plain connections.
- Port `6543`, a `pooler.supabase.com` host or `?pgbouncer=true` marks a transaction pooler connection: server-side cursors are disabled. Connections are reused for a bounded time (`CONN_MAX_AGE`, default 300 seconds, override with `DATABASE_CONN_MAX_AGE`) and health-checked before reuse, so a warm serverless instance skips a new TLS connection while stale sockets are closed. Set `DATABASE_CONN_MAX_AGE=0` to open a fresh connection for every request.
- A direct connection (port `5432`) keeps server-side cursors enabled.

Supabase keys: a legacy `service_role` key is a JWT (`eyJ...`) and is sent as both `apikey` and `Authorization: Bearer`. A new secret key (`sb_secret_...`) is an opaque string, not a JWT, so the storage client sends it only on `apikey`; Supabase rejects such keys on `Authorization: Bearer`. Both kinds work with this project, and neither kind belongs in the browser.

## Supabase setup

1. Create a Supabase project.
2. **Database:** copy the connection pooler URI (port `6543`, `?sslmode=require`) into `DATABASE_URL`.
3. **Storage:** create a bucket named `clipnetic-shares` (or your chosen `SUPABASE_STORAGE_BUCKET`) and keep it **private**. Do not add public read policies. The app uses the service-role key, or a new `sb_secret_...` secret key, only on the server to create signed upload URLs, signed download URLs, verify objects, stream objects and delete objects. New secret keys are not JWTs; the client sends them on the `apikey` header only.
4. **Schema:** apply migrations once against the Supabase database from your machine (or CI) with the production env vars set:
   ```bash
   DJANGO_SETTINGS_MODULE=config.settings.production .venv/Scripts/python.exe manage.py migrate
   ```
   Vercel builds do not run migrations automatically. `/health/` returns `{"status": "ok"}` only when the database answers.
5. **CORS (only if needed):** the browser uploads to the signed Supabase URL and downloads through short-lived redirects. If your Supabase project restricts CORS, allow your app origin for `PUT`/`GET` on Storage.

Storage REST calls used by `apps/storage/client.py`: `POST /storage/v1/object/upload/sign/...` (signed upload, `x-upsert: false`), `HEAD /storage/v1/object/authenticated/...`, `GET` with a `Range` header for signature checks, `POST /storage/v1/object/sign/...` (5-minute signed download), `DELETE /storage/v1/object/...` with `{"prefixes": [...]}` followed by a `HEAD` check before deletion is marked complete, and streaming `GET` for ZIP downloads.

Cleanup and deletion rules:

- A share is only marked as stored files deleted after storage confirms deletion. If storage fails, the share stays recorded for retry, and the retry summary reports it as not cleaned.
- A `DELETE` response that says the object is already missing is confirmed with a `HEAD` request before it counts as removed.
- Retry sweeps include shares that expired, were revoked, or were marked `ABORTED` during cleanup. A share already cleaned in the same run is not processed twice.
- Deletion only removes object paths below `shares/<share_id>/`. Any other path is logged and skipped.

### Supabase checklist

- [ ] Project created.
- [ ] `DATABASE_URL` set to the pooler URI (port `6543`, `?sslmode=require`).
- [ ] Private bucket created and named in `SUPABASE_STORAGE_BUCKET` (or `clipnetic-shares`).
- [ ] `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` set (server-side only).
- [ ] Migrations applied once against the Supabase database.
- [ ] `/health/` returns `{"status": "ok"}`.
- [ ] CORS allows the app origin if the project restricts Storage requests.

## Google Sign-In setup

1. In Google Cloud Console, create an OAuth 2.0 Client ID of type **Web application**.
2. Add authorized redirect URIs:
   - `http://localhost:8000/accounts/google/login/callback/` (local development)
   - `https://<your-vercel-domain>/accounts/google/login/callback/` (production)
3. Add authorized JavaScript origins for the same origins if Google asks for them.
4. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

Sign-in is Google-only. There is no email/password registration and no SMTP. The allauth adapter (`apps/accounts/adapters.py`) forces `is_staff=False` and `is_superuser=False`, so Google Sign-In never grants administrative access.

### Google Sign-In checklist

- [ ] OAuth web client created.
- [ ] Local and production redirect URIs added.
- [ ] `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` set in each environment.
- [ ] Login page shows the Google button and the callback completes.

When Google is not configured, the login page says so and still offers guest Quick Share.

## Vercel deployment

1. Push the repository to Git and import it in Vercel.
2. Set the environment variables from the table above. Set `DJANGO_SETTINGS_MODULE=config.settings.production`.
3. Keep the Python version at 3.14 (`.python-version`). Vercel detects Django through `manage.py` and `config/wsgi.py`; run `collectstatic` during the build (for example `python manage.py collectstatic --noinput`) and confirm the static files are served under `/static/`. `vercel.json` pins the function region to `hnd1` (Tokyo, next to Supabase `ap-northeast-1`) and serves `/static/` with one-year immutable caching; templates add a content-hash `?v=` query to every static URL, so a deploy that changes an asset gets a new URL.
4. Run `migrate` once against the Supabase database (see Supabase setup).
5. Check `/health/` after the first deploy.
6. **Cron:** `vercel.json` schedules `/api/cron/cleanup/` daily at `00:00 UTC`, which fits the Vercel Hobby plan. Vercel sends `Authorization: Bearer $CRON_SECRET` when `CRON_SECRET` is set in the project. On Pro you can shorten the schedule (for example `*/10 * * * *` or `0 * * * *`).

Expired shares stop working immediately because expiry is checked on every request. Storage deletion of an expired share normally happens on the first access after expiry, and the cron retries any deletion that storage did not confirm.

### Vercel checklist

- [ ] Repository imported and Python version `3.14` detected.
- [ ] `DJANGO_SETTINGS_MODULE=config.settings.production` set.
- [ ] All required environment variables set (see the table above).
- [ ] `collectstatic` runs in the build and `/static/` files load.
- [ ] `migrate` ran once against the Supabase database.
- [ ] `/health/` returns `{"status": "ok"}`.
- [ ] `CRON_SECRET` set; a manual request with `Authorization: Bearer $CRON_SECRET` to `/api/cron/cleanup/` succeeds.
- [ ] Google redirect URI for the production domain added.

## API reference

All API responses are JSON and use `Cache-Control: private, no-store` (except the cron endpoint). Errors have the shape `{"error": {"code": "...", "message": "...", "details": {...}}}`. Unsafe requests require the CSRF token (`X-CSRFToken` header from the `csrftoken` cookie). Draft endpoints also require `X-Share-Token: <draft_token>`.

| Method and path | Purpose |
| --- | --- |
| `POST /api/shares/` | Create a draft share (`code_length`, `expiry_seconds`); returns `share_id`, `draft_token`, `limits` |
| `PATCH /api/shares/<id>/` | Update code length or expiry of a draft |
| `DELETE /api/shares/<id>/` | Abandon a draft and delete partial uploads |
| `POST /api/shares/<id>/items/text/` | Add a `text` or `code` item (`item_type`, `content`) |
| `DELETE /api/shares/<id>/items/<item_id>/` | Remove an item from a draft |
| `POST /api/uploads/authorize/` | Validate type and quotas, create a signed upload URL for one object |
| `POST /api/uploads/<id>/complete/` | Verify size, stored content type and signature; create the item |
| `DELETE /api/uploads/<id>/` | Abort an upload and delete the partial object |
| `POST /api/shares/<id>/finalize/` | Generate the code, activate the share; returns code, link, manage URL, QR data URL, expiry |
| `POST /api/retrieve/` | Retrieve by numeric code; returns items plus a signed retrieval token for content URLs |
| `GET /api/link/<token>/` | Retrieve by private link token |
| `GET /api/manage/<token>/` | Share status and item summary for the sender |
| `POST /api/manage/<token>/revoke/` | Revoke code and link, delete stored objects |
| `DELETE /api/manage/<token>/` | Revoke and delete the share record when storage confirms deletion |
| `GET /api/account/` | Current user, recent shares and member limits |
| `DELETE /api/account/shares/<id>/` | Revoke one owned share |
| `DELETE /api/account/` | Delete owned shares, stored files and the account (fails safely if storage cannot confirm deletion) |
| `GET /api/cron/cleanup/` | Cleanup job, requires `Authorization: Bearer $CRON_SECRET` |

Management command: `python manage.py cleanup_expired`.

## Pages

| Path | Purpose |
| --- | --- |
| `/` | Landing page |
| `/about/` | About, formats, privacy and limits |
| `/share/` | Send Content (Quick Share builder) |
| `/access/` | Access Shared Content by code |
| `/s/<token>/` | Private sharing link page |
| `/manage/<token>/` | Sender management page |
| `/content/<share_id>/<item_id>/?mode=open|download&t=...` | Short-lived redirect to a signed Storage URL |
| `/content/<share_id>/zip/?t=...` | Download All (streaming ZIP) |
| `/accounts/login/`, `/accounts/logout/` | Google Sign-In page, POST-only logout |
| `/account/` | Signed-in account page |
| `/health/` | Database readiness check |

## Security highlights

- Strict Content Security Policy: `script-src 'self'`, `style-src 'self'`, no `unsafe-inline` or `unsafe-eval`; Supabase origin allowed only for images, media, frames and fetch. All JavaScript and CSS are external same-origin files.
- CSRF is enforced on every unsafe API request, including anonymous guest requests.
- Access codes, link tokens, management tokens, draft tokens and IP buckets are stored only as keyed HMAC-SHA256 digests.
- File types are validated by extension allowlist, MIME hint, canonical server MIME, stored content type and magic bytes. Executables and unknown extensions are rejected. SVG, HTML previews and script execution are not supported.
- Retrieval tokens for content URLs are signed, expire after 6 hours and are tied to one share ID. Signed Storage download URLs expire after 300 seconds.
- Error pages are standalone templates that do not read the database or session. Error messages for invalid, expired and revoked codes are identical.
- Production enforces HTTPS, secure cookies, HSTS (1 year), `X-Frame-Options: DENY`, `nosniff`, a strict referrer policy and a restrictive `Permissions-Policy`.

## Automated tests

```bash
.venv/Scripts/python.exe manage.py test tests
```

Result at the time of writing: **174 tests, all passing** on in-memory SQLite (5 PostgreSQL-only tests are skipped), and **174 tests, all passing** against PostgreSQL 16.2 (about 4 seconds on SQLite, 6 seconds on PostgreSQL, no cleanup warnings). The test command switches to `config.settings.test` automatically (in-memory SQLite, test Google credentials, test cron secret). Storage is replaced by an in-memory fake (`tests/base.py`, patched at `apps.storage.client.get_storage`).

PostgreSQL row-locking and concurrency tests use a disposable PostgreSQL database and `config.settings.test_postgres`:

```bash
CLIPNETIC_TEST_POSTGRES_URL="postgresql://user@127.0.0.1:55432/clipnetic_test?sslmode=disable" \
  DJANGO_SETTINGS_MODULE=config.settings.test_postgres \
  .venv/Scripts/python.exe manage.py test tests.test_postgres_locking
```

To run the whole suite on PostgreSQL, leave out the test label. The same `CLIPNETIC_TEST_POSTGRES_URL` must point to a disposable database, never production.

Coverage:

- `tests/test_codes_and_models.py` — code generation with leading zeros, keyed digests, domain separation, exact limits and expiry options, model accessibility/expiry rules.
- `tests/test_api_flow.py` — full draft → text/code → authorize/upload/verify → finalize → retrieve → open/download/ZIP flow; code and content preservation (tabs, CRLF, trailing spaces, Unicode, HTML/script text); link retrieval; 4-digit exhaustion fallback to 6 digits; management revoke/delete; cleanup and retry when storage deletion fails; cron secret; upload session expiry; retrieval rate limit (10 failures → 15-minute lock, generic messages); member limits, account listing, share revoke and account deletion (including failure when storage is unavailable).
- `tests/test_security.py` — PostgreSQL-only `DATABASE_URL` parsing, pooler detection, TLS default, local `.env` loader guards (Vercel, production and test settings), Supabase key header choice (`sb_secret_` on `apikey` only, legacy JWT on both); CSRF for anonymous API posts; draft token ownership; upload endpoint protection; management/retrieval token separation; rejection of executables, unknown types, MIME mismatches, wrong signatures, size mismatches and wrong stored content types; filename sanitization; quotas (file count, combined size, text/code size, empty content); guest 48-hour rejection; HTML/JS stored as `text/plain`; content URLs after expiry; ZIP preflight when an object is missing; production settings fail closed and require PostgreSQL (run in subprocesses).
- `tests/test_pages.py` — restored landing hero label, heading, buttons, feature notes and copy wording (online clipboard, no "temporary storage" claim), interactive orbit cards and connection links, the two cards, required sections, limits table, access page heading/copy, default 4-digit toggle and six digit boxes, send page limits for guest and member, private pages (`noindex`, `no-store`, `no-referrer`), Google-only login page, account page, logout POST-only, custom 404, strict CSP, no inline scripts or styles, static assets exist, theme persistence, lamp structure and hint, drag-only lamp behavior (no click toggle, pointer capture, `touch-action: none`), keyboard hold-to-pull, landing animation hooks and scroll-reveal setup, `textContent` code viewer.
- `tests/test_performance.py` — query budgets (management info loads items once, successful retrieval does not write without a rate-limit row, finalize does not load item content), versioned static asset URLs on pages and error pages, stable asset version hash, and Vercel region plus immutable static cache headers.
- `tests/test_reliability.py` — every layout page carries the asset-version marker used to reject stale cached HTML, only the landing page marks a script for partial navigation, the QR dialog is outside the Send builder root (the element-lookup bug that broke QR and reset), and an expired share shown in the account page or account API expires without waiting on storage.
- `tests/test_storage_cleanup.py` — Supabase Storage client delete/confirm/retry behavior against a local HTTP test server (quoted bucket name, empty delete responses, "not found" delete confirmed by `HEAD`, failed `HEAD`), cleanup path ownership guard (objects outside `shares/<share_id>/` are skipped), partial-failure reporting, `ABORTED` share retry without double work, and the `cleanup_expired` management command.
- `tests/test_production_regressions.py` — upload completion (guest image, authenticated upload, double completion, invalid upload ID, invalid draft token, expired upload session, other-user ownership, abort cleanup, and a SQL-shape check that locking queries have no outer join); Google ID-token verification with real RS256 signatures (valid, wrong key, tampered, wrong audience, wrong issuer, expired, unknown key ID); the allauth Google OAuth flow with mocked Google token and certificate endpoints (new user, existing user, safe `next` redirect, logout and re-login, cancelled flow, bad state, invalid ID token, failed token exchange); and `requirements.txt` checks for `PyJWT[crypto]` without the unrelated `jwt` package.
- `tests/test_postgres_locking.py` — PostgreSQL-only tests: complete upload succeeds with `SELECT ... FOR UPDATE` (the old query raises `NotSupportedError` on PostgreSQL), double completion keeps one item, abort works, two simultaneous completion requests create exactly one item, and a concurrent complete plus abort does not deadlock.

## Performance and reliability

- **Navigation:** only the two static information pages, Home (`/`) and About (`/about/`), use partial navigation. Clicking between them swaps `#main`, the title, messages and `aria-current`, keeps scroll and hash position, and uses the normal browser Back/Forward buttons. Quick Share, Access Shared Content, Account and the Google sign-in page always use normal page loads, so POST forms, file uploads, leave warnings, sign-in redirects and browser history stay with the browser. A partial load that takes more than 9 seconds, returns non-HTML, is redirected, changes sign-in state, comes from a different deployment (the `asset-version` meta tag does not match), or fails to load a page script falls back to a normal full page load. A thin top loading bar appears only after 120 ms, so fast clicks show no flashing.
- **Prefetch:** hovering a Home/About link for 65 ms prefetches that page, at most two requests at a time, and only when the browser does not report data saver or 2G. A click during a running prefetch reuses the same request. Pages are kept in a 15-second per-tab cache.
- **Request limits:** every JSON API request stops after 30 seconds with a clear message, and file uploads stop after 10 minutes, so a dead connection cannot leave a button or progress panel stuck. Submit, revoke, delete, remove and retrieve actions reject duplicate clicks.
- **Connections:** bounded PostgreSQL connection reuse with health checks (see `DATABASE_URL` parsing above), keeping Vercel functions in `hnd1` next to Supabase.
- **Queries:** management info loads items once, finalize and owned-share lists load only needed columns, upload authorization combines two share-item aggregates into one, and successful retrieval skips a needless rate-limit delete. An expired share listed on the account page is invalidated at once without waiting for storage deletion; the cleanup job removes its files. Two simultaneous first rate-limit failures retry instead of raising an error.
- **Upload completion lock (PostgreSQL fix):** the locked upload-session query no longer joins the nullable `item` relation, so PostgreSQL no longer rejects `FOR UPDATE` with an outer join. The share row is locked before the upload-session row in both complete and abort, so those requests cannot deadlock. Double completion still returns the original item.
- **Downloads:** ZIP preflight checks stored objects in parallel instead of one storage round trip per file.
- **Assets:** static URLs carry a content-hash `?v=` token, served with immutable caching; the CSP string is built once per process.
- **Frontend:** landing scroll reveal reads all rects before writing classes; text byte counters use an ASCII fast path; orbit observers/rAF loops, share-view countdowns and modal listeners are cleaned up when a page is left. The Send page now finds the QR dialog in the document (the dialog sits outside the builder root), so QR display and Create Another Share work.

## Verification status and limitations

Verified on this machine:

- `manage.py check` passes with no issues.
- `makemigrations --check --dry-run` reports no changes. `migrate --check` fails on purpose: the Supabase database has no schema yet. Run `manage.py migrate` once to create it.
- `manage.py check_db` connected to the live Supabase PostgreSQL database through the transaction pooler and reported `Database: postgresql`, `PostgreSQL 17.12` and a successful connection. The remote schema has no `django_migrations` table yet, so `manage.py migrate` has not been run against it.
- Development settings raise `ImproperlyConfigured` when `DATABASE_URL` is absent (checked in a subprocess), and production settings use `django.db.backends.postgresql` on port 6543 with the required variables set.
- Supabase Storage accepted the configured `sb_secret_...` key on the `apikey` header only: bucket listing, signed upload URL creation and signed download URL creation succeeded in a read-only probe. Deleting a missing object returned `StorageNotFound` as designed.
- All 174 automated tests pass with no cleanup warnings on SQLite, and all 174 pass against a temporary local PostgreSQL 16.2 server (including row-locking and concurrency tests). On PostgreSQL 16.2 the old `select_for_update().select_related("item")` query reproduces the exact production error `FOR UPDATE cannot be applied to the nullable side of an outer join`, and the fixed query succeeds.
- A clean virtual environment installed from `requirements.txt` contains PyJWT 2.15.1 and cryptography 51.0.1; `import jwt` and allauth's deferred JWT module resolve. `requirements.txt` requests `PyJWT[crypto]` and no package named `jwt`.
- Browser reliability verification (headless Chrome, 1440×900 and 320–2560 px widths, local server): **68 checks pass**. They cover four full navigation cycles, Back/Forward, rapid repeated clicks, a blocked page script (normal reload takes over), hover prefetch with one request, slow navigation with a progress bar that clears, the footer Privacy hash link, sign-in page and guest `/account/` redirect, 4/6-digit retrieval, invalid-code recovery, leaving Access mid-request, exact text display and Copy, Send validation and submission, double-submit prevention, QR open/close, Create Another Share reset, cancel during share creation, management revoke/delete, account revoke, sign-out, private link and management pages, and mobile menu navigation. No console or runtime errors occurred. The 900 ms-throttled Home → About change completed in 640 ms; an unthrottled Home → About change took 46–48 ms, a prefetched About → Home change 14 ms, and a normal Home → Quick Share page load 64–67 ms.
- `collectstatic --noinput` succeeds.
- All JavaScript files pass `node --check`.
- The development server starts on `127.0.0.1` and returns 200 for `/`, `/about/`, `/access/`, `/share/`, `/accounts/login/`, `/health/`, a private sharing link and a management page; unknown paths return the custom 404.
- Lamp theme switch (in a browser): a click or tap does not toggle; a short pull (10 px) springs back and does not toggle; a downward pull (45 px) toggles once, keeps the ceiling fixture fixed and resets the chain; Space/Enter hold-to-pull toggles only after the hold time; the hint hides after the first pull and the choice is saved.
- Access page: a valid code loaded a text and a code item; tabs, newlines and CRLF were preserved; `<script>` text was not executed; Copy showed "Copied"; Download and Download All links were present; an invalid code showed an error.
- Send page: executable files were rejected, files could be added and removed, text and code could be added, the summary followed the chosen code length and expiry, and submit showed progress and a disabled button.
- Landing hero (headless Chrome): the left side reads `COPY. CONNECT. SHARE.`, `YOUR CONTENT. CONNECTED EVERYWHERE.`, the original description, both CTA buttons and the three feature notes in order. Both CTAs are visible without scrolling at 1440×900, 1366×768, 1280×720, 1440×700 and 1024×600, and link to `/share/` and `/access/`. The two-column desktop layout stacks text and CTAs above the orbit illustration on mobile and tablet. No horizontal overflow at 320, 375, 768, 1440 or 2560 px.
- Orbit visual (headless Chrome): the central Clipnetic hub stays fixed while the four cards (Images, Text, Code, Files) move clockwise on a continuous loop at one revolution per 30 s. Cards stay upright and evenly spaced, clear the hub and left copy, and follow the guide path. Hover, tap and keyboard Enter/Space change a card's lift and connection highlight without pausing or restarting the orbit. The orbit pauses offscreen and while the tab is hidden, resumes from the same position, and stays static with `prefers-reduced-motion: reduce`.
- Access page (headless Chrome): default 4-digit mode shows four centered boxes; typing, auto-advance, non-numeric rejection, arrow/Home/End/Backspace navigation, whole-code paste, single-digit replacement and incomplete validation all work without auto-submitting. Switching to 6 digits keeps the first four values and moves the toggle thumb, the four boxes and boxes 5 and 6 together in one 200 ms transition; boxes 5 and 6 leave the tab order and validation in 4-digit mode. Rapid switching settles on the latest selection without queued animations. Loading, invalid-code and success states show clear messages, keep the entered code after errors, restore the button and block duplicate requests. Six boxes fit without overflow at 320 px, and the Retrieve button stays in place between modes. Retrieval responses were intercepted in the browser check because the live schema has no shares; the real retrieval endpoint is covered by `tests/test_api_flow.py`.
- Lamp still works after the change: a 60 px pointer pull switched dark to light, the hint hid, and a click did not toggle.
- Screenshots of the landing page at 1440 px and 390 px, and the access page at 1440 px (4 and 6 digits) and 320 px (6 digits), were reviewed in dark theme: correct copy, no overflow, balanced orbit illustration and clear access controls.

**Not verified here** (credentials or services were not available, or the step changes data):

- The full database schema was not created on the live Supabase database and no application data was written there. PostgreSQL row locking and concurrency were verified on a temporary local PostgreSQL 16.2 server, not on the live Supabase database.
- Real Supabase Storage: signed upload URL creation was checked with a read-only probe against the live project, using the configured `sb_secret_...` key. A real browser upload with XHR progress, QR modal, revoke/delete on a live share and file downloads were not run against Supabase.
- The Send success panel (access code, sharing link, QR code, Copy buttons, Create Another Share) was only partly checked in a browser because the preview browser was hidden and uploads need Supabase.
- Google Sign-In: the allauth callback, ID-token verification (RS256 signature, issuer, audience, expiry), session creation, redirects, logout and re-login were verified in tests with mocked Google token and certificate endpoints. The flow was not executed against real Google servers. `/accounts/login/` returns 500 on the Supabase database until `manage.py migrate` creates the schema, because the login form reads `django_site`.
- Apply migrations to the Supabase project: this creates tables, so it was left for you to run.
- Vercel deployment: the project was not deployed; the Django preset, static file serving and the cron trigger were not observed.

Known limitations and notes:

- The cron schedule in `vercel.json` is daily for Vercel Hobby. Expiry still takes effect immediately on access, but unaccessed expired shares may keep stored objects until the next daily run (or change the schedule on Pro / call `cleanup_expired`).
- Vercel limits request bodies. Pasted text up to 1 MB is fine, but JSON escaping of control-character-heavy text could exceed about 4.5 MB on Vercel even though Django allows 8 MB.
- The 4-digit code space is 10,000 active codes. Uniqueness and the exhaustion check apply to active shares; old codes are released when a share expires or is revoked.
- Rate limiting keys on the client IP (`X-Real-IP` / first `X-Forwarded-For` entry / remote address) and does not rate limit link-token requests (256-bit tokens are not guessable).
- Placeholder/logo assets were not supplied, so the logo mark, favicon and wordmark in `static/icons/` were designed to match the Graphite + Emerald palette.
- Changes from this pass are left uncommitted for review.

## Phase 1 final report

1. **Phase 1 features built:** Quick Share builder (files, images, text, code; mixed shares), server-generated 4/6-digit codes, expiry options (5 min to 24 h for guests, plus 48 h for signed-in users), sharing link, QR code (SVG data URL), Copy Code / Copy Link buttons, sender management page (revoke/delete), access page with AJAX retrieval, private link page, inline text/code viewer, image/PDF/audio/video viewers, individual downloads, streaming ZIP "Download All", Google Sign-In, account page with share revocation and account deletion, cleanup service, cron endpoint and management command, and the full landing/about pages.
2. **Structure:** Django project `config` with apps `core`, `accounts`, `shares`, `storage`, `api`, `templates`, `static` and `tests` as listed above.
3. **Models:** `Share`, `ShareItem`, `UploadSession`, `RateLimitEntry` (migration `apps/shares/migrations/0001_initial.py`), including partial unique constraints for active codes and active link tokens.
4. **API and pages:** all endpoints and pages are listed in the tables above.
5. **Security and privacy:** HMAC-only storage of codes and tokens, CSRF for all unsafe API calls, strict CSP without inline scripts or styles, server-side validation of type/size/signature, private bucket with short-lived signed URLs, generic retrieval errors, per-IP retrieval throttling, fail-closed production settings and safe account deletion.
6. **Environment variables:** listed in the table and in `.env.example` (names only, no values).
7. **Supabase setup:** private bucket plus pooler `DATABASE_URL` and one-time `migrate`; service-role key stays server-side. Not tested against a live Supabase project.
8. **Google Sign-In setup:** OAuth web client with local and production redirect URIs. Not tested against Google.
9. **Vercel deployment:** `vercel.json` with the cleanup cron and function duration, production settings module and env validation. Not deployed from this machine.
10. **Tests and remaining issues:** 174 automated tests pass on SQLite and on PostgreSQL 16.2; the unverified items above (live Supabase, the real Google OAuth servers, Vercel, full Send success panel and real uploads in a browser) and the known limitations (daily Hobby cron, request-body edge case, IP-based throttling, custom logo assets, no git commit) remain open.

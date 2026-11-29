# P11a: production release — contract (confirmed by the user, 29 Nov 2026)

Branch `dev-production-release` (already created off master b075871, pushed;
first commit sets agent models and token rules). One PR into master.
CHANGELOG heading `## Phase 11a: production release`.
Source reports: `phases/production-release/reports.md` (planner + security audit).

## Decided by the user
- Host: home Ubuntu server, Docker containers, behind the user's existing
  **Cloudflare Tunnel**, on a **subdomain** (`chat.<domain>`). Cloudflare
  terminates TLS; the tunnel reaches the app over HTTP on the host.
- Releases: semver tags `vX.Y.Z` on master → `release.yml` runs checks,
  builds the image, pushes `ghcr.io/<owner>/relay:X.Y.Z` (+ `latest`) and
  creates the GitHub Release. Production pins a version; rollback = deploy
  the previous tag. No production branch.
- Deploy: **manual pull** on the server (`RELAY_VERSION=X.Y.Z docker compose
  -f docker-compose.prod.yml pull && up -d`), wrapped in a small script.
- Database: SQLite by default (WAL, volume, backups) **plus Postgres
  support** through `DATABASE_URL`.
- Error reporting: logs to stdout. Browser tests in CI: one Playwright smoke.
- Password reset by email: **skipped** (later phase; consider recovery codes
  / authenticator app). Email provider: free tier, later.
- Models: Opus orchestrator/idea-planner/security-auditor; Sonnet builders
  and other reviewers; Haiku docs-writer.

## Owners
| Builder (sub session, Sonnet) | Branch | Scope |
|---|---|---|
| backend-dev | `dev-production-release-backend` | settings, checks, healthz, rate limits, Redis fix, WAL, DATABASE_URL, logging, admin path, client IP, tests |
| devops-dev | `dev-production-release-devops` | Dockerfile, .dockerignore, docker-compose.prod.yml, scripts (deploy, backup), requirements pins, CI workflows (pip-audit, Postgres job, Playwright smoke, release.yml) |
| frontend-dev | (small; orchestrator or backend may do it) | version label in Settings footer |
| docs-writer (sub agent, Haiku) | `dev-production-release-docs` | docs/deploy.md, setup.md, architecture, testing, CHANGELOG |

## Backend
1. **Redis fix** (reproduced: redis-py 8 default socket_timeout 5 s vs
   channels_redis BZPOPMIN 5 s): CHANNEL_LAYERS hosts
   `[{"address": REDIS_URL, "socket_timeout": 10}]` (verified fix); cache
   OPTIONS likewise if needed. Regression test (Redis service in CI).
2. **Rate limits** via `core/ratelimit.hit`:
   - login: 5 per 15 min per username and per client IP, same generic error;
   - sign-up: 5 per hour per IP;
   - socket write frames (send/edit/delete/clear): 20 per 10 s per user →
     error frame code 429 "Slow down"; close the socket on a sustained flood.
   - Client IP: `CF-Connecting-IP` only when `RELAY_TRUST_CLOUDFLARE=true`,
     else `REMOTE_ADDR` (never trust X-Forwarded-For blindly).
3. **Settings when not DEBUG:** `SECURE_HSTS_SECONDS` from env (default 3600;
   docs say raise to 31536000 later), `SECURE_SSL_REDIRECT` from env (default
   on) with `/healthz` exempt, `CSRF_TRUSTED_ORIGINS` from env,
   `SECURE_REFERRER_POLICY`, `SESSION_COOKIE_AGE` from env, `LOGGING` console
   WARNING (django.request ERROR), admin path from `DJANGO_ADMIN_PATH`
   (default `admin/`). System checks: refuse `*` in ALLOWED_HOSTS; warn when
   CSRF_TRUSTED_ORIGINS is empty in production. `check --deploy` clean.
4. **Database:** SQLite `init_command` WAL + `synchronous=NORMAL`, timeout ~5 s;
   `DATABASE_URL` (postgres://…) switches to Postgres (psycopg + a tiny parser
   or dj-database-url). Tests must pass on both (Postgres job in CI); watch
   the SQLite-specific `transaction_mode: IMMEDIATE` option.
5. **`/healthz`:** `{"status","version","db","redis"}` (version from
   `RELAY_VERSION` env baked into the image, `dev` otherwise); 200/503;
   no auth, no secrets. Version in a context processor for the Settings footer.

## DevOps
6. Multi-stage `Dockerfile`: runtime installs `requirements.txt` only,
   `collectstatic` at build, **whitenoise** for static, non-root `USER app`,
   CMD `daphne -b 0.0.0.0 -p 8000 realtime_chat.asgi:application`,
   `HEALTHCHECK` on `/healthz`, `ARG RELAY_VERSION`. `.dockerignore` excludes
   `.claude`, `docs`, `screenshots`, `readme`, `db.sqlite3`, `.git`.
   Keep the dev compose working.
7. `docker-compose.prod.yml`: `app` (image `ghcr.io/<owner>/relay:${RELAY_VERSION}`,
   env file, data volume, `restart: unless-stopped`, published only on
   `127.0.0.1:8000` for the tunnel), `migrate` one-shot, `redis` with
   `requirepass`, AOF, internal network, volume; optional `postgres` profile.
   `.env.example` with every variable (no real secrets).
8. `scripts/deploy.sh <version>` (pull, migrate, up, healthz check) and
   `scripts/backup.sh` (sqlite3 `.backup` or `pg_dump`, keep N days).
9. Requirements: pin runtime versions (redis, channels-redis, whitenoise,
   psycopg); raise dev caps blocking CVE fixes (black, pytest).
10. CI: `pip-audit`; tests on Postgres too; one Playwright smoke (sign in,
    send, other user receives); `release.yml` on `v*` tags (checks → build →
    push GHCR with version + latest → GitHub Release from the CHANGELOG
    section). CHANGELOG gets `## vX.Y.Z (date)` lines above phase headings.

## Docs
`docs/deploy.md`: Cloudflare Tunnel public hostname → `http://localhost:8000`,
env file, first install, release (tag), deploy, rollback, backups/restore,
Postgres option, raising HSTS later, migrations stay backward-compatible for
one release. Update setup.md, architecture.md, testing.md, README, CHANGELOG.

## Reviews
code-reviewer, security-auditor (re-check S1–S10), user-tester (prod-like
container: static loads, login throttle, message throttle, healthz),
performance-profiler only if WAL/throttles touch hot paths.

## Security audit findings to close
S1 Docker image · S2 login/sign-up brute force · S3 Redis timeout · S4 message
flood · S5 HSTS/SSL redirect (CSP: optional, via Cloudflare Transform Rule or
a small middleware) · S6 WAL · S7 proxy Host / port binding · S8 admin path ·
S9 logging · S10 pins.

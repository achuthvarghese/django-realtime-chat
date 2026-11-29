# Production readiness — reports

## idea-planner (condensed)
- Findings: Dockerfile dev reqs/runserver/root/no collectstatic/migrate+seed each start; compose dev-only; no static serving (whitenoise); no HSTS/SSL redirect/session age/referrer; no LOGGING/health endpoint; no throttle on login/sign-up/send; Redis libs unpinned; SQLite no WAL, no backups; admin at /admin/; email required but not unique, demo users have none; CI lacks browser tests and pip-audit. WS Origin OK (AllowedHostsOriginValidator) — add check against '*' hosts.
- Release: semver tag on master → GitHub Release → GHCR image tagged X.Y.Z + latest; prod pins tag; rollback = previous tag; /healthz {status, version, db, redis}; version footer on Settings; CHANGELOG `## vX.Y.Z (date)` above phase headings. Hotfix from release/X.Y.
- Phases: P11a dev-production-release (settings, healthz, rate limits, Redis pin + whitenoise, WAL + backup, multi-stage Dockerfile + prod compose + Caddy, CI pip-audit + Playwright smoke + release.yml, docs/deploy.md). P11b dev-password-reset (email env, unique email + migration, Django reset views, throttle 3/h, no enumeration, templates, Playwright). P11c optional deploy.
- Risks: HSTS irreversible (start short), SSL redirect loop, client IP behind proxy, migrations must stay backward-compatible for one release.
- Questions: host, domain, email provider, DB, deploy method, email uniqueness, error reporting, browser tests in CI.

## security-auditor (condensed) — risk medium-high (deployment); PoCs team/release/
- S1 high: Dockerfile root, dev reqs, runserver, no collectstatic (static 404 with DEBUG off), no HEALTHCHECK, copies .claude/docs; compose DEBUG on, bind mount, port on all interfaces, no restart, Redis no password/persistence. Fix multi-stage, whitenoise, USER app, daphne CMD, .dockerignore, docker-compose.prod.yml.
- S2 high: no login/sign-up throttle (100 wrong passwords then success). Fix per username + IP 5/15 min login, 5/h sign-up per IP.
- S3 high: REPRODUCED Redis TimeoutError: redis-py 8 default socket_timeout 5 s vs channels_redis BZPOPMIN 5 s. Fix hosts [{"address": REDIS_URL, "socket_timeout": 10}] (verified) or pin redis<8; regression test.
- S4 medium: no message rate limit (300 msgs in 2.6 s). Fix 20/10 s per user on write frames, 429 error frame, close on sustained flood.
- S5 medium: no HSTS/SSL redirect/CSP. HSTS from env (start 3600), SSL redirect with healthz exempt, CSP (django 5.2 has no built-in; proxy or django-csp).
- S6 medium: SQLite rollback journal → WAL + synchronous NORMAL, timeout ~5 s.
- S7 low: proxy must pass Host and overwrite X-Forwarded-Proto; don't publish app port.
- S8 low: /admin/ public → env path. S9 low: no LOGGING → console WARNING. S10 low: dev caps black<26/pytest<9 block CVE fixes; hash-locked requirements for releases.
- S11 info: sign-up reveals usernames (inherent; throttle covers).

## User decisions (29 Nov)
- Host: home Ubuntu server, Docker, existing Cloudflare Tunnel; subdomain (chat.<domain>).
- DB: SQLite default + Postgres support (DATABASE_URL).
- Email: free provider later; deploy: manual pull.
- Password reset by email: SKIPPED for now. Later consider security questions / authenticator apps (orchestrator to suggest recovery codes / TOTP).

## code-reviewer round 1 (2bfa49b) — sound; Redis test passes vs local redis
- RC1 MUST be: RELAY_TRUST_CLOUDFLARE default False → behind tunnel all users share REMOTE_ADDR → site-wide login lockout. Fix: system check/warn when prod & unset (or default true in prod) + docs.
- RC2: sign-up 10/h vs contract 5 — 10 is the orchestrator decision; update contract/docs.
- RC3 should devops: healthcheck/deploy Host from first ALLOWED_HOSTS breaks on ".example.com" → strip dot or HEALTH_HOST.
- RC4 should devops: backup.sh leaves truncated file on failure → .partial + mv, umask 077.
- RC5 should devops: CI never builds Docker / runs prod path → docker build + run + curl /healthz job.
- RC6 should devops: pin docker actions to SHAs; pip_audit blocking release → non-blocking in release / scheduled.
- RC7 should be: login throttle key normalize username (tidy+lower); document lockout trade-off.
- RC8 should fe: handle 4429 close with longer backoff.
- RC9 should be: CONN_MAX_AGE=60 with Daphne threads may pile up Postgres connections → 0 for safety.
- Nits: image digests; healthz logs exception every probe; tests in image; deploy.sh doesn't compare version; ratelimit not atomic.

## user-tester round 1 (2bfa49b) — no blocking bugs; scripts team/release/test/
- Passed: e2e smoke (prod mode), whitenoise hashed static immutable, live chat, healthz ok/503, Settings version label, login throttle generic msg, sign-up 11th → 429, flood toast, admin path, 404/500 templates, 0 tracebacks.
- UT1 minor: login IP bucket 5/15 min blocks every account from that IP → decision: per-user 5/15 min, per-IP 20/15 min.
- UT2 unverified 403 in sign-up loop (script race).
- UT3 docs: seed_demo needs DEBUG on.
- UT4 docs: throttles per-process without REDIS_URL.

## security-auditor re-audit (2bfa49b) — S1,S2,S3,S4,S6,S9 fixed; PoCs team/release/recheck/
- S5 open low: no CSP. S7: docs/deploy.md missing (docs-writer writing). S10 info: hashes/SHA pins.
- N1 medium: /admin/login/ not throttled (100 wrong then success). N2 low: spoofed CF-Connecting-IP if port reachable → trusted proxies list. N3 low: redis password in ps. N4 low: healthz public, new redis conn, traceback per failure. N5 low: code writable by app user → root-owned, read_only, cap_drop, no-new-privileges. N6 low: CI permissions. N7 info: deploy.sh check --deploy; placeholder secret.
## Round 1 fixes sent (backend: RC1,N2,UT1 5/acct+20/IP,RC7,N1,S5 CSP,N4,RC9,RC8 JS; devops: RC3,RC4,RC5,RC6,N3,N5,N6,N7,.env.example)

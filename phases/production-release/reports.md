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

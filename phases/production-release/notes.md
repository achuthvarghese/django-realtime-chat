# P11a notes (contract: claude-memory plans/p11a-production-release.md)
## Sessions
- backend-dev: session_01UMRWCAvgvXynDCktPoL9CD (dev-production-release-backend), Sonnet
- devops-dev: session_01UMRWCAKik1PPeMA85inDfk (dev-production-release-devops), Sonnet
- Settings footer version label: backend-dev.
## Log
- devops b6d1316: prod Dockerfile, Dockerfile.dev, .dockerignore, compose.prod, .env.example, scripts, pins (black 26, pytest 9). Image build untested (no Docker). Next CI.
- backend f459645: steps 1-5 + footer, 513 pass. Decisions: sign-up 10/h per IP counting all POSTs; SQLite timeout 5 s OK; socket close 4429 after 20 refused writes; check chat.js shows 429 toast.
- backend f7dc3c8 env names aligned + manifest static; c6a0e63 sign-up 10/h; chat.js already toasts 429; 4429 reconnect with backoff. Backend done.
- devops CI+release pushed. Merged both into phase branch; fixed env names in .env.example (DJANGO_SECURE_*) 2bfa49b; 513 pass + 1 skipped (redis); check --deploy clean. Reviews: code, security re-audit, user-tester prod-like; docs-writer started.
- docs 9268576 on dev-production-release-docs (deploy.md etc.). Needs update after round-1 fixes: login 5/acct+20/IP, RELAY_TRUSTED_PROXIES, RELAY_HEALTH_HOST, CSP, admin throttle, healthz cache, CONN_MAX_AGE 0, 4429 backoff, docker CI job. Retake settings.png (version footer).
- devops round 1 fixes pushed (RC3-6, N3, N5-7, env example). docker_smoke CI job is first real image test.
- backend 3215362 fixes (528 pass); CSP allows Google Fonts; inline scripts moved to static. Merged all + docs → d24285c; 3d74094 DJANGO_CSP in env example. Docs update + user-tester recheck running.

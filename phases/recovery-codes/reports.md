# P12a recovery codes: agent reports (summary)

PR #30 (`dev-recovery-codes`), merged 30 Nov 2026. Builders ran as sub agents (Agent tool, worktree isolation) because create_session wasn't available in that session.

## idea-planner
Plan P12a (codes + operator reset + socket revoke) and optional P12b (TOTP 2FA). Found: open sockets survived password change (no per-user group); operator reset existed but undocumented; no recover route; sign-up limit 10/h vs P11a plan 5/h. User accepted all recommended answers (Q1–Q9), and later "recommended" for sign-up → 5/h.

## database-designer
`account.RecoveryCode` (user FK CASCADE, code_hash 64 hex unique, created_at, used_at null; index (user, used_at)); HMAC-SHA256 keyed from SECRET_KEY (or RECOVERY_CODE_KEY) instead of make_password (no slow-hash DoS, direct indexed lookup); set date = min(created_at); migration 0004 single CreateModel, backward-compatible.

## backend-dev
recovery.py, sessions.py (revoke_sessions scans unexpired DB sessions), user_<pk> group in both consumers, views/forms/URLs, admin, reset_password command, seed codes for maya; 58 tests. Fix round: 4001 SESSION_CHANGED for every socket (no keep logic), cycle_key on sign-out-others, PRG for new codes, signals.py revoke hook, superuser-only revoke_codes, never_cache + no code echo, sensitive_post_parameters, atomic reset_password.

## frontend-dev
recover.html, settings/security.html, banner (localStorage dismiss), Forgot link, recovery.js (copy/download/print), CSS. Fix round: 4001 immediate reconnect in chat.js/inbox.js, button hierarchy (Regenerate ghost, Turn off danger), a11y (focus new-codes heading, 8 s copy status), code hint, flex Show toggle, error lists.

## code-reviewer
No blockers. Should fix: session scan cost + error handling after password save; consumer join/leave order; revoke_codes permission; admin own-password socket close. All addressed.

## security-auditor
Medium: stolen cookie kept sockets (keep_socket_key) → fixed with 4001-for-all. Low: view-only staff revoke codes; recover echoed code / no cache header; is_active=False and changepassword didn't close sockets → all fixed. Info: throttle race (harmless), sensitive_post_parameters (fixed). Re-check clean; new info: update_fields=["password"] skip by design (documented), plaintext codes in session until next GET → orchestrator added 5-min TTL and drop on other settings pages.

## user-tester
No blockers. Refresh after codes regenerated a set → fixed by PRG. Re-test passed (PRG, 4001 reconnect, recover). Oddity: one extra inbox reject (1006) during 4001 reconnect, ends live.

## ui-ux-designer
Regenerate was primary; type scale; live regions; autocomplete attrs; Show toggle detached; banner copy; codes columns; button copy → all applied.

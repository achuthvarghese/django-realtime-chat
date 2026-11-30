# P12: account recovery without email (draft plan, awaiting confirmation)

## Findings in the current code
1. Sockets that are already open stay signed in after a password change. `connect()` checks auth only once, and there is no per-user group (`chat/channels/consumers.py`). Fix in P12a.
2. An operator reset already exists (admin, `manage.py changepassword`), but it has the same socket gap and isn't documented in `docs/deploy.md`.
3. The sign-in page has no "Forgot password?" link and there is no recovery route.
4. The sign-up limit is 10/h in code, but the P11a contract said 5/h.

## Questions (recommended answer in bold)
- Q1 Scope: **codes now (P12a), authenticator app later (P12b)** / codes only / both at once
- Q2 TOTP role: **optional 2FA at sign-in; recovery codes also unlock 2FA** / reset method only / no TOTP
- Q3 Codes: **10 codes, `xxxxx-xxxxx`, one-time, stored hashed** / 8 codes of 16 hex chars / one long key
- Q4 When codes are made: **opt-in in Settings → Security, plus a "Set up recovery" banner** / required screen after sign-up / opt-in only, no prompt
- Q5 Users with no codes: **new `manage.py reset_password <user>` plus admin, both closing sessions** / admin only / nothing
- Q6 After a reset: **sign out other sessions, close all sockets, keep the current session, show codes left** / also invalidate the remaining codes / keep other sessions
- Q7 Recovery form limits: **5 failures per 15 min per user, 20 per IP, generic error, no lockout** / hard lockout / shared counter with sign-in
- Q8 Dependencies (P12b): **pyotp + segno (inline SVG QR)** / hand-written TOTP, no QR / qrcode + Pillow
- Q9 Settings: **rename "Password" to "Security"** / add a separate "Recovery" section

## P12a: recovery codes (`dev-recovery-codes`; backend-dev + frontend-dev; database-designer first)
1. `account.RecoveryCode` model (user, code_hash, used_at, created_at) and migration 0004. Regenerating replaces the whole set in one transaction.
2. `account/recovery.py`: generate, constant-time verify, atomic mark-used, count remaining.
3. Session and socket revoke: every socket joins `user_<pk>`; `session_revoked` closes it with code 4401. Used by the password change, recovery, admin save, the command and "sign out other devices".
4. `/account/recover/` (username + code + new password), `/account/settings/security/` (regenerate after re-entering the password, sign out other devices). The old `settings/password/` redirects.
5. `manage.py reset_password <username>`; saving a user in the admin also revokes sessions.
6. Templates and JS: link on the sign-in page, recover page, Security section, show-once codes panel (Copy / Download / Print), "codes left" note, banner.
7. Demo data: codes for `maya`.
Security: codes shown once, with no-store; generic errors with a dummy hash; password validators on the new password.
Reviews: code-reviewer, user-tester, ui-ux-designer, security-auditor.

## P12b: authenticator app, optional 2FA (`dev-authenticator-2fa`; backend, frontend, devops)
TOTPDevice model with replay guard; enrol with a QR code in Security; two-step sign-in (also in the admin); a TOTP code works on the recover form; frozen-time tests.

## Effort
P12a: S (models) + M (socket revoke) + M (views and UI). P12b: M–L.

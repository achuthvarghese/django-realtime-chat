# P12a recovery codes: contract

Phase branch `dev-recovery-codes` (off master v1.0.0). Role branches: `dev-recovery-codes-backend`, `dev-recovery-codes-frontend`.
CHANGELOG heading (docs-writer later): `## Phase 12a: recovery codes`. Builders don't edit docs/ or CHANGELOG.

## Decided behaviour (user confirmed)
- Opt-in recovery codes: 10 one-time codes, format `xxxxx-xxxxx`, alphabet `23456789abcdefghjkmnpqrstuvwxyz` minus ambiguous (use `abcdefghjkmnpqrstuvwxyz23456789` → 31 chars; backend owns final constant). Input normalised: lowercase, strip spaces and dashes, then compare. Stored as HMAC-SHA256 hex only.
- Settings section "Password" renamed "Security" (key `security`, URL `/account/settings/security/`, url name `account:settings_security`). Old `/account/settings/password/` (name `account:settings_password`) keeps working: GET redirects 301→security; POST still changes password (so old forms work) but templates now post to the new password URL below.
- Security page has three cards: Change password (existing form), Recovery codes, Sign out other devices.
- Codes appear only in the POST response that generated them (no GET replay), `Cache-Control: no-store`. Never logged.
- Banner: on Security page, and on other Settings sections, a dismissible "Set up recovery codes" banner when the user has no codes. Dismiss = per-browser (localStorage key `relay.recoveryBanner.dismissed`), no server state.
- Recover flow (signed out): `/account/recover/` with username + code + new password ×2. Success: code consumed atomically, password set (AUTH_PASSWORD_VALIDATORS), all sessions and sockets of that user revoked, user signed in on this browser, redirect to `/account/settings/security/` with message "Password reset. You have N recovery codes left." Fail: one generic error "That username and code don't match." (unknown user, wrong code, used code, no codes all identical; HMAC + one lookup for timing parity). Limits: 5 failures/15 min per username and 20/15 min per IP (separate keys `recover:user:<name>` / `recover:ip:<ip>`, same shape as account/throttle.py), blocked → same generic error + status 429 "Too many attempts. Please try again later." Password validation errors shown on the password fields only after the code is verified? No: validate password fields first (form errors), then rate check, then code. A failed code with valid passwords counts a failure; password-validation errors don't consume or count.
- After any password reset/change (settings change, recover, admin save, command) and "sign out other devices": revoke other sessions + close sockets; keep the current session where there is one.
- Operator: `python manage.py reset_password <username> [--revoke-codes]`: prints a random temporary password to stdout (once), sets it, revokes all sessions and sockets. `--revoke-codes` also deletes the user's codes. Unknown user → CommandError. Admin: saving a password via the user admin change-password form also revokes sessions/sockets (signal or override). RecoveryCode admin: read-only list (user, created_at, used_at), no hash shown, action "Revoke codes".
- Demo data: `seed_demo` creates codes for `maya` and prints them in its output (documented later in demo-data.md).
- Sign-up limit stays 10/h (user to decide in PR).

## Model (account 0004_recoverycode) — from database-designer
```python
class RecoveryCode(models.Model):
    user = FK(AUTH_USER_MODEL, CASCADE, related_name="recovery_codes")
    code_hash = CharField(max_length=64)  # hex HMAC-SHA256
    created_at = DateTimeField(default=timezone.now)  # same for the set
    used_at = DateTimeField(null=True, blank=True)
    Meta: UniqueConstraint(code_hash, name="recoverycode_hash_uniq");
          Index(user, used_at, name="recoverycode_user_used")
```
Key: `RECOVERY_CODE_KEY` setting (env `DJANGO_RECOVERY_CODE_KEY`, optional) else derived `sha256(b"relay.recovery" + SECRET_KEY)`. Rotating SECRET_KEY without RECOVERY_CODE_KEY invalidates codes (doc it). Regenerate: atomic, lock user row (`select_for_update`), delete set, bulk_create 10 with one created_at. Consume: `filter(pk, used_at__isnull=True).update(used_at=now) == 1`. Opted-in = rows exist; "N left" = unused count; "Created" = min(created_at).

## Backend (backend-dev owns): account/models.py, migrations, account/recovery.py, account/sessions.py (revoke), account/forms.py, account/views.py, account/urls.py, account/admin.py, account/management/commands/reset_password.py, chat/channels/consumers.py (revoke group), core/demo_data.py / seed_demo, settings, tests.
- `account/recovery.py`: `generate(user) -> list[str]`, `verify_and_consume(username, code) -> user|None`, `remaining(user) -> int`, `status(user) -> {"enabled": bool, "remaining": int, "created_at": dt|None}`, `revoke(user)`.
- `account/sessions.py`: `revoke_sessions(user, keep_session_key=None)`: delete the user's other DB sessions (scan unexpired `Session` rows, decode `_auth_user_id`; fine at self-hosted scale, note it) and send to group `user_<pk>` (helper `user_group(pk)`) the event `{"type": "session.revoked", "keep": <session_key or "">}`. Both ChatConsumer and InboxConsumer join `user_<pk>` on connect (before accept; discard on disconnect) and on `session_revoked` close with `CloseCode.UNAUTHENTICATED` (4401) unless `self.scope["session"].session_key == keep`. No new client frame: clients already handle 4401 (room socket → /account/login/, inbox stops reconnecting).
- Views/URLs (`account` namespace):
  | URL | name | method | template/context |
  |---|---|---|---|
  | `/account/recover/` | `recover` | GET/POST | `account/recover.html`, `form` (fields `username`, `code`, `new_password1`, `new_password2`), `title "Recover account"`, `now_text "recovering…"`; signed-in GET → redirect chat |
  | `/account/settings/security/` | `settings_security` | GET | `account/settings/security.html`, context `password_form`, `recovery` (status dict), `new_codes` (list or None), `codes_form` (field `password` for regenerate) |
  | `/account/settings/security/password/` | `security_password` | POST | change password; errors re-render security page with `password_form` bound (status 400); success → redirect security with message "Password changed. Other devices were signed out." |
  | `/account/settings/security/codes/` | `security_codes` | POST | field `password` (current password) + `action` = `generate` or `revoke`. Wrong password → re-render security with `codes_form` error, 400. generate → render security (200) with `new_codes`, header no-store. revoke → redirect with message "Recovery codes turned off." |
  | `/account/settings/security/sign-out-others/` | `sign_out_others` | POST | revoke others (keep current); redirect with message "Signed out of other devices." |
  SETTINGS_SECTIONS: replace ("password","Password",...) with ("security","Security","account:settings_security").
  Context flag for banner on all settings pages: `recovery_missing` (bool) via render_settings.

## Frontend (frontend-dev owns): account/templates/account/recover.html, settings/security.html (replace password.html; keep password.html deleted or unused), settings/base.html (banner), login.html (link), account/static/account/css/settings.css + auth.css, new account/static/account/js/recovery.js.
- login.html: under the password field or near submit: `<a class="auth__forgot" href="{% url 'account:recover' %}">Forgot password?</a>`.
- recover.html extends auth_base like login; short help text: "Enter your username, one of your recovery codes, and a new password. No codes? Ask the person who runs this Relay to reset it." Link back to sign in.
- security.html cards: `.settings__section` cards with ids `security-password`, `security-codes`, `security-devices`.
  - Codes card states: off (`recovery.enabled` false): text + form (password + button "Create recovery codes", action generate). On: "N of 10 codes left · created <date>", forms to Regenerate (warns old codes stop working) and Turn off (action revoke), both need current password. Low warning when remaining ≤ 2 (`.notice--warning`).
  - New codes panel when `new_codes`: `<ol class="recovery-codes" data-recovery-codes>` with `<li><code>…</code></li>`, buttons `data-recovery-copy`, `data-recovery-download` (file `relay-recovery-codes.txt`, includes username and date), `data-recovery-print`; message "Save these now. Each works once and they won't be shown again." Works without JS (codes visible; buttons hidden without JS via `hidden` attr removed by JS).
- Banner: in settings/base.html when `recovery_missing` and section != security: `<div class="notice notice--info recovery-banner" data-recovery-banner>` "Set up recovery codes so you can get back in if you forget your password." link to security + dismiss button `data-recovery-banner-dismiss` (JS hides + localStorage). On security page itself no banner (the card covers it).
- Use Signal tokens, existing `.btn`, `.notice`, `.card`, field partial. Phone layout works. No inline scripts (CSP): load recovery.js via `{% static %}` with `defer`.

## Tests (backend): models/recovery unit tests (generate 10 unique, format, hash only, reuse fails, wrong user fails, normalisation, regenerate replaces, concurrent consume once), views (recover success/fail/generic/429, security pages, no-store, wrong password, redirects of old URL), sessions (other sessions deleted, current kept), consumers (both socket types close 4401 on revoke, kept session stays open), command, admin save revoke, seed. Frontend: template render tests if needed + Playwright check.

## Log
- frontend 66c096b pushed (dev-recovery-codes-frontend). Deviation: Regenerate/Turn off = one form, two submit buttons name=action generate|revoke. New-codes panel has data-username. Deleted settings/password.html.
- merged backend+frontend (merge commits), checks green: 586 passed
- ui-ux review in: regenerate not primary (ghost; turn off danger, consequence text by buttons), type scale sm, live regions (8s copy status; role=alert or focus heading for new codes), autocomplete attrs + code hint, Show toggle flex, banner copy/aria-label, codes 2 cols to 400px + mono font, button copy "Turn off recovery codes"/"Sign out".
- code-review in: no blockers. Should fix: sessions.py scan cost + try/except logger after password save; consumers leave_user_group order/try, join before other group_add; admin revoke_codes permission (superuser) + test; admin own password change keep_socket_key. Nits: reset_password atomic, docs notes (shared throttle, add_view/shell don't revoke).
- security audit in: M1 stolen cookie keeps sockets after password change / sign out others (fix: cycle_key, close all sockets incl own with reconnect code 4000 for kept browser... ), L2 revoke_codes admin permission, L3 recover echoes code + no never_cache, L4 is_active=False / changepassword don't close sockets (post_save hook), I5 throttle race, I6 sensitive_post_parameters.
- fixes merged: backend bfefebc, frontend 662998d; 596 passed. 4001 SESSION_CHANGED, PRG codes, signals.py revoke hook.

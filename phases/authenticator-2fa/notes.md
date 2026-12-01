# P12b authenticator app (optional TOTP 2FA): contract v1

Phase branch `dev-authenticator-2fa` (off master 34aec55). Role branches:
`dev-authenticator-2fa-backend`, `dev-authenticator-2fa-frontend`. One PR.
Confirmed (Avk, 30 Nov): 2FA optional for everyone incl. admins; turning 2FA
on also creates a recovery-code set if the user has none; no "remember this
device"; pyotp + segno; Fernet-encrypted secret.

## Behaviour
- TOTP: 6 digits, 30 s, SHA1, accepts steps t-1, t, t+1; a step is accepted
  once (replay guard: `last_used_step`); issuer from `settings.TOTP_ISSUER`
  (env `RELAY_TOTP_ISSUER`, default "Relay"), account name = username.
- "2FA on" = a TOTPDevice row with `confirmed_at` not null. Every check filters
  `confirmed_at__isnull=False`.
- **Sign-in:** password form valid → if 2FA on, do NOT call login(); store
  `request.session["2fa_pending"] = {"user": pk, "at": time.time(), "next": safe_next}`
  (cycle_key first) and redirect to `/account/login/verify/`. Pending expires
  after 5 min → redirect to login with error "Sign-in timed out. Please start again."
  Verify accepts a 6-digit authenticator code OR a recovery code (`xxxxx-xxxxx`,
  consumed). Success → login(), pop pending, redirect to next or chat. Using a
  recovery code adds message "Signed in with a recovery code. You have N left."
  (N=0 → "You have no recovery codes left. Make a new set in Settings → Security.")
  Wrong code: "That code didn't work." (field error not echoed back). Cancel
  (POST) clears pending → login page.
- Throttle (account/throttle.py, scope "2fa"): 5 failures/15 min per user, 20 per
  IP, error "Too many attempts. Please try again later." (status 429). Same scope
  for setup confirm and disable code checks.
- **Admin:** admin sign-in goes through the same two steps: `admin.site.login`
  redirects to `account:login?next=<admin next or admin index>`. Sockets never
  see the half state (no login() until step 2).
- **Settings → Security, "Authenticator app" card:**
  - Off: short text + form "Set up" with current password → POST setup.
    Wrong password: "Your password was entered incorrectly." (reuse existing text if any).
  - Setup pending (unconfirmed row, < 1 h old): QR code (inline SVG), the key in
    groups of 4 ("ABCD EFGH …") with a Copy button, a code field "Enter the
    6-digit code" → POST confirm; a "Cancel" button → POST cancel (deletes row).
  - Confirm success: set confirmed_at, claim step; if user has no recovery codes,
    generate a set and show it once (existing NEW_CODES_KEY session PRG path);
    sign out other devices (cycle_key + revoke_sessions keep current). Message:
    "Authenticator app turned on. Other devices were signed out." (+ " Save your
    new recovery codes below." when generated).
  - On: "On since <date>", form "Turn off" with current password + code (TOTP or
    recovery) → POST disable → delete row, revoke other sessions, message
    "Authenticator app turned off. Other devices were signed out." Recovery codes stay.
  - Re-running setup while pending replaces the secret. Unconfirmed rows older
    than 1 h are ignored and deleted on the next setup / by `cleanup` helper.
- **Recover** (`/account/recover/`): code field label "Recovery or authenticator
  code"; a 6-digit code for a user with 2FA on is checked as TOTP (replay claim);
  otherwise as a recovery code. Same generic error and throttle. 2FA stays on.
- **Operators:** `manage.py reset_password <user> --remove-2fa` deletes the
  device; admin user action "Remove authenticator app" (superuser only, like
  "Revoke codes"); user admin list column "2FA" (boolean).
- Demo data: user `lee` gets 2FA on; the seed command prints lee's key and a
  `otpauth://` URI once (like it prints maya's recovery codes). maya stays without 2FA.

## Model (database-designer)
```python
class TOTPDevice(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="totp_device")
    secret = models.CharField(max_length=200)  # Fernet token of the base32 secret
    created_at = models.DateTimeField(default=timezone.now)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_used_step = models.BigIntegerField(default=0)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(last_used_step__gte=0), name="totp_step_nonneg")]
```
Migration `account/0005_totpdevice` (CreateModel only).
Key: `settings.TOTP_KEYS` from env `DJANGO_TOTP_KEY` (comma-separated Fernet keys,
first encrypts; MultiFernet). Empty → derive one key:
`urlsafe_b64encode(sha256(b"relay.totp" + SECRET_KEY).digest())`.
Decrypt failure → treat as no usable device (log warning, never 500): sign-in
step 2 then accepts only recovery codes.
Replay claim: `filter(pk=, confirmed_at__isnull=False, last_used_step__lt=step).update(last_used_step=step)`
(setup confirm claims on the unconfirmed row in the same transaction as setting confirmed_at).
Compare all three steps with hmac.compare_digest. Deps pinned in requirements.txt:
`pyotp~=2.9` (or installed version), `segno~=1.6`, `cryptography~=<installed major.minor>`.

## Module `account/totp.py` (backend)
`status(user) -> {"enabled": bool, "pending": bool, "confirmed_at": dt|None}`,
`start_setup(user) -> device`, `setup_details(device) -> {"qr_svg", "secret_groups", "uri"}`,
`confirm(user, code) -> bool`, `verify(user, code) -> bool` (claims step),
`disable(user)`, `cleanup()`.

## URLs (all in account/urls.py, POST ones CSRF-protected, sensitive_post_parameters)
| URL | name | method |
|---|---|---|
| `login/verify/` | `account:login_verify` | GET, POST (`code`) |
| `login/cancel/` | `account:login_cancel` | POST |
| `settings/security/authenticator/setup/` | `account:totp_setup` | POST (`password`) |
| `settings/security/authenticator/confirm/` | `account:totp_confirm` | POST (`code`) |
| `settings/security/authenticator/cancel/` | `account:totp_cancel` | POST |
| `settings/security/authenticator/disable/` | `account:totp_disable` | POST (`password`, `code`) |
Errors re-render the Security page with status 400 (429 when throttled), like the codes form.

## Template context (backend provides, frontend renders)
- Security page adds: `totp` (status dict), `totp_setup` (dict above, only while
  pending, else None), `totp_start_form` (field `password`), `totp_confirm_form`
  (field `code`), `totp_disable_form` (fields `password`, `code`). Forms use the
  existing BaseForm/text_input/password_input helpers; code inputs:
  `autocomplete="one-time-code"`, `inputmode="numeric"` for the 6-digit-only
  field (confirm), plain text for fields that also take recovery codes.
  Pages showing the QR/key send `Cache-Control: no-store`.
- `account/login_verify.html` (extends auth_base.html): context `form` (field
  `code`), `title` "Two-step sign-in", `now_text` "verifying…", `username`.
  Heading "Enter your code", text "Open your authenticator app and enter the
  6-digit code for Relay (@username). Lost your phone? Use a recovery code."
  Submit "Verify"; secondary button "Cancel" posting to `account:login_cancel`.

## Ownership
- backend-dev: model, migration, account/totp.py, forms, views, urls, admin,
  reset_password, seed_demo, settings (TOTP_KEYS, TOTP_ISSUER), requirements,
  tests (frozen time; mock time.time or pyotp at), minimal working templates are
  frontend's — backend may add a bare `login_verify.html` only if needed for its
  tests and frontend replaces it (frontend wins on conflicts in templates/static).
- frontend-dev: templates (`login_verify.html`, Security card in
  `settings/security.html`, recover label is backend form), CSS in
  account/static/account/css, JS (copy key; reuse recovery.js patterns), QR on a
  light card with a quiet zone so it scans in dark mode, phone layout, and the
  deferred fix "extra inbox reconnect round (1006) after a 4001 close"
  (chat/static/chat/js/inbox.js, chat.js). Verify with Playwright.
- orchestrator: merge, docs (docs-writer), PR.

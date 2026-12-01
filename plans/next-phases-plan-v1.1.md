# Relay: next phases plan, v1.1

Confirmed by Avk on 30 Nov 2026: all recommended answers (D1–D8, the first option in each row). v1.0 was the draft.
Starting point: `master` at 34aec55, release v1.1.0 (recovery codes
merged in #30, test-hang fix in #31).

## Order at a glance

| # | Phase | Branch | Size | Team |
|---|---|---|---|---|
| 1 | P12b authenticator app (optional 2FA) | `dev-authenticator-2fa` | M–L | database-designer, backend, frontend, devops; security audit |
| 2 | P10e command palette and slash commands | `dev-command-palette` | M | backend, frontend; performance check on search |
| 3 | P11b shortcuts sheet and group colours | `dev-shortcuts-colours` | S–M | frontend (backend for the colour field) |
| 4 | P11c polish backlog and deferred fixes | `dev-polish-backlog` | M | backend, frontend |
| 5 | "Calm and private" series C1–C5 | one branch each | planned later | each gets its own plan |

Each phase is one branch off `dev`, one PR into `master`, docs and CHANGELOG
in the same PR, then a `claude-memory` update after the merge. A release tag
(v1.2.0, ...) can follow any merged phase; recommended after P12b and after P11c.

Outside the phases: deploying v1.1.0 on the home server (`docs/deploy.md`) is
still Avk's step.

## Phase 1: P12b authenticator app (optional 2FA)

Goal: people can turn on a second step at sign-in with an authenticator app
(Google Authenticator, 1Password, Aegis...). Off by default.

Scope
1. `account.TOTPDevice` model (user one-to-one, encrypted or keyed secret,
   confirmed_at, last_used_step for the replay guard) and migration 0005.
   database-designer designs it first.
2. Settings → Security: "Authenticator app" card. Set up = re-enter password,
   scan a QR code (segno, inline SVG, no image files) or type the key, confirm
   with a 6-digit code. Turn off = password plus a current code or a recovery
   code.
3. Two-step sign-in: after the password the session holds only a pending,
   short-lived (5 min) "half signed in" marker; `/account/login/verify/` takes
   the 6-digit code or a recovery code, then calls `login()`. Sockets never
   see the half state (they still require a full session).
4. Admin sign-in goes through the same two steps (admin login view redirects
   to Relay's sign-in).
5. `/account/recover/` accepts a current authenticator code as well as a
   recovery code.
6. Limits: 5 wrong codes per 15 min per user and 20 per IP (reuse
   `account/throttle.py`), generic errors, a code accepted once only (replay
   guard), ±1 time step of drift.
7. Turning 2FA on or off signs out other devices (reuses `revoke_sessions`
   and the 4001 socket close).
8. `manage.py reset_password` and the admin "Revoke codes" also offer to
   remove the authenticator, so an operator can rescue a locked-out person.
9. Folded-in debt from 12a: the extra inbox reconnect after 4001. The
   `revoke_sessions` full scan stays deferred (database-designer: not needed
   at self-hosted scale). Secret stored Fernet-encrypted under
   `DJANGO_TOTP_KEY` (falls back to SECRET_KEY); recover accepts a recovery
   code or an authenticator code.
10. Demo data: `lee` gets 2FA with a printed key; tests use frozen time.
    devops: add `pyotp` and `segno` pins, pip-audit stays green.

Reviews: code-reviewer, user-tester, ui-ux-designer, security-auditor.

## Phase 2: P10e command palette and slash commands

Goal: ⌘K / Ctrl+K opens one search box for chats, people and messages, and
"/" in the composer offers commands, as drawn in `p9-p11-ui.html` (#13).

Scope
1. Palette popover: sections Chats, People, Messages; arrow keys, Enter,
   Esc; phone opens it from the search icon in the header.
2. Message search endpoint `/chat/search/?q=` that only returns messages the
   viewer can see (`visible_for`, current rooms, not deleted), newest first,
   20 results, at least 2 characters, rate limited. SQLite `LIKE` first;
   full-text later only if it's slow (performance-profiler measures with demo
   data x50).
3. Opening a message result jumps to it in its room (reuses the replies
   "jump to the original" path).
4. Slash commands in the composer, same popover style as @: `/clear`,
   `/invite @name` (groups), `/leave`, `/me text`.
5. The open decision about editing and deleting after clearing history
   (below) is settled here, since `/clear` and the clear dialog change in this
   phase.

Reviews: code-reviewer, user-tester, ui-ux-designer, security-auditor
(search must not leak hidden messages), performance-profiler.

## Phase 3: P11b shortcuts sheet and group colours

1. "?" opens a sheet with every shortcut; also linked from the sidebar footer.
2. Group colours: 8 preset colours for a group's avatar, set by admins in the
   details panel; live over `room_changed`; checked for contrast on all six
   palettes in light and dark.

Reviews: code-reviewer, user-tester, ui-ux-designer.

## Phase 4: P11c polish backlog and deferred fixes

Visible fixes: badge and preview contrast in Slate and Paper (incl. Paper
light preview 4.15:1), clearing unread counts across tabs, 44 px phone back
button, mute without JavaScript, fresh README screenshots, day dividers at
midnight, "Added to X" live region, near-bottom snap on reactions.

Performance (from 10d): `room_summaries_for_users` (~670 ms with 50 people),
one `notify_inboxes` send per member, bulk rate-limit calls.

Reviews: code-reviewer, user-tester, ui-ux-designer, performance-profiler.

## Phase 5: "Calm and private" series (later)

C1 catch-up (new-messages line, jump to latest, drafts, "What you missed"),
C2 quiet hours and "send when they're available", C3 whispers, C4 privacy
(optional read receipts), C5 guest drop-in rooms. Each gets its own short plan
and questions when it comes up; not planned in detail here.

## Open decisions for Avk (recommended answer first)

| # | Question | Options |
|---|---|---|
| D1 | Order | **TOTP → palette → shortcuts/colours → polish** / palette first (more visible) / polish first |
| D2 | Who must use 2FA | **Optional for everyone, including admins** / required for staff and superusers / optional, with a reminder banner for admins |
| D3 | Recovery codes and 2FA | **Turning on 2FA also makes a recovery code set if you don't have one** / codes stay separate / 2FA can't be turned on without codes |
| D4 | "Remember this device" | **No, ask for a code at every sign-in** / remember for 30 days (signed cookie) |
| D5 | Edit or delete your own messages after clearing history (open since 10c) | **Clear dialog says your messages stay for others, with a checkbox "Also delete my messages for everyone"** / keep today's rule (cleared = out of reach) and only add the warning / keep cleared messages editable from a "Your messages" list |
| D6 | Message search scope | **All your current rooms, only what you can still see** / only the open room / no message search, chats and people only |
| D7 | `/me` | **New "action" message kind ("* maya waves"), one migration** / plain text with no special look / drop `/me` |
| D8 | Group colours | **Admins pick from 8 presets; default stays the generated colour** / any member can pick / skip colours |

After the OK, each phase starts with its own contract in
`<scratchpad>/team/<phase>/notes.md` as CLAUDE.md describes.

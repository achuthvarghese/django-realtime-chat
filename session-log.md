# Session log

## Standing rules (from the user)

- Plan in phases and steps, get confirmation, then develop. Ask questions
  when something is unclear.
- Code review, test, debug, repeat.
- Report only the main actions and results unless asked for more.
- No co-author lines in commits or PR descriptions.
- One descriptive branch off `dev` and one PR into `dev` per case (from
  PR #34, 2026-12-01). Releases: `Release vX.Y.Z` PR from `dev` into
  `master`, tag on `master`, then bring `dev` level. Hotfixes are the only
  other PRs into `master`. See `docs/branching.md`. Update all docs, create
  new ones.
- **Temporary (2026-12-02, until the current phases are completed):** keep
  `dev` and `master` in sync. After each phase PR merges into `dev`, open a
  sync PR `dev` → `master` (no tag, no release heading); after the user
  merges it, fast-forward `dev` to `master`. First one: PR #37.
- Git identity: the repository owner, the same author as the project's
  existing commits (read it from `git log`; resets on session restart,
  check before committing). No email address in any file.
- This `claude-memory` branch keeps session records; never merge it.
  **Update it after every merged PR** with the phase's notes, reports,
  screenshots and mockups, and this log.
- Don't wait for the user after a usage limit: schedule a check-in just
  after the reset time and resume every stopped agent and session.
- Reply in English, even when the user writes in another language.
- Keep replies short (tables, key results); detail only when asked/unclear.
- One fresh orchestrator session per phase, started by the user in their
  claude.ai project; it reads CLAUDE.md and this log. Agent models: Opus
  plan/audit, Sonnet build/review, Haiku docs.
- After **every** merged PR (phase, release, hotfix), update this branch
  right away and mirror it into the project library (`/mnt/project-files/`,
  plus master's Claude files under `repo-claude/`). An hourly scheduled task
  in the "Copy memory files into project library" thread backs this up.

## Pull request history

| PR | Branch | Phase |
| --- | --- | --- |
| #5 | master | Initial import |
| #6 | dev-p0 | Phase 0: foundation |
| #7 | dev-p1 | Phase 1: security and bug fixes |
| #8 | dev-design-system | Phase 2: Signal design system |
| #9 | dev-auth-screens | Phase 3: home, sign in, create account |
| #10 | dev-chat-screen | Phase 4: chat screen |
| #11 | dev-start-chats | Phase 5a: start chats |
| #12 | dev-settings | Phase 5b: settings |
| #13 | dev-message-actions | Phase 5c: message actions and history |
| #14 | dev-live-presence | Phase 5d: presence, typing, unread |
| #15 | dev-touch-actions | Fixes after phase 5 |
| #16 | dev-docs-overhaul | Phase 6: documentation |
| #17 | dev-demo-data | Demo data |
| #18 | dev-account-ux | Account UX and username rules |
| #19 | dev-group-admins | Phase 9a: group admins |
| #20 | dev-live-rooms | Phase 9b: live rooms |
| #21 | dev-agents | Claude Code agents (11), CLAUDE.md orchestrator playbook |
| #22 | dev-live-rooms-fixes | Phase 9c: live-room fixes (first agent-team phase) |
| #23 | dev-agent-sessions | Builders run as sub sessions; git author read from history |
| #24 | dev-replies | Phase 10a: replies (first phase with builder sub sessions) |
| #25 | dev-reactions | Phase 10b: reactions |
| #26 | dev-mentions | Phase 10c: mentions |
| #27 | dev-notifications-mute | Phase 10d: notifications and mute |
| #28 | dev-production-release | Phase 11a: production release |
| #29 | dev-release-v1 | CHANGELOG: v1.0.0 release notes |
| #30 | dev-recovery-codes | Phase 12a: recovery codes |
| #31 | dev-test-hang-fix | Close leftover test sockets, test/job timeouts, release updates existing GitHub Release; v1.1.0 notes |
| #32 | dev-authenticator-2fa | Phase 12b: authenticator app (optional TOTP 2FA) |
| #34 | claude/project-thread-qijl22 | Branching: work goes into `dev` by PR; releases take `dev` into `master` and tag it (first PR into `dev`) |
| #33 | dev-release-v1.2 | CHANGELOG: v1.2.0 release notes |
| #35 | dev-command-palette | Phase 10e: command palette and slash commands (into `dev`) |
| #36 | dev-shortcuts-colours | Phase 11b: keyboard shortcuts sheet and group colours (into `dev`) |
| #37 | dev → master | Sync (no tag) |
| #38 | dev-polish-backlog | Phase 11c: polish backlog (into `dev`) |
| #39 | dev → master | Sync (no tag); dev fast-forwarded to master 11f65d7 |
| #40 | dev-perf-fanout | Phase 11d: faster fan-out (into `dev`) |
| #41 | dev → master | Sync (no tag); dev fast-forwarded to master 4742f38 |
| #42 | claude/project-thread-f54o22 | Record step after every merged PR + project library sync (into `dev`) |
| #43 | dev-tab-sync-fixes | Phase 11e: clearing a chat clears its badges in your other tabs (into `dev`) |
| #44 | dev-release-v1.3.0 | CHANGELOG: v1.3.0 release notes (into `dev`; Unreleased split into P11e/11d/11b sections) |
| #45 | dev → master | Release v1.3.0 (merged 3 Dec, merge commit ed8cb03); dev fast-forwarded to ed8cb03 |
| #46 | dev-async-delivery | Phase 13: async delivery (into `dev`, merged 4 Dec) |
| #47 | dev-signout-sockets | Sign-out closes the browser's other tabs (into `dev`, merged 4 Dec) |
| #48 | dev-privacy-settings | Phase C4: privacy (into `dev`, merged 4 Dec, 8a47a8f) |

## Key decisions

- **Memory sync (2026-12-03, PR #42):** Avk asked that `claude-memory` be
  updated after every merge and copied to the project library every time.
  Written into CLAUDE.md step 9 and its "Project library" paragraph.

- **Branching (2026-12-01, PR #34):** history analysis (PRs #1–#32, merge
  commits, push feed) showed features went straight into `master` and `dev`
  was only a mirror. The user switched to role → `dev-<feature>` → `dev` by
  PR; release PR `dev` → `master` + tag. Open: make `dev` the GitHub default
  branch so new sessions read the new `CLAUDE.md` before the next release.
  Diagrams: `phases/branching-strategy/`.

- **Design:** Signal design system; palettes as a theme setting; compact
  threads; responsive (desktop, tablet rail, phone). Theme only in Settings
  (signed-out pages keep a theme menu).
- **Usernames:** 3–30 chars, lowercase letters, digits and `_`, start with a
  letter, no trailing or double `_`, unique; existing ones renamed by
  migration.
- **Account menu:** the whole footer row is the menu button with a chevron
  (Option A); Settings has sections added as features land.
- **Groups (P9a):** any member adds people; only admins rename, remove,
  delete and change admins; multiple admins; creator is admin; the only
  admin can't step down; when the last admin leaves, the longest-standing
  member becomes admin; the last member leaving deletes the group; existing
  groups got their earliest member as admin. Error messages come from a
  fixed code table (CodeQL finding).
- **Muting:** no "unmute all"; unmute selected chats only.
- **Live rooms (P9b):** the room list updates over the inbox socket
  (`room_added`, `room_changed`, `room_removed`); the "Refresh" prompt was
  removed.
- **Sub agent vs sub session:** builders (backend, frontend, devops) run
  as sub sessions with their own container and `send_message`; reviewers,
  planner, database designer and docs writer stay sub agents.
- **Agents:** 11 agents in `.claude/agents/` (7 read-only reviewers, 4
  builders). The main session is the orchestrator; builders work in
  worktrees on `dev-<phase>-<role>` branches, and one PR per phase.
  Builders have no SendMessage tool, so the orchestrator relays messages
  between them.
- **Phase 9c (live-room fixes):** per-socket visibility (`visible_to`),
  join-then-check room sockets, group events after commit, one
  `room_changed` frame (also on add/remove/leave), grouped-query
  summaries, `room_refresh` inbox frame, `/chat/rooms/summaries/` with a
  resync on every inbox connect, `/chat/?room=` redirect with a notice,
  SQLite `timeout` 20 + `IMMEDIATE` transactions, redesigned gone pane and
  new-row animation. Details in `phases/live-rooms-fixes/`.
- **Phase 10a (replies):** live, privacy-safe quotes (`Message.reply_to`
  SET_NULL, one check constraint), per-viewer `reply_to` objects and split
  sends, fixed reply error, error frames carry `for`, history 1 query/page,
  `before=` rejects hidden ids; action bar with roving keyboard navigation
  (transcript = one Tab stop), reply bar joined to the composer, jump to the
  original (≤10×100 pages). Details in `phases/replies/`.
- **Phase 10b (reactions):** fixed set of 6 emoji (keys, not characters),
  several per person, names shown to viewers, kept after leave/clear;
  `Reaction` model + 0006; `react` / `reactions_updated` frames, per-user rate
  limit 10/5 s in the cache (Redis cache when REDIS_URL is set), 503 on a busy
  DB; chips with tooltips and a names line on touch, picker, grouped action
  bar; 32px phone chips with a 44px tap area. Details in `phases/reactions/`.
- **Phase 10c (mentions):** P10c split from notifications: mentions now,
  P10d notifications and mute next (command palette → P10e). No bell, no
  @everyone. Server-matched @username (casefold, boundaries, longest wins,
  ≤200 @), `Mention` + 0007 (state-only M2M), "@" badge = unread mentions +
  replies to you that you can see, counts capped at 100 (99+). **Rule:**
  Mention rows record the text (kept on clear history); every "for you"
  reader must filter visible_for — P10d notifications must too. Details in
  `phases/mentions/`.

- **Phase 12a (recovery codes):** v1.0.0 tagged and released first. No
  email. Opt-in 10 one-time codes (`xxxxx-xxxxx`, HMAC-SHA256 keyed from
  SECRET_KEY or `DJANGO_RECOVERY_CODE_KEY`), `RecoveryCode` + 0004;
  `/account/recover/` (generic error, 5/user + 20/IP per 15 min);
  Settings "Password" → "Security" (codes need current password, shown once
  via session PRG ≤5 min, sign out other devices); every socket of the user
  closes with **4001 SESSION_CHANGED** after a password change/revoke and
  reconnects (old cookie → 4401); `account/signals.py` revokes on password
  hash change or deactivation (not on `update_fields=["password"]`);
  `manage.py reset_password`; superuser-only admin "Revoke codes"; sign-up
  limit now **5/h** (user chose recommended). Builders ran as sub agents
  (no create_session available). Details in `phases/recovery-codes/`.

- **Phase 12b (authenticator app):** plan `plans/next-phases-plan-v1.1.md`
  (all recommended answers, D1–D8). Optional for everyone incl. admins; no
  "remember device"; turning on makes recovery codes if none. `TOTPDevice` +
  0005, Fernet secret under `DJANGO_TOTP_KEY` (comma list for rotation,
  SECRET_KEY fallback), atomic step claim, ±1 drift; two-step sign-in
  (pending marker 5 min, tied to password hash), admin login redirects to
  site sign-in; scope "2fa" 5/user + 20/IP per 15 min. **Security change:**
  /account/recover/ takes recovery codes only (TOTP alone was a one-factor
  takeover). Sockets of a signed-out session accept then close 4401 (before:
  refused handshake = endless 1006); inbox also goes to sign-in on 4401.
  `reset_password --remove-2fa`, admin action. Demo: lee has 2FA. Builders
  ran as sub agents in worktrees. Details in `phases/authenticator-2fa/`.

- **Phase 10e (command palette):** plan `plans/p10e-command-palette.md`
  (Avk 1 Dec: all recommended Q1–Q5). ⌘K on the chat page only; search
  `/chat/search/` (visible_for, current rooms, not deleted, 20 newest, ≥2
  chars, 20/10 s charged only on real queries); `?room=&message=` jump;
  `/clear` `/invite` `/leave` (groups only; in a DM a toast, not sent) `/me`;
  unknown `/word` sent as text; `Message.Kinds.ACTION` + chat/0009,
  `CONVERSATION_KINDS`; `/me` can't be a reply; clear dialog "Also delete my
  messages for everyone" (all own messages incl. cleared ones, soft delete,
  reactions + mentions removed, per-viewer `messages_deleted`); clear frame
  reaches all your tabs; summaries rows `last_kind`/`last_name`. Builders ran
  as sub agents in worktrees. Deferred: SQLite non-ASCII case folding,
  search scan cap/FTS/trigram, `?around=` history, delete_mine frame size
  (author/range frame), "Group · N members" in the palette. Details in
  `phases/command-palette/`.

- **Phase 11b (shortcuts and group colours):** plan `plans/p11b-shortcuts-colours.md`
  (Avk 1 Dec: all recommended Q1–Q5). "?" (chat page, outside text-like
  fields) and the account menu open a shortcuts sheet listing only existing
  keys. `Room.color` (8 presets) + chat/0010; admins only (group action
  `color`, error `bad_color`), no system message, live via `room_updated` /
  `room_changed`; blank keeps the accent. Two tone sets: deep (white
  initials) on light surfaces, soft (dark initials) on dark surfaces and the
  sidebar chrome. Built directly by the orchestrator (no builder sessions).
  Deferred: room colour in palette message hits, JS tests for colour
  frames, fresh docs/images. Seed note: arjun is also a Design team admin.
  Details in `phases/shortcuts-colours/`.

- **Phase 11c (polish backlog):** plan `plans/p11c-polish-backlog.md` (Avk
  2 Dec: all recommended Q1–Q5; performance split out to P11d). Inbox frame
  `room_read` (only when messages from others were newly read; ≤3 queries),
  `room_added.added_by` + `#rooms-status` live region, `room_refresh.deleted`
  (single deletes) closes notifications, `throttle.clear_account` after a
  correct 2FA code (per-IP kept). Slate `--on-accent #0b1424`, Paper accent
  `#cf2e33`, Paper `--preview-opacity`/`--time-opacity` 0.9. 44 px phone
  back, midnight divider relabel (`data-date`), reaction snap only at the
  very bottom, README shots refreshed (256-colour PNGs). Dropped: 4001
  reconnect (fixed), second 2FA tab page (exists), mute without JS, palette
  hit colour. Built directly by the orchestrator. Details in
  `phases/polish-backlog/`.

- **Phase 11d (faster fan-out):** PR #40 (merged 2 Dec), sync #41. Avk: all
  recommended (stale counts skipped in the browser; async consumer rewrite
  deferred). `presence.room_counts_for_users` (one query, capped
  correlated counts, per-row EXISTS for mentions/replies); `inbox.message`
  carries `counts`; `realtime.send_to_inboxes` (one hop + gather);
  `ratelimit.hit_many`; bounded `room_summaries_for_users`; `room_read.read_at`
  + inbox.js `staleCounts`. 50-member bench: 305 → 8 queries/message, last
  frame 460 → 230 ms, summaries 860 → 67 ms; first room frame +60 ms
  (shared sync thread). Details in `phases/perf-fanout/`.

- **Phase 11e (badges after clearing):** PR #43 (merged 3 Dec). Plan
  `plans/next-phases-plan-v1.2.md`; Avk chose "tab-sync fix, then v1.3.0".
  A clear that announces no deletions now sends the clearer's inbox a
  `room_refresh`. Built directly. Deferred: late room_activity race after a
  clear. Details in `phases/tab-sync-fixes/`.

- **Phase 13 (async delivery):** PR #46 (merged 4 Dec). Async consumers with a sync core,
  two-call save with a background follow-up, typing off the DB thread, shared inbox send gate,
  Redis pool 1000. First room frame 70 → 16 ms, typing under load 149 → 18 ms. Details in
  `phases/async-delivery/`.
- **C4 privacy:** PR #48 (merged 4 Dec). `plans/c4-privacy.md`, Avk: all recommended (receipts
  on by default, reciprocal, "Seen" / "Seen by N", hide online status reciprocal, no typing hide,
  muted chats as usual). Settings → Privacy, `seen` frame to authors, receipt endpoint. Details in
  `phases/privacy/`.
- **C3 whispers (planned, 4 Dec):** `plans/c3-whispers.md`, Avk: all recommended (`/whisper` +
  chip, replies forced to same people, non-recipients see nothing, fixed recipients, any number but
  not the whole group, `/me` whispers allowed). Building on `dev-whispers`.

## Roadmap

Plan v1.2 (3 Dec 2026, `plans/next-phases-plan-v1.2.md`): P11e tab-sync fix
(MERGED #43) → release v1.3.0 (#44, #45 merged; tag pending, Avk pushes it) → P13 async
delivery (MERGED #46) → sign-out closes other sockets (MERGED #47) → C4 privacy (MERGED #48) →
C3 whispers (building) → C2 quiet hours (Avk 3 Dec order) → C1 catch-up, C5 guest rooms later.


Decided after P10d (29 Nov 2026):
1. **P11a production release** — MERGED (#28). v1.0.0 notes (#29), tag `v1.0.0` and GitHub Release done (29 Nov). Next for the user: deploy with docs/deploy.md.
   Deferred: hash-locked requirements, self-hosted fonts (drop Google from
   CSP), image digests. Was:
   release tags `vX.Y.Z` on master → GitHub Release → CI-built Docker image
   (recommended over a production branch); hardening (rate limits on login,
   sign-up and messages; Redis timeout bug; SQLite backups; static files;
   logging; health check with version; browser tests in CI); then deploy.
2. **Password reset**: P12a recovery codes MERGED (#30). P12b MERGED (#32).
   Was: **P12b authenticator app** (optional TOTP 2FA at sign-in incl. admin, pyotp +
   segno inline-SVG QR, TOTP code also accepted on /account/recover/;
   needs database-designer; builders backend, frontend, devops).
3. P10e command palette — MERGED into `dev` (#35), not yet released.
   P11b shortcuts sheet and group colours — MERGED into `dev` (#36, 2 Dec), not yet released. P11c polish backlog — MERGED into `dev` (#38, 2 Dec); sync #39 merged, dev = master 11f65d7. P11d faster fan-out — MERGED into `dev` (#40, 2 Dec); sync #41 merged 3 Dec, dev = master 4742f38. Follow-ups: async room/inbox delivery (shared sync thread), clear-chat badge in other tabs.
4. P11 polish: shortcuts help, group colours (8 presets), and the "worth
   doing" backlog (badge/preview contrast in Slate/Paper, clearing counts
   across tabs, 44 px phone back button, mute without JS, README shots).
5. "Calm and private" series: C1 catch-up (new-messages line, jump to
   latest, drafts, "What you missed"), C2 quiet hours and "send when
   they're available", C3 whispers (visible to chosen members, using
   `visible_for`), C4 privacy (optional read receipts, Settings → Privacy),
   C5 guest drop-in rooms (link, random name, expiry).
- Decided (D5, 30 Nov): clear dialog warns your messages stay for others,
  with a checkbox "Also delete my messages for everyone" — build in P10e.
  Other P10e decisions: message search over all current rooms (visible only),
  `/me` as a new "action" message kind; P11b: admins pick from 8 group colours.
- Deferred from 10d: bulk rate-limit calls and piggybacking notify on
  `inbox.message` (49-mention case), `room_summaries_for_users` ~670 ms with
  50 people, notify_inboxes one send per member, closing notifications for
  deletes in rooms not open in that tab, plain preview contrast in Paper
  light (4.15:1).
- Deferred from 12b: revoke_sessions full scan, scheduled cleanup of
  unconfirmed setups, clearing 2fa counters on success, friendly page for a
  second verify tab (CSRF page), fresh docs/images screenshots.
- Deferred from 12a: extra inbox reconnect round (1006) on 4001,
  revoke_sessions scans all unexpired sessions, recover throttle race
  (harmless), ResourceWarning unclosed sqlite in threaded tests.
- Older deferred polish (9c–10c): day dividers at midnight, room-check
  timing edge cases, "Added to X" live region, `?around=<id>` history,
  reaction delta frames, edit-box autocomplete, near-bottom snap on
  reactions.

## Open questions for the user

- (none open) The typing/room_updated question was settled by the
  security audit: room_updated goes to current members; typing is covered
  by the join-then-check order and after-commit revokes.


## Releases
- v1.0.0 tag (cfd8dce): release run cancelled (test hung 6 h); no image.
- v1.1.0 (34aec55): released 2026-11-30, run 46349454619 success; image ghcr.io/achuthvarghese/relay:1.1.0; GitHub Release "Relay 1.1.0" with notes. Next for the user: deploy on the home server (docs/deploy.md).
- v1.3.0 (ed8cb03): Release PR #45 merged 3 Dec. The session couldn't push the tag (git tag push and the refs API are refused by the cloud proxy), so Avk pushes `v1.3.0` on ed8cb03; the release workflow then builds the image and the GitHub Release from the `## v1.3.0 (2026-12-03)` section. Proposed: end the temporary dev→master sync rule now that releases take over (Avk to confirm).
- v1.2.0 (tag on 555eaae by Avk, before #33 merged): image ghcr.io/achuthvarghese/relay:1.2.0 built (run 46566979871); github_release job failed (no CHANGELOG section at the tag); Avk created the GitHub Release by hand (notes to paste: releases/v1.2.0-notes.md in project files). Lesson: merge the notes PR before tagging. #33 merged later; dev fast-forwarded to master 4eca94e.

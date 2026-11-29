# Phase P10d: notifications and mute (branch `dev-notifications-mute`)

Mute per chat plus desktop browser notifications while the tab is hidden. Base: master 722abc5. One PR. CHANGELOG heading: `## Phase 10d: notifications and mute`. (P10e is the command palette, separately.)

## Decided by the user
- **Mute is quiet, not silent:** a muted chat keeps counting unread in the background but the count is hidden; it is left out of the tab title; "@" (mentions + replies to you that you can still see) still shows and still notifies. Row dimmed with a bell-off icon; order unchanged; lasts until unmuted. Leaving/removal resets it (stored on Membership). Muting a direct chat is allowed (then it never notifies). No reaction notifications in a muted chat.
- **Where:** Mute/Unmute toggle in Details ("This chat"), plus Settings → Notifications: list of muted chats (most recently muted first) with checkboxes and "Unmute selected" (no unmute all). No bell list.
- **Browser notifications:** desktop browsers only (no service worker; phones show "Not supported in this browser"). Only while the tab is hidden. Permission is asked only from the "Turn on" button in Settings. The on/off switch is per device (localStorage); the event checkboxes are per account.
- **Events (account settings, all default on):** Direct messages, Mentions, Replies, Reactions to your messages, Show message text.
- **Rules:** direct chats: every message notifies. Groups: mentions of you and replies to your messages you can still see. Never for your own messages or reactions. Mentions added by an edit never notify. Reactions: only the message author, only if they are a current member who can see the message, and not muted.
- **Content:** title + body; body is a 100-character (code point) excerpt + "…" when cut; with "Show message text" off, no text leaves the server (generic body).
- **Tags:** `room:<room id>` for messages (newer replaces older, `renotify: true`), `reaction:<message id>` for reactions. Several tabs: a hidden tab stays quiet while another Relay tab was visible in the last ~2 s (BroadcastChannel).
- **Click:** focus the window, open `/chat/?room=<id>` in the same tab if that room isn't already open, close the notification. Opening a room / the tab becoming visible closes that room's notifications (this tab's).
- **No custom sound** (system default). **Rate limit:** 10 notifications per 60 s per recipient, extra dropped silently (counts still update).
- **Notifications only on the chat page** (only it opens the inbox socket); document it. HTTPS needed outside localhost (`isSecureContext`); document it.
- **Without JavaScript:** Settings event checkboxes post a form (Save button in `<noscript>`, like Appearance; with JS each checkbox saves on change, "Saved." status). "Unmute selected" and the Details Mute toggle are plain POST forms that redirect back. The device block shows "Needs JavaScript".
- **P10c rule applies:** every "for you" reader filters by `visible_for` and current membership.

## Owners
| Builder (sub session) | Branch | Files |
| --- | --- | --- |
| backend-dev | `dev-notifications-mute-backend` | `chat/models.py`, `chat/migrations/0008_membership_muted_at.py`, `account/models.py`, `account/migrations/0003_notification_preferences.py`, admin, new `core/ratelimit.py`, `chat/reactions.py`, new `chat/notifications.py`, `chat/channels/consumers.py`, `chat/presenters.py`, `chat/views.py`, `chat/urls.py`, `account/views.py`, `account/forms.py`, `account/urls.py`, `core/demo_data.py` (+ seed), tests. Templates: **backend writes the first version** of `account/templates/account/settings/notifications.html` (working no-JS forms, with the hooks below) and the Mute form in `chat/templates/chat/partials/details.html`; frontend then styles/enhances them (coordinate by `send_message`). |
| frontend-dev | `dev-notifications-mute-frontend` | `chat/static/chat/js/*.js` (new `notifications.js`), new `account/static/account/js/settings-notifications.js` (or wherever settings JS lives), CSS (`chat.css`, settings CSS), `chat/templates/chat/chat.html`, the two templates above after backend's first push |
| docs-writer (sub agent, later) | `dev-notifications-mute-docs` | docs, README, CHANGELOG |

## Schema (database-designer)
- `Membership.muted_at = DateTimeField(null=True, blank=True)` — migration `chat/0008_membership_muted_at` (plain ADD COLUMN, reversible).
- `Preference`: `notify_direct`, `notify_mentions`, `notify_replies`, `notify_reactions`, `notify_show_text` — `BooleanField(default=True)` — migration `account/0003_notification_preferences`. Update the docstring ("appearance and notification settings"). `for_user` defaults cover users with no row.
- **Fix the lost update:** appearance and notification saves must use `save(update_fields=[...])` (first save of a new row: full save / `update_or_create`).

## Server behaviour
- **Room objects** (`_summary_row`, room list, summaries, `room_added`/`room_changed`/summary endpoint): add `"muted": bool` for the viewer. `rooms_for`: annotate from the viewer's membership (no extra query); `room_summaries_for_users`: one `Exists`/annotation. `unread` stays the real count.
- **Mute endpoint:** `POST /chat/rooms/<uuid>/mute/` (name `chat:mute`), form field `muted=1|0`. Member only (404 otherwise). Sets/clears `muted_at` (mute keeps an existing muted_at). JSON (`Accept: application/json`) → `{"ok": true, "muted": bool}`; otherwise redirect to `/chat/?room=<id>` (or a safe `next`). After commit: `room_refresh` to **the actor's own inbox only** (all their tabs refetch the summary). CSRF as usual.
- **Details view fix:** use `room_summary(user, room.id)` instead of building every summary (`chat/views.py:258`). Details context gets `muted`.
- **Settings → Notifications:** `GET/POST /account/settings/notifications/` (name `account:notifications`, section key `notifications`, label "Notifications", added to `SETTINGS_SECTIONS` after Appearance). POST saves the five booleans (unchecked = off); JSON or redirect like `appearance`. Context: `pref`, `muted_rooms` = [{"id", "title", "initials", "is_group", "muted_at"}] newest first.
  `POST /account/settings/notifications/unmute/` (name `account:unmute`), field `rooms` (repeated uuids, max 500): clears only the user's own memberships; others' ids ignored; `room_refresh` to own inbox for each changed room; redirect back (JSON `{"ok": true, "unmuted": [ids]}`).
  After saving events, send `{"type": "inbox.preferences"}`? **Not needed:** the server reads Preference when building notifications.
- **Notify builder** `chat/notifications.py`:
  - `for_new_message(room, message, memberships, mentioned, reply_to_author)` → per-recipient notify payloads. Candidates: direct → the other member; group → mentioned ∪ {reply_to_author}. Skip the author, muted direct chats, muted groups unless the reason is mention/reply (mute still notifies for "@"), and settings off (`notify_direct` / `notify_mentions` / `notify_replies`; a mention wins over reply when both). One Preference query for candidates only (none when no candidates). Membership rows loaded once with `select_related("user")` in `handle_save_message` (replace `room.members.all()`; no extra query).
  - `for_reaction(message, reactor, emoji)` from `set_reaction` after commit, only when a reaction is **added** (`on=True`), reactor ≠ author, author is a current member, in `message.visible_for`, not muted, `notify_reactions` on.
  - Rate limit via shared `core/ratelimit.py` (`hit(key, limit, window) -> bool`; reactions move to it keeping 10 per 5 s; notifications `notify:<user pk>` 10 per 60 s).
  - Send `{"type": "inbox.notify", "data": {...}}` to `inbox_group(user)` after commit; `InboxConsumer.inbox_notify` forwards `data` as the frame.
  - Edits never notify (lock with a test).
- **Frame (inbox socket, server → client):**
```json
{"type": "notify", "kind": "direct|mention|reply|reaction", "room": "<uuid>", "message": <message id int>,
 "tag": "room:<uuid>" | "reaction:<message id>", "title": "Maya Patel" | "Maya Patel in Ops",
 "body": "<excerpt>", "url": "/chat/?room=<uuid>"}
```
  Bodies with text off: direct "Sent a message", mention "Mentioned you", reply "Replied to you", reaction "Reacted 👍 to your message". With text on: message excerpt; reaction "Reacted 👍: <excerpt of your message>". Sender = display name. Excerpt: 100 code points, whitespace collapsed, "…" when cut. Plain text only.

## Front end (frontend-dev)
- **Muted rows:** `data-muted="true"` on the room item, `.room-link--muted` (dimmed, Signal tokens), a bell-off icon `.room-link__muted` (aria-hidden) plus visually hidden "Muted"; unread badge hidden; "@" badge kept; left out of the tab title count (title counts unread from unmuted rooms + "@" from all? → **title = unread of unmuted rooms + mentions of muted rooms**, i.e. the P10c logic with muted rooms contributing only their "@" count). Also in `buildRoomItem`/`upsertRoom`/summaries refetch. Order unchanged.
- **Details:** "Mute notifications" / "Unmute notifications" button in a "This chat" section, `aria-pressed`, `data-mute-form` form posting to `chat:mute` (JSON with JS, plain POST without). The row updates via `room_refresh` (also in other tabs).
- **`notifications.js`** (chat page): `inbox.js` dispatches `document` CustomEvent `relay:notify` (detail = frame) for every `notify` frame. Show only if `"Notification" in window`, `isSecureContext`, `Notification.permission === "granted"`, localStorage `relay.notify.device === "on"` (try/catch), `document.visibilityState === "hidden"`, and no other tab reported visible in the last 2 s (BroadcastChannel `relay-visibility`, posts `{type: "visible", at}` on visible and every second while visible). `new Notification(title, {body, tag, renotify: true})` in try/catch. onclick: `window.focus()`, open the room (same tab; if already open just focus), `close()`. Keep a map tag → notification; on room open / tab visible close that room's; on `message_updated` deleted close its tag if it matches.
- **Settings page JS:** checkboxes save on change (JSON POST, "Saved." live status, revert + error on failure). Device block states: `unsupported` ("Not supported in this browser"), `insecure` ("Needs HTTPS"), `denied` ("Blocked in your browser settings"), `on` (Turn off), `off` (Turn on → `Notification.requestPermission()` only on click, then sets localStorage). `<noscript>`: "Needs JavaScript".
- Hooks in `notifications.html`: `data-notify-form`, `data-notify-status`, `data-notify-device` (container) with `data-device-state`, `data-device-toggle`, `data-unmute-form`.
- Desktop, tablet rail, phone; light/dark; both densities; Signal tokens only; `console.warn` with "%s" args only; textContent only.

## Demo data (backend-dev)
Ops muted for `maya` (keeps its "@", loses its count; her title goes from "(12)" to "(6)" — confirm the real numbers in a test), one direct chat muted for `arjun`, `notify_show_text` off for `lee`. Seeding tests pass.

## Tests (backend-dev)
Migrations; defaults; summaries `muted` (no extra query in `rooms_for`; flat in `room_summaries_for_users`); mute endpoint (member, non-member 404, JSON/redirect, room_refresh only to actor); unmute selected (others' ids ignored, cap); settings form (JSON + no-JS, update_fields, no lost update); notification matrix: direct/group × mention/reply/plain × muted × each setting × own × cleared-history/joined-later/removed (reply author who can't see the original gets nothing); reactions (own, removal, author not member, can't see, muted, off); edit adds no notify; show_text off → no text anywhere in the frame; 100-char cut; rate limit drops the 11th; query budget of `handle_save_message` (no per-recipient query); demo seed.

## Decisions log
## Contract changes
## Finished commits

## Sessions
- backend-dev: session_01UMRWCCURAwVXN9K9rdy6if (dev-notifications-mute-backend)
- frontend-dev: session_01UMRWCAuAPpZ1q6veCW1Zt1 (dev-notifications-mute-frontend)

### frontend round 1 (dev-notifications-mute-frontend)
- e2106e4 muted rows + title (icon partial chat/partials/icon_bell_off.html); e8c5627e notifications.js (+ relay:message-deleted event from chat.js); e3f931b Details mute toggle JS; b246722 settings-notifications.js.
- Contract addition: relay-visibility channel also carries {type:"read", room} so other tabs close that room's notifications. Links always built client-side as /chat/?room=<encoded id>; frame url not trusted.
- Extra template hooks asked of backend: data-device-body, data-muted-room, data-unmute-list, data-unmute-actions, data-unmute-empty, data-unmute-status.

### backend round 1 (dev-notifications-mute-backend)
- 43b7db6 models/migrations/admin; 9daedf5 core/ratelimit.py; 8b05866 muted in room objects (no extra queries), chat:mute, Details room_summary, Settings Notifications + unmute, save_preference update_or_create.
- Template hooks added: data-notify-device-text, data-unmute-empty, data-unmute-list, data-unmute-submit, li[data-room-id].
- Contract change: notify "message" = message UUID string; reaction tag reaction:<uuid>.
- 6703f19 notifications.py + hooks + inbox_notify; tests chat/test_notifications.py, chat/test_mute.py; 469 pass.
- Decision (orchestrator): mention+reply → kind "mention"; if Mentions off but Replies on, notifies as "reply"; none only when both off.
- frontend 7d3c83c: merged backend 8b05866, aligned hooks, styled settings; e2e OK except notify sender (now 6703f19).
- backend DONE: 7e63f60 demo data (maya Ops muted, title 12→6; arjun-lee muted for arjun; lee show_text off). 470 tests. Services in chat/services.py (set_muted, muted_rooms, unmute_rooms, MAX_UNMUTE=500).

## Merge (orchestrator)
- 970af8b merged backend (…2665e15) + frontend (…827812b) into dev-notifications-mute; template conflict → frontend's version (hooks data-notify-device-text, li[data-room-id], data-unmute-list/submit/empty/status). cec5a94 test updated to those hooks. 470 pass, fmt/migrations clean, no co-author lines. Pushed.

## Round 1 fixes sent
- backend: CR1/SN1 per-sender cap 3/60 + reaction dedupe 1/300; CR2 `field`; UX7 titles; SN3 wording; SN4; UT2 title (7) is correct; UT6; nits.
- frontend: UT1 Android unsupported; CR3 one tab alerts (Web Locks); CR4 heartbeat on all pages; CR2/CR5; UX1 drop aria-pressed; UX3 hint; UX2/UT5 focus; UX4; UX5; UX6; UX8; SN2.
- Deferred: UT4 mute without JS (Details opener is JS-only) → document; Paper light plain preview 4.15:1 (pre-existing).
- backend round 1 fixes b26214f (items 1-8), 478 pass. Waiting on items 9 (rooms_muted) and 10 (for_reaction audience).
- backend 1f584bf items 9-10: rooms_muted frame (actor only, no room_refresh), for_reaction uses audience. 482 pass. Backend round 1 DONE.
- frontend round 1 fixes 85815c0 (24c24a4, 072ef77): items 1-10 done; core/js/tabs.js on base.html; mute hint groups only; edited chat/test_mute.py (no aria-pressed). Room-refresh deletes in other rooms not handled (no message id). Waiting on items 11-13.
- Round 1 merged into phase branch 64a0f57; 482 pass; checks clean.
- 11:54–15:50 UTC: all agents and builder sessions stopped on the 5-hour usage limit. 15:58: resumed backend, frontend (round 2) and docs-writer. user-tester re-test to resume after round 2.
- backend round 2 ce01513: nid + silent; 485 pass.
- docs 28051ca on dev-notifications-mute-docs (documents nid/silent ahead of code). TODO: retake docs/images/settings.png after merge.
- frontend round 2 1ee7e1b; merged backend ce01513 + frontend + docs 28051ca into phase branch; a44b443 comment fix. 485 pass, checks clean. Final user-tester re-test running.

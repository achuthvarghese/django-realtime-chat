# C4 Privacy: contract

Phase branch `dev-privacy-settings` (off dev after #46). Role branches `dev-privacy-settings-backend`,
`dev-privacy-settings-frontend`. Decided by Avk (3 Dec): all recommended.

## Behaviour
- Settings → Privacy (new section after Notifications): two switches, both ON by default
  (missing Preference row = defaults):
  - "Share read receipts" (`read_receipts`). Help text: "When off, people won't see when you've
    read their messages, and you won't see when they've read yours."
  - "Show when I'm online" (`show_online`). Help text: "When off, you appear offline to everyone,
    and you won't see who else is online."
- Read receipts appear ONLY under the viewer's own newest non-deleted conversation message
  (kinds Message.CONVERSATION_KINDS) in the open room, only if the viewer shares receipts.
  - Direct chat: "Seen" (time in `title`, ISO in `datetime` of a <time>) once the other person's
    ReadState.last_read_at >= that message's created_at.
  - Group: "Seen by N"; a button opening a popover listing display names. "Seen by everyone" when
    every current member (except author) who can see the message (visible_for) and shares receipts
    has read it AND none of the current members hides receipts — never show "N of M".
  - Readers counted: current members, in message.visible_for, reader shares receipts, last_read_at
    >= created_at, not the author.
  - A new own message resets the receipt (moves under the new message, empty until seen).
- Reciprocal: if the viewer hides receipts, server sends no initial receipts and no `seen` frames
  to them; if a reader hides receipts, they're never counted and never trigger `seen`.
- No live retraction when someone turns receipts off (gone on next load).
- Muted chats: unchanged.
- Hide online (reciprocal): user with show_online False is excluded from everyone's presence
  snapshot / online lists / "· N online" counts / presence broadcasts; their own snapshot is empty
  (they see nobody online). Saving the setting: if turned off → send presence offline to contacts
  (if they were online); if turned on → presence online to contacts (if connected). Also their
  own inbox sockets get a fresh presence_snapshot (empty if hidden). Typing indicators unchanged.

## Backend (backend-dev owns)
- `Preference.read_receipts`, `Preference.show_online` BooleanField(default=True) +
  `PRIVACY_FIELDS = ("read_receipts", "show_online")`; migration account/00xx (schema only).
- Helper predicate for "shares receipts"/"shows online" treating a missing row as True:
  `Q(preference__isnull=True) | Q(preference__read_receipts=True)` (from User), add tests.
- View `account:settings_privacy` at `/account/settings/privacy/`, GET renders section "privacy"
  (template `account/settings/privacy.html`, context `pref`), POST like Notifications: form field
  `field` (one of PRIVACY_FIELDS) + checkbox value; JSON response `{"ok": true, "read_receipts": bool,
  "show_online": bool}` when Accept: application/json (`_wants_json`); no-JS form saves both; error
  `{"ok": false, "error": "Unknown setting"}` 400. Add to SETTINGS_SECTIONS after notifications:
  ("privacy", "Privacy", "account:settings_privacy").
- `chat/receipts.py`: `receipt_for(viewer, room)` → None or
  `{"message": "<uuid>", "seen_by": [{"username","name","read_at"}...], "everyone": bool}`
  (direct chat: seen_by has 0 or 1 entry). One or two queries; at most 49 rows.
- Chat page (`chat/views.py` chat view): add `receipt` to context for the open room, rendered by
  frontend via `{{ receipt|json_script:"receipt-data" }}` (null when none / viewer hides receipts).
- New room frame (to authors only, via broadcast_frame_after_commit visible_to=[author pks],
  filtered, never if reader hides receipts; author hiding receipts gets none either):
  `{"type": "seen", "user": "<username>", "name": "<display name>", "read_at": "<iso>",
    "everyone": <bool or omit>}` — emitted from presence.mark_read when messages from others
  were newly read (all call sites: page view, `read` frame, the save follow-up). `everyone`
  computed for the author's newest message if cheap; otherwise frontend recomputes from members
  count → prefer server: include `"message": "<uuid of the author's newest message>"` and
  `"everyone": bool` per author. Keep query count bounded (test).
- Presence: `online_usernames`, InboxConsumer broadcast/snapshot, room "· N online" all exclude
  show_online=False users; hidden viewer's snapshot is empty. Saving show_online sends presence to
  contacts + snapshot to own inboxes (after commit).
- Demo data: seed ReadState rows so receipts show; make one demo user (e.g. `omar`) hide receipts
  and one (e.g. `priya`) hide online status. Update docs/demo-data.md.
- Tests: new `chat/test_receipts.py` (visible_for / late joiner, cleared history, reciprocity,
  missing Preference row, authors-only recipients, after-commit, query count, everyone rule) and
  account tests for the Privacy view; presence hide tests.
- Docs: docs/data-model.md, docs/websocket-protocol.md (`seen` frame; fix intro line that claims
  read receipts already exist; presence rules), docs/architecture.md, docs/testing.md, CHANGELOG
  (add under `## Unreleased` a section `## Phase C4: privacy`, ABOVE the sign-out and Phase 13
  sections).

## Frontend (frontend-dev owns)
- `account/templates/account/settings/privacy.html` + `account/static/account/js/settings-privacy.js`:
  copy the Notifications section's structure, switches, no-JS form and one-field-at-a-time JSON save.
  Form action `{% url 'account:settings_privacy' %}`, inputs `name="read_receipts"`,
  `name="show_online"`.
- Chat page: receipt element `<p class="receipt" data-receipt-for="<message uuid>">` placed right
  after the viewer's newest own message row; DM text "Seen" with `<time datetime title>`; group:
  `<button class="receipt__more" aria-expanded aria-controls>` "Seen by N" / "Seen by everyone"
  opening `<div class="receipt__popover" role="dialog">` listing names; Escape/outside click closes;
  keyboard accessible; muted text style on Signal tokens, works in all palettes, light/dark, phone.
- Initial state from `#receipt-data` json_script; live: handle room frame `seen` (update list,
  dedupe by user, "everyone" from frame), reset on own new `save_message`, debounce re-render
  ~250 ms; history loads don't break placement; clear history removes it.
- Docs: docs/screens.md (Settings → Privacy, receipts). Verify in a real browser (Playwright)
  desktop/tablet/phone, light/dark, screenshots.

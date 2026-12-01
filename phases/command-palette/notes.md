# P10e command palette and slash commands: contract v1

Phase branch `dev-command-palette` (off dev 555eaae). Role branches
`dev-command-palette-backend`, `dev-command-palette-frontend`. One PR into `dev`.
Confirmed (Avk, 1 Dec): all recommended answers. Plan: plans/p10e-command-palette.md.
Decisions: Q1 ⌘K on the chat page only (palette.js separate); Q2 "delete for
everyone" covers ALL my non-deleted text/action messages in the room, incl. ones
I already cleared from my view; Q3 unknown `/word` is sent as plain text; Q4
picking a person with no DM creates it and opens it (existing start_direct);
Q5 `/me` can't be sent as a reply (client drops reply bar + hint; server 400).

## Backend (backend-dev owns chat/models.py, migrations, chat/services*, views,
urls, channels/consumers.py, presenters, presence, reactions, notifications,
live_rooms, core/demo_data + seed_demo, chat tests)
1. `Message.Kinds.ACTION = "action"`; `Message.CONVERSATION_KINDS = (TEXT, ACTION)`;
   `Message.is_action`. Migration `chat/0009_message_action_kind` (AlterField choices).
   Every `kind=TEXT` filter for unread, previews, presence, reactions, reply TARGETS
   → `kind__in=CONVERSATION_KINDS`. CheckConstraint stays: a reply must be text.
   Actions: mentions, reactions, edit, delete, unread, notifications all work.
   Notification body for action: "* {display name} {text}".
2. Socket `save_message` accepts optional `"kind": "action"` (only "text"/"action";
   else error code invalid kind, 400-style error frame). action + reply_to → error.
   Message objects in frames/history/summaries carry `"kind": "action"`.
   Text stored WITHOUT "/me " (client strips it).
3. `GET /chat/search/?q=` (`chat:search`, login required, JSON).
   Filter: room in viewer's current memberships, `visible_for=viewer`,
   `deleted_at__isnull=True`, kind in CONVERSATION_KINDS, `content__icontains=q`;
   order `-created_at,-id`; limit 20. q stripped; <2 chars → `{"results": []}`;
   >100 chars → truncated to 100. Rate limit `search:<user pk>` 20 per 10 s →
   429 `{"error": "Slow down"}`. Response:
   {"results":[{"id":"<msg uuid>","room":{"id","title","initials","is_group"},
     "user":"omar","name":"Omar Haddad","initials":"OH","kind":"text",
     "excerpt":"…around the first match, ≤120 chars…","created_at":"ISO",
     "url":"/chat/?room=<rid>&message=<mid>"}]}
   Plain text only (client escapes / uses textContent).
4. `/chat/?room=<rid>&message=<mid>`: the chat view passes the message id through
   to the page (data attribute `data-jump-message` on the chat root) only when it
   is a valid UUID; existing ?room= redirect/notice behaviour unchanged.
5. Clear: client frame `{"type":"clear_room","delete_mine":true|false}`.
   delete_mine true, one transaction: ids = my messages in room, not deleted,
   kind in CONVERSATION_KINDS (incl. ones I cleared); per id record current
   members who can see it; `update(deleted_at=now, content="")`; delete their
   Reaction and Mention rows; then the normal clear (my visibility rows for the
   room, removed with ONE query on the through table, not loading messages).
   After commit: group event so each socket of a viewer gets
   `{"type":"messages_deleted","ids":[...]}` with only ids it could see
   (chunks of 500), and `room_refresh` for previews/@ counts.
   Fix B1: the `clear_room` response frame goes to ALL of the clearer's sockets
   on that room (visible_to=[user]), not just the asking socket.
6. Demo data: one `/me` action in Ops, and an older "deploy" message more than
   50 messages back in some room.
7. Tests: search privacy (left rooms, cleared, deleted, system, others' rooms,
   joined-later), min length, % and _ literal, limit/order, rate limit; action
   kind save/edit/react/reply-to/mention/unread/notification; action+reply_to
   refused; invalid kind refused; delete_mine (only mine, reactions+mentions gone,
   per-viewer ids, quotes unavailable, other tabs get clear_room, constant query
   count); jump param validation. Migrations check.

## Frontend (frontend-dev owns templates/chat/*, static/js/*, static/css/*,
new static/js/palette.js, e2e/Playwright checks)
8. Refactor the @ popover listbox (render, move, pick, aria-activedescendant,
   Escape priority) into one helper used by @ and /. @ behaviour unchanged.
9. Slash popover when "/" is the first character of the composer: `/clear`
   (opens the clear dialog), `/invite @name` (groups only; @ list from
   `/chat/people/?q=` minus members; POST existing group add endpoint with
   Accept: application/json), `/leave` (groups only; same confirm as Details),
   `/me text` (sends kind "action", text without "/me "). Group-only commands
   hidden in direct chats. Unknown `/word` → sent as plain text. `/me` while a
   reply is pending: drop the reply bar and show a hint "/me can't be a reply".
10. Action row rendering: italic "* Name text", mentions highlighted, reactions/
    edit/delete work, can be replied to. Inbox preview "* Name text".
11. Clear dialog copy: "Messages will be hidden for you. Other members keep
    theirs, including your messages." + checkbox `#clear-delete-mine`
    "Also delete my messages for everyone" → sends delete_mine. Handle
    `messages_deleted` (mark each id deleted, update quotes of it).
12. `palette.js`: `<dialog class="palette">`, combobox + listbox, opener hook
    `data-palette-open`. ⌘K/Ctrl+K on the chat page. Sections Chats (client
    filter of sidebar rows), People (`/chat/people/?q=`; no DM → start_direct,
    then open), Messages (`/chat/search/?q=`, debounce 250 ms, drop stale,
    `<mark>` via text-node splitting, never innerHTML). ↑↓ Enter Esc, footer
    hints as mockup #13 (plans/p9-p11-ui.html). "Find a chat" shows ⌘K/Ctrl K
    hint; phone: search icon in the list header. Same room → jumpTo(id);
    otherwise navigate to result url; on load read `data-jump-message`, jumpTo,
    then history.replaceState to drop `message`.
13. Signal tokens only; all six palettes light/dark; 44 px touch targets; a11y.

## Log
- backend 16a5088 9774b2b 9ebe1eb 34cb58a pushed (750 pass). Additions: summaries rows last_kind/last_name; /me demo author maya (keeps unread numbers); search limit counts all requests; excerpt ≤120 incl …. Sent to frontend.
- frontend c2e13e8 pushed. Merged both → 9a2ab4a: fmt ok, migrations ok, 750 pass. Reviews started.
- round 1: backend 71132ed, frontend f82abf7 merged → a5ec630, 752 pass. UX9 member count skipped (needs data-member-count; deferred). Re-check + docs-writer started.
- PR #35 into dev opened.

# P10e: command palette and slash commands — phase plan (draft for Avk)

Branch `dev-command-palette` off `dev` (= master 555eaae). One PR into `dev` (new flow: dev → master by release PR + tag).
Approved earlier: D5 (clear dialog + "Also delete my messages for everyone"),
D6 (search all current rooms, visible only), D7 (`/me` = new "action" kind).

## What users get
- **⌘K / Ctrl+K palette**: Chats, People, Messages; ↑↓ Enter Esc; phone opens
  it from a search icon in the list header. Opening a message jumps to it.
- **Slash commands** in the composer (same popover as @): `/clear`,
  `/invite @name` (groups), `/leave` (groups), `/me text`.
- **Clear history** dialog: "Messages will be hidden for you. Other members
  keep theirs, including your messages." + checkbox "Also delete my messages
  for everyone".
- `/me` shows as an italic action row: "* maya waves"; previews, unread,
  mentions, reactions work as for text.

## Backend (backend-dev)
1. `Message.Kinds.ACTION` + migration `0009_message_action_kind` (choices only);
   `CONVERSATION_KINDS = (TEXT, ACTION)` replaces `kind=TEXT` filters in
   unread, previews, reactions, reply targets. An action can't be a reply.
2. Socket `save_message` takes `"kind": "action"`.
3. `GET /chat/search/?q=` → 20 newest visible matches (`visible_for`,
   current rooms, not deleted), ≥2 and ≤100 chars, rate limit 20 per 10 s,
   excerpt ~120 chars, `url` = `/chat/?room=<id>&message=<id>`.
4. Clear with `delete_mine`: one transaction, soft-delete own messages,
   drop their reactions and mentions; each viewer gets a
   `messages_deleted` frame with only ids they could see; room refresh.
5. Fixes found: clear_room only reached the tab that asked (other tabs kept
   history); clear loaded every message into Python; docs wrongly said
   mentions are removed on clear.
6. Demo data: a `/me` line and an old "deploy" message to test the jump.

## Frontend (frontend-dev)
7. Shared listbox helper for the @ and / popovers (refactor first, @ tests green).
8. Slash popover; `/me` rendering; clear dialog checkbox; `messages_deleted`.
9. `palette.js` (`<dialog>`, combobox/listbox), search debounced 250 ms,
   jump via `?room=&message=` then `replaceState`.

## Reviews
code-reviewer, user-tester, ui-ux-designer, security-auditor (search must not
leak), performance-profiler (search with demo data ×50).

## Known limits
SQLite LIKE folds case for ASCII only; trigram/FTS later if slow. Messages
deeper than 10×100 show "That message is too far back."

## Open questions (recommended first)
| # | Question | Options |
|---|---|---|
| Q1 | Where ⌘K works | **Chat page only (palette.js kept separate to move later)** / every signed-in page |
| Q2 | "Delete for everyone" covers | **All my messages in the room, incl. ones I'd already cleared** / only those I can still see |
| Q3 | Text starting with `/` that isn't a command | **Send as plain text** / block with "Unknown command" (`//` escapes) |
| Q4 | Picking a person with no DM yet | **Create the DM and open it** / open New chat prefilled |
| Q5 | `/me` while replying | **Not allowed: reply bar dropped with a hint** / allowed |

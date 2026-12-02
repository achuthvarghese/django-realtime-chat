# P11b shortcuts sheet and group colours: contract and notes

Phase branch `dev-shortcuts-colours` (off dev e920cfb), one PR into `dev`.
Plan: `plans/p11b-shortcuts-colours.md`. Confirmed by Avk (1 Dec): all
recommended answers Q1–Q5. Built directly by the orchestrator (S–M phase,
no builder sessions); reviewers: code-reviewer, user-tester, ui-ux-designer.

## Decisions
- Q1 groups with no colour keep the palette accent (sidebar rows keep the
  grey chrome avatar, accent when current, as before).
- Q2 no system message on a colour change; live only.
- Q3 "?" on the chat page only; account menu item "Keyboard shortcuts ?".
- Q4 the sheet lists only shortcuts that exist.
- Q5 two tone sets for all palettes: deep (white initials, 4.9–6.3:1) on
  light surfaces, soft (dark initials, 7.1–10.4:1) on dark surfaces and on
  the sidebar chrome (except light Paper, which takes the deep set).

## Backend
- `Room.Colors` coral amber lime teal sky indigo violet rose; `Room.color`
  CharField(10, blank) + `chat/0010_room_color`.
- `groups.set_color(room, actor, color)`: group + admin only, unknown key →
  GroupError `bad_color` ("Pick one of the colours shown."), no-op sends
  nothing. POST `/chat/rooms/<id>/group/color/` `color=<key|"">`.
- `room_updated` frame + `"color"`; `room_changed` room object + `"color"`;
  summaries `"color"` ("" for direct chats); search result `room.color`;
  `muted_rooms` rows `color`.
- Demo: Design team violet, Ops teal.

## Frontend
- `data-color="<key>"` on group avatars: sidebar, chat header, Details,
  palette Chats rows, Settings → Notifications muted list.
- CSS tokens `--gc-<key>`, `--on-gc` in tokens.css; `[data-color]` →
  `--gc`; `.avatar[data-color]` in relay.css; sidebar override in chat.css.
- Details (admins): `form.details__colors[data-color-form]` with
  `fieldset.color-pick`, radios `.color-pick__input`, previews of the group
  avatar; saves on change after 350 ms (arrow keys), focus kept across the
  panel reload; `<noscript>` Save button. 44 px options on coarse pointers.
- `<dialog class="shortcuts" id="shortcuts">` + `shortcuts.js`: "?" outside
  text fields (no modifiers), `[data-shortcuts-open]` in the account menu;
  `kbd[data-mod]` shows ⌘ or Ctrl; palette footer hint "? shortcuts".

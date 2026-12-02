# P11b shortcuts sheet and group colours: plan

Branch `dev-shortcuts-colours` off `dev` (e920cfb), one PR into `dev`.
From `plans/next-phases-plan-v1.1.md` phase 3 (D8: admins pick from 8 presets).

## What exists today

- Shortcuts: ⌘K/Ctrl+K palette, Enter / Shift+Enter, ↑ in an empty composer
  edits your last message, @ and / popovers, ↑ ↓ Home End between messages,
  ← → in the reaction picker, Esc closes (reply, edit, panel, dialogs).
  Nothing lists them.
- Avatars: every group avatar uses the palette accent (`--accent`). There is
  no generated per-group colour, so "default stays the generated colour" in
  v1.1 means "default stays the accent".

## Scope

1. **Shortcuts sheet.** `?` (outside text fields, no modifiers) on the chat
   page opens a `<dialog class="shortcuts">` listing every shortcut in groups
   (General, Composer, Messages). ⌘ on Mac, Ctrl elsewhere. Also an account
   menu item "Keyboard shortcuts ?" in the sidebar footer, and a "Shortcuts"
   row in the ⌘K palette footer hint. Esc or the close button closes; focus
   returns to the opener.
2. **Group colours.** `Room.color` (blank or one of 8 keys: coral, amber,
   lime, teal, sky, indigo, violet, rose), migration `chat/0010`. Details
   panel shows a "Colour" row of 9 swatches (Default + 8) as a radio group,
   admins only (hidden for members). POST
   `/chat/rooms/<id>/group/color/` with `color=<key|"">` through the existing
   `group_action` (admin check, fixed error codes). Live update to every
   member over `room_changed` / `room_updated` (summaries carry `"color"`).
   CSS: `.avatar[data-color="teal"]` etc. with a bg/text pair per mode, text
   ≥ 4.5:1 checked in all 6 palettes × light/dark; Default keeps the accent.
   Applies wherever the group avatar shows: sidebar, chat header, details,
   palette, Settings muted list.
3. Demo data: two demo groups get colours. Tests: admin only, invalid key,
   live frame, summary field, migration check.
4. Docs + CHANGELOG (Unreleased).

Team: backend-dev (model, action, presenters, tests), frontend-dev (sheet,
swatches, CSS); reviews code-reviewer, user-tester, ui-ux-designer.

## Open decisions (recommended first)

| # | Question | Options |
|---|---|---|
| Q1 | Default colour for groups with none set | **Today's accent (no change for existing groups)** / a colour generated from the group name |
| Q2 | System message on a colour change | **None, it's cosmetic (live update only)** / "Maya changed the group colour" like rename |
| Q3 | Where "?" works | **Chat page only, like ⌘K (Settings gets the list via the account menu link to chat)** / every signed-in page |
| Q4 | Shortcuts listed | **Only what exists today** / also add new ones (End = jump to latest, Alt+↑↓ = previous/next chat) |
| Q5 | Colour per palette | **Same 8 hues everywhere, tuned once for light and once for dark** / re-tuned per palette (12 sets) |

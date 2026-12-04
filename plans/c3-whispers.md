# C3 Whispers: plan (draft, 4 Dec 2026)

Branch `dev-whispers` (off dev after C4). Size M. Builders: backend-dev, frontend-dev, docs-writer.
Reviewers: code-reviewer, user-tester, security-auditor (must), ui-ux-designer.

## Scope (recommended)
- A whisper is a message in a **group** that only the sender and chosen current members see.
  Not in direct chats (server refuses).
- Compose: `/whisper @a @b text` (slash command + @ autocomplete limited to members), then a
  dismissible chip "Whispering to A, B ×" above the composer until you close it.
- Look: label "Whisper to A, B" / "Whisper to you, B" and a distinct style (dashed border or tint).
- Replies to a whisper are whispers to the same people. Reactions, edit, delete work as now.
- Mentions inside a whisper: recipients only. Notifications, badges, search, receipts, room-list
  previews: recipients only (others see their previous visible message).
- Late joiners never see it; removed recipients lose access; the label keeps the original names.

## Data and frames
- `Message.whisper` (bool) + `Message.whisper_to` (M2M snapshot for the label; never derived from
  visible_for, so clearing history can't reveal who cleared). One migration.
- `save_message` gets `"whisper_to": ["username", ...]`; message JSON gets
  `"whisper_to": [{username, name}] | null`. Errors: whispers are for groups; bad recipients;
  reply recipients mismatch.

## Leaks to close (found in planning)
Inbox `room_activity` and notifications currently fan out to all members; mention candidates on
save and edit use all members; typing goes to the whole room (client stops sending typing while
whispering). Each gets a test that no frame/event reaches a non-recipient. Admins get no access.
Django /admin still shows all content (documented).

## Questions (recommended first)
1. Compose: `/whisper` + chip / composer button with member picker / slash command only.
2. Replies to a whisper: forced whisper to the same people / replier chooses / no replies.
3. Non-recipients: see nothing / see a placeholder "Maya whispered to Lee".
4. Add recipients later: no, fixed at send / sender can add people.
5. Recipient limit: any number but not the whole group / at most 5.
6. `/me` whispers: allowed / text only.

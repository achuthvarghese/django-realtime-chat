# Phase 11e: badges after clearing a chat

PR #43 (merged 3 Dec 2026), branch `dev-tab-sync-fixes`. Plan: `plans/next-phases-plan-v1.2.md`
(Avk 3 Dec: "Tab-sync fix, then v1.3.0"; plan confirmed "Go with this plan").
Built directly by the orchestrator (small fix).

## Bug
Clearing a chat's history without "Also delete my messages for everyone" sent
no inbox frame, so the clearer's other tabs (not showing that chat) kept the
old unread and "@" badges. Found by user-tester in P11d.

## Fix
`ChatConsumer.handle_clear_room`: when `seen` is empty (plain clear, or nothing
of mine to delete), `live_rooms.room_refresh(room, {clearer})` after commit; the
inbox refetches `/chat/rooms/<id>/summary/` (zero counts, new preview). With
deletions, `announce_deleted` already includes the clearer. Nobody else is
told; frame shapes unchanged.

## Tests
`chat/test_palette.py::TestClearAndDeleteMine`: clearer's inbox gets exactly one
`room_refresh`, the other member none (fails without the fix); summary after a
clear has no unread. Full suite 802 passed.

## Deferred
A late `room_activity` for a message sent just before the clear can re-add a
count (a clear doesn't move inbox.js `readUpTo`); narrow, pre-existing. Daphne
"send on a closed protocol" log noise (pre-existing).

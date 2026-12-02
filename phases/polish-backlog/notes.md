# P11c polish backlog: notes

Branch `dev-polish-backlog` off `dev` (4ede35b); PR into `dev`, then a sync PR
`dev` → `master` (no tag) per Avk's 2 Dec rule. Plan: `plans/p11c-polish-backlog.md`
(Avk 2 Dec: all recommended Q1–Q5). Built directly by the orchestrator.

## Decided behaviour
- `room_read` inbox frame `{type, room}`: on `mark_read(notify=True)` (page load
  with ?room=, room socket `read`) when messages from others fell in the newly
  read range. Cost: old read time, one write, one EXISTS (≤3 queries, tested).
  Client clears unread + @ for that row (not the open room), dispatches
  `relay:room-read`; notifications.js closes that room's notifications.
- `room_added` gains `added_by` (display name; null for the actor). `#rooms-status`
  live region: "X added you to G" / "X started a chat with you".
- `room_refresh` gains `deleted` (id) on single deletes → `relay:message-deleted`.
  Bulk "delete my messages" doesn't carry ids.
- `throttle.clear_account(username, scope)` after a correct 2FA code (verify,
  confirm, disable); per-IP key untouched.
- Contrast: Slate `--on-accent #0b1424` (4.8:1); Paper accent `#cf2e33`
  (5.13:1); Paper `--preview-opacity`/`--time-opacity` 0.9.
- Phone back button 44×44; day dividers carry `data-date` and relabel after
  midnight (minute timer + visibilitychange + before each row); reaction redraw
  snaps to end only when within 4 px of the bottom.
- README screenshots refreshed (Pillow 256-colour quantize, ~5× smaller).

Dropped: 4001 extra reconnect (fixed in v1.2.0), second-2FA-tab page (exists),
mute without JS (Q3), palette hit colour (Q4).
Deferred to P11d (`dev-perf-fanout`): room_summaries_for_users, notify_inboxes
gather, ratelimit hit_many, per-socket room_counts.

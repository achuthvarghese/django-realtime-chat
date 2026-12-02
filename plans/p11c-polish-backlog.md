# P11c polish backlog (and P11d faster fan-out): plan

Draft, 2 Dec 2026. From `plans/next-phases-plan-v1.1.md` phase 4, checked
against `dev` at d4cdb6b by idea-planner. Confirmed by Avk on 2 Dec 2026: all recommended (Q1–Q5).

## P11c polish backlog: branch `dev-polish-backlog`, one PR into `dev`

| # | Item | Today | Fix | Owner |
|---|---|---|---|---|
| 1 | Badge contrast in Slate and Paper | 3.84:1 and 3.91:1 (need 4.5:1) | Q2 | frontend |
| 2 | Preview contrast in Paper light | preview 4.13:1, open row 3.82:1, time 3.68:1 | opacity 0.9 (≥ 5.39:1) | frontend |
| 3 | Unread counts across tabs | reading in one tab leaves the badge in others | Q1 | backend + frontend |
| 4 | Phone back button | 36 px | 44 px | frontend |
| 5 | Day dividers at midnight | old "Today" never becomes "Yesterday" (two "Today" labels) | relabel dividers when the date changes | frontend |
| 6 | "Added to X" | not announced to screen readers | live region; frame gets `added_by` so the creator isn't told | backend + frontend |
| 7 | Reaction near-bottom snap | a reaction change jumps to the end within 120 px | keep the scroll position | frontend |
| 8 | 2FA counters | wrong-code count stays 15 min after a correct code | clear the per-account key on success (never the per-IP key) | backend |
| 9 | Notifications for deleted messages in other rooms | stay open | close them (message id in the refresh frame) | backend + frontend |
| 10 | README and docs/images screenshots | pre-2FA, pre-colour | fresh Playwright shots | devops / docs |

Dropped: extra inbox reconnect after 4001 (already fixed in v1.2.0); friendly
page for a second 2FA tab (the "Form expired" page already exists).
Deferred: edit-box autocomplete, reaction delta frames (protocol changes).

Reviews: code-reviewer, user-tester, ui-ux-designer; light security check on
the new frame and the 2FA counter reset.

## P11d faster fan-out: branch `dev-perf-fanout`, separate PR (Q5)

Measure first (50-member group, 5k messages, real Redis), then fix:
- `room_summaries_for_users` (~670 ms): subquery for read state, IN instead
  of correlated EXISTS; target < 100 ms, locked by a query-count test.
- `notify_inboxes`: one `async_to_sync` + `asyncio.gather` instead of one per member.
- Rate limits: `hit_many` with `get_many`/`set_many` (≈200 cache calls → 2 in the 49-mention case).
- New finding: every inbox socket recounts unread (`room_counts`) per message,
  ~300 queries per message in a 50-member group with 2 tabs each; count once
  and send `unread` in the event.

Reviews: performance-profiler (before/after), code-reviewer, user-tester,
database-designer if an index is needed.

## Sync rule

Avk, 2 Dec: keep `dev` and `master` in sync until the current phases are done.
After each phase PR merges into `dev`, open a sync PR from `dev` into `master` (no tag).

## Questions (recommended first)

| # | Question | Options |
|---|---|---|
| Q1 | Clearing unread counts | **Server `room_read` frame to all your tabs and devices** / BroadcastChannel (same browser only) |
| Q2 | Contrast fix | **Slate badge: dark text on the blue accent (~4.9:1); Paper accent `#cf2e33` (5.13:1)** / a badge-only colour token |
| Q3 | Mute without JavaScript | **Drop it (chat needs JavaScript anyway)** / `<noscript>` Mute form in the header |
| Q4 | Group colour on palette message hits | **Keep the author avatar** / small room-colour dot by the room title |
| Q5 | Split | **Two PRs: P11c polish, then P11d performance** / one phase |

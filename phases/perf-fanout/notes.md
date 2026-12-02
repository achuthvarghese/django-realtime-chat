# P11d faster fan-out: notes

Built directly by the orchestrator (no builder sessions). PR #40 into dev (merged 2 Dec 2026); sync #41.
Avk (2 Dec): all recommended. Q1, the browser skips stale counts. Q2, the async consumer rewrite is deferred.

## Decisions
- `presence.room_counts_for_users(room_id, pks, group)` gets every member's (unread, mentions) in **one query**. It uses correlated capped-count subqueries (`_CappedCount`: `SELECT COUNT(*) FROM (... LIMIT COUNT_CAP)`). Mentions and replies are checked with per-row EXISTS: the (message, user) unique index and the original's pk.
  - The first version used a correlated IN. That re-ran per row and cost about 1 s per never-read member.
  - The query is valid on Postgres too (CI test_postgres passed).
- `ChatConsumer.notify_inboxes` counts once and puts each member's counts in `inbox.message`'s `counts` (an [unread, mentions] list). `InboxConsumer.inbox_message` uses it, and calls `room_counts` only when an event has no `counts`.
- `realtime.send_to_inboxes(events, layer=None)` makes one async_to_sync hop and runs the sends with asyncio.gather (return_exceptions); failures are logged. Pass at most one event per user when order matters.
- `ratelimit.hit_many([(key, limit, window)])` makes one get_many and one set_many per timeout. `notifications._modes` checks in two rounds, by index.
- `room_summaries_for_users` takes each person's last message from the newest COUNT_CAP visible messages. People with none there get a fallback: one Subquery for their last id, then one query for the fields. Counts come from `room_counts_for_users`. That is at most 7 queries.
- `room_read` carries `read_at`. In inbox.js, `staleCounts()` skips counts from a message created at or before the last read_at, or older than the newest message whose counts were already applied. The row still moves and the preview still updates.

## Results (bench: 50 members, 5k msgs, 2 tabs each, Redis)
- Queries per message: 305 → 8.
- Last frame: 460 → 230 ms (plain) and 724 → 264 ms (@all).
- room_summaries_for_users: 860 → 67 ms.
- First room frame: 71 → 131 ms. The sender's handler counts before the shared sync thread delivers.

## Follow-ups
- Async room/inbox delivery: one shared sync thread serialises every handler.
- Clearing a chat doesn't clear the badge in other tabs (pre-existing).
- Daphne "send on a closed protocol" log noise when tabs close (pre-existing).
- The bench script lives in the session scratchpad only; it is not kept.

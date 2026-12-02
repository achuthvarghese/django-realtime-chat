# P11d faster fan-out: plan (draft, 2 Dec 2026)

Branch `dev-perf-fanout` off `dev`, one PR into `dev`. Built directly by the orchestrator (backend only, no UI change except one client guard).

## Baseline (50-member group, 5k messages, 100 inbox sockets, real Redis)

| metric | plain message | @all 49 |
|---|---|---|
| DB queries per message | 305 | 307 |
| of which per-socket `room_counts` | 298 | 298 |
| send to last frame | 460 ms | 724 ms |
| first frame to other members | 71 ms | 197 ms |
| rate-limit cache calls | 2 | 198 |
| `room_summaries_for_users` (adding 50 people) | 860 ms | |

## Steps
1. **Count once (biggest win).** The sender's socket counts unread and mentions for all members in one set-based query and puts each member's `unread`/`mentions` into that member's `inbox.message` event. The inbox socket no longer queries. Target: ~12 queries per message.
2. **`notify_inboxes`:** one `async_to_sync` + `asyncio.gather` for all members (errors logged, not raised).
3. **`ratelimit.hit_many`:** `get_many`/`set_many`, same rules (refused hits not counted, sender cap before overall cap). 198 cache calls to 4.
4. **`room_summaries_for_users`:** bound to the recent tail plus a read-state subquery, keeping per-user mention pairing; target < 100 ms, locked by a query-count test.
5. Tests: query-count tests for the send path and summaries; equality with today's per-user results. Re-run the benchmark (after numbers).
6. Reviews: performance-profiler (after), code-reviewer, user-tester. Docs + CHANGELOG.

## Questions
- Q1 room_read race: counts made at send time can arrive after another tab read the room. **Recommended:** the client ignores a `room_activity` count older than its last `room_read` for that room. Alternative: accept the brief stale badge.
- Q2 one shared sync thread: all sockets share one worker thread, so heavy handlers delay everyone. **Recommended:** after step 1 the inbox socket does no DB work per message; leave the async rewrite for a later phase. Alternative: convert the inbox consumer to async in this PR.

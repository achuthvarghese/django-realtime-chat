# Phase 13: async delivery

PR #46 (merged 4 Dec 2026), branch `dev-async-delivery` (role branches
`dev-async-delivery-backend`, `dev-async-delivery-fixes`). Plan `plans/p13-async-delivery.md`;
Avk 3 Dec: order async → C4 → C3 → C2; Q1–Q4 all recommended. Builder: backend-dev as a sub
agent in a worktree (no create_session available).

## Decisions
- ChatConsumer/InboxConsumer → AsyncWebsocketConsumer; old bodies are a sync core in one
  `database_sync_to_async` call per frame (thread_sensitive=True) returning an outbox flushed in
  order. `PureDispatchMixin` skips Channels' per-dispatch `aclose_old_connections` (it ran on the
  shared thread).
- Save: call A (atomic save, room frames) then a per-socket chained background follow-up
  (guarded mark_read, re-filtered current members, counts, notifications, inbox sends).
  Disconnect waits ≤10 s (FOLLOWUP_GRACE) with asyncio.wait (cancel-safe); done-callbacks log.
- Typing skips the DB thread: in-memory `member_ok` cleared by revoke events + ≤5 s TTL DB re-check.
- `mark_read` monotonic. `asend_to_inboxes` gated by a per-loop process-wide semaphore (20).
  `live_rooms._send_all` batched. Channel-layer Redis pool `REDIS_MAX_CONNECTIONS` 1000
  (redis-py 8 default 100 broke a 150-socket burst).
- inbox_message counts fallback removed (producer always sends counts).
- No thread_sensitive=False (revisit with numbers).

## Results (medians, 50 members ×2 tabs, Redis)
First room frame 70 → 16 ms; last room frame 93 → 24 ms; last inbox 166 → 128 ms; typing in
room B during @all 149 → 18 ms (p95 75). 827 tests.

## Known / deferred
- In a ~150-socket close burst an observer occasionally misses one offline `presence` frame
  (server sends it, no error logged; capacity ruled out); the 30 s ping snapshot corrects it.
- Pre-existing: signing out in one tab leaves the session's other sockets open (Avk 4 Dec:
  separate small PR after P13).

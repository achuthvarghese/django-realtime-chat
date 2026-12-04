# P13 async delivery: plan (draft, 3 Dec 2026)

Branch `dev-async-delivery`, one PR into `dev` (two commits: inbox, then room). Size M.
Builder: backend-dev. Reviewers: code-reviewer, security-auditor, performance-profiler, user-tester.
Order (Avk, 3 Dec): async delivery → C4 privacy → C3 whispers → C2 quiet hours.

## Approach
- Room and inbox consumers become async (`AsyncWebsocketConsumer`). Database work stays in
  the existing sync code, run through `database_sync_to_async` (thread_sensitive=True), so
  pure-send event handlers no longer queue behind other sockets' database work.
- Rule: a transaction never spans an `await`; `atomic` blocks and on_commit sends stay inside
  one database call. Join-then-check membership order kept.
- Sending a message: two calls. Save, then room frames go out; then counts and notifications,
  then inbox sends. Room frames stop waiting for the counts.
- Inbox presence on connect/disconnect is sent to contacts together, not one by one.
- Frame shapes, close codes and error texts unchanged. Per-socket order kept.
- Not in P13: thread_sensitive=False (parallel DB work).

## Targets (performance-profiler, P11d bench: 50 members, 2 tabs, Redis)
First room frame 131 → ≤ 75 ms; last frame no slower (230 / 264 ms); 8 queries per message;
a typing frame in room B while room A sends @all < 20 ms.

## Questions (recommended first)
1. Targets: ≤ 75 ms first frame and no slower last frame / only "no slower than today".
2. thread_sensitive=False for the counts query: not now / try it behind a setting.
3. Fix two gaps found (unguarded mark_read after save can close the socket on a locked DB;
   serial presence sends): in P13 / separate PR.
4. Also batch live_rooms sends on edit/delete: yes / leave.

## Risks
Transaction split across awaits (contract rule + review); join-then-check (race tests,
security-auditor); async_to_sync on the event loop (tests per handler); smaller gain than hoped
because DB work is still serial (bench first, then Q2).

## Decided
Avk, 3 Dec 2026: "all recommended" (Q1–Q4: ≤ 75 ms target; thread_sensitive=False not now;
fix both gaps in P13; batch live_rooms sends).

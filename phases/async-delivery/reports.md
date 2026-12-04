# Phase 13 reports

- idea-planner: async outside, sync inside; two-call save; thread_sensitive stays True; found the
  unguarded mark_read after save and serial presence sends.
- performance-profiler round 1: first frame 70 → 15.5 ms, last frames faster; typing 95 ms (target
  <20 missed); ~300–1500 Redis "Too many connections" lines on mass disconnect.
- code-reviewer round 1 (no blockers): read marker could go backwards; gather() cancel cascade;
  unretrieved task exceptions; failed json send skipped the follow-up; test gaps.
- security-auditor (low risk): removed member got room_activity + mention notify after
  room_removed (follow-up used members captured at save) — fixed by re-filtering.
- user-tester: no regressions in 10+ scenarios; pre-existing sign-out bug found (other tabs keep a
  live socket and can send after logout).
- Fix round (backend-dev): all 8 items. code-reviewer re-check: semaphore was per call — fixed by
  the orchestrator (per-loop shared gate + test), plus mark_read create race.
- performance-profiler round 2: typing 18 ms; errors persisted → orchestrator traced to redis-py's
  100-connection pool default; 1000 → 0 errors in 11 runs; occasional single missed offline frame.
- CI on #46 green.

# P11d reports

- performance-profiler (before): 305 queries/message (298 per-tab room_counts), 460/724 ms to last frame, 198 rate-limit cache calls (@all), room_summaries_for_users 860 ms. See baseline.txt.
- After (same bench): 8/10 queries, 230/264 ms to last frame, rate limits 2 get_many + 2 set_many, room_summaries_for_users 67 ms. First room frame 71 -> 131 ms (sender's handler counts for everyone before the shared sync thread delivers room frames). See after.txt.
- code-reviewer: no blocking bugs; fixed out-of-order counts (client keeps newest), repeated recipients in _modes, docstring; added seeded equality test. Bench then found the mention count re-running correlated IN per row (~1 s per never-read member); fixed with per-row EXISTS (50 members ~80 ms).
- user-tester: no bugs in 10 scenarios (2 tabs each, bursts, read race, muted, direct, notify caps, clear, add member). Pre-existing: clearing a chat doesn't clear the badge in other tabs; Daphne "send on a closed protocol" log noise.

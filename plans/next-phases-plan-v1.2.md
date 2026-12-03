# Relay: next phases plan, v1.2 (draft)

Drafted 3 Dec 2026 for Avk. Starting point: `dev` = `master` at 4742f38 (+ PR #42),
no open PRs. Merged on `dev` and waiting for v1.3.0: P10e command palette, P11b
shortcuts and group colours, P11c polish, P11d faster fan-out.

## Order at a glance (recommended)

| # | Phase | Branch | Size | Team | Why now |
|---|---|---|---|---|---|
| 1 | P11e tab-sync fixes | `dev-tab-sync-fixes` | S | orchestrator builds directly; code-reviewer, user-tester | Last known bug (clearing a chat leaves the badge in other tabs); ship it inside v1.3.0 |
| 2 | Release v1.3.0 | `dev-release-v1.3` | S | docs-writer | Four phases are merged but unreleased; tidy the CHANGELOG (Unreleased mixes P11b and P11d), notes PR first, then tag (lesson from v1.2.0) |
| 3 | P13 async delivery | `dev-async-delivery` | M–L | backend-dev; performance-profiler, code-reviewer, security-auditor | P11d follow-up: one shared sync thread serialises every socket handler, so a busy room slows everyone (+60 ms on the first room frame) |
| 4 | C1 catch-up | `dev-catch-up` | M | idea-planner, backend, frontend; ui-ux, user-tester | Biggest visible gain: "New messages" line, jump to latest, per-chat drafts, "What you missed" on return; brings `?around=<id>` history |
| 5 | C4 privacy | `dev-privacy` | M | database-designer, backend, frontend; security-auditor | Optional read receipts and Settings → Privacy; builds on `room_read.read_at` |
| 6 | C3 whispers | `dev-whispers` | M | backend, frontend; security-auditor | Messages for chosen members, on the existing `visible_for` rule |
| 7 | C2 quiet hours | `dev-quiet-hours` | M | backend, frontend | Quiet hours and "send when they're available"; needs scheduled sends |
| 8 | C5 guest drop-in rooms | `dev-guest-rooms` | L | full team; security-auditor | Link, random name, expiry; most abuse and auth risk, so last |

## Phase details

**1. P11e tab-sync fixes (S).** Clearing history in one tab clears the unread and
"@" badges in every tab of that person (inbox frame, reusing `room_read`). Also
silence Daphne "send on a closed protocol" log noise when tabs close. Tests plus
a two-tab Playwright check.

**2. Release v1.3.0 (S).** CHANGELOG section `v1.3.0` covering P10e, P11b, P11c,
P11d, P11e; PR into `dev`; release PR `dev` → `master`; tag `v1.3.0` only after
the notes are on `master`. Then end the temporary "sync dev to master after every
phase" rule (Avk to confirm), since releases take over that job.
Avk's step in GitHub: make `dev` the default branch (open since PR #34).

**3. P13 async delivery (M–L).** Move the room and inbox consumers to
`AsyncJsonWebsocketConsumer`, DB work through `database_sync_to_async` in a few
batched calls, so handlers stop queueing on one thread. Frame shapes unchanged.
performance-profiler benches 50 members and 200 sockets before and after
(target: first room frame back under the pre-P11d time, no query-count rise).
Risk: wide test churn in consumer tests; security-auditor re-checks join-then-check
and after-commit revokes.

**4. C1 catch-up (M).** "New messages" divider at the first unread, a "Jump to
latest (N)" pill when scrolled up, drafts kept per chat (browser storage, cleared
on send), and a "What you missed" summary when you open a chat with many unread.
Adds `?around=<id>` history so jumps load around a message instead of paging.
Gets its own idea-planner plan and questions.

**5–8. Calm and private C4, C3, C2, C5.** Each gets its own short plan and
questions when it comes up.

## Deferred, not scheduled
Hash-locked requirements, self-hosted fonts (drop Google from CSP), image
digests; search FTS or trigram and SQLite non-ASCII case folding; reaction delta
frames; edit-box autocomplete; `revoke_sessions` full scan.

## Outside the phases
Deploying on the home server (`docs/deploy.md`) is still Avk's step.

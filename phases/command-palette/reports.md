# P10e reports
## code-reviewer (9a2ab4a) — no MUST
S1 applyMessagesDeleted O(ids×messages) → Map; S2 clear_room delete_mine not rate-limited → flood counter/clear:<pk>; S3 SQLite ASCII-only case fold (doc or casefold); S4 search ratelimit charged before clean (short queries burn budget); S5 palette Enter while busy opens first chat; S6 closeSlash hides mention list. NITs: regex per row, toast+announce double, excerpt whitespace normalisation, tests for invalid delete_mine and 500-chunking.
## ui-ux-designer (9a2ab4a)
1 selected-row time contrast <4.5 (aside color-mix 78%); 2 Ctrl K hint chip faint (85%, border 45%); 3 tablet find 36px → 44 coarse; 4 clear copy: "This hides the messages in <room> for you only. Everyone else still sees them." + helper "Removes them for all members. Can't be undone."; 5 ticked → filled danger "Delete and clear"; 6 checkbox focus ring; 7 empty state "No matches for 'x'. Try a name or a word from the message."; 8 time format like chat list; 9 "Group · N members"; 10 highlight word starts; 11 safe-area top on phone; 12 hide footer on coarse.
## security-auditor (9a2ab4a) — no crit/high/med
L1 inbox previewText treats any "* " text as action (spoof in preview) → use last_kind/kind. I1 crafted jump link pages ≤10×100 (self-DoS, no leak; deferred: ?around=<id>). Search privacy, kind validation, delete_mine per-viewer ids, /invite /leave, XSS all confirmed fine.
## performance-profiler (9a2ab4a; 150k msgs, 1.05M visible_for)
Search 2 queries (no N+1), 209–365 ms for a 140k-visible user (linear; defer FTS/trigram/recency cap). delete_mine fixed 6 queries, 445 ms for 2,171 msgs × 50 viewers; 5×20 KB frames ×50. /me kind filter cost negligible (+4.5 ms). Pre-existing: room_summaries_for_users 609 ms (50 viewers), unread_and_mentions 414 ms (350 rooms) → P11c.
## user-tester (9a2ab4a) — no blockers
Passed: palette jumps (cross/same room), DM create once, phone icon, slash commands, /me live + preview, delete-for-everyone live (quotes, reactions), second tab, odd input, slow network, 429 message.
Minor: person with DM listed under Chats and People; hidden group-only command in DM sent as text. Cosmetic: deleted action has no author; /me hint "* You waves"; bad ?message= stays in URL; jump highlight fades ~2 s.
## Round 1 fixes sent
backend: CR S4, NIT9, NIT10. frontend: CR S1 S5 S6 N7 N8; UX 1–9 11 12; sec L1; UT 1–5 + longer highlight. Deferred: SQLite non-ASCII case (doc), search scan cap/FTS, ?around= history, delete_mine frame size, UX10.
- code-reviewer recheck: all round-1 fixes done, no MUST; stale previewText comment fixed by orchestrator.

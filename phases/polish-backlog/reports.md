# P11c reports (summaries)

| Reviewer | Result | Fixed |
|---|---|---|
| code-reviewer | No critical. Important: read frame cost on the hot path (2 extra queries); minor race between unread check and write | mark_read: one read, one write, one EXISTS over the newly read range (also closes the race); query budget test |
| user-tester | 7 scenarios: cross-tab/device badge clear, added_by announcements, 44 px back, reaction scroll, midnight relabel (fake clock), 2FA counter reset all pass. Client still sends `read` on connect (documented, harmless; server sends nothing when nothing was unread) | — |
| ui-ux-designer | All contrast passes (Slate 4.80, Paper 5.13, preview 5.95/5.39); phone header fine | Paper time opacity 0.85 → 0.9 for margin; PNGs shrunk |

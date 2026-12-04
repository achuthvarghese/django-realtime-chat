# C4 privacy: review summary (PR #48, merged 4 Dec 2026)

Built by subagents (backend, frontend) on `dev-privacy-settings`; merged into `dev` as 8a47a8f.

| Reviewer | Result |
|---|---|
| code-reviewer | Findings fixed (monotonic mark_read with get_or_create fallback; bounded receipt queries) |
| security-auditor | Reciprocal hiding, authors-only `seen` frame, `everyone` counts only eligible members; findings fixed |
| user-tester (2 rounds) | Two-browser receipts, DM/group, hide online, no-JS settings, XSS in popover names; fixed and re-checked |
| ui-ux-designer | Receipt line and popover on Signal tokens, light/dark, phone; Settings → Privacy |

Known, documented: no live retraction of receipts when someone turns them off; the popover can
cover about 20px of the last message on short screens; narrow pre-existing late `room_activity`
race after a clear.

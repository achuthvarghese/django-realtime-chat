# C4 Privacy: plan (draft, 3 Dec 2026)

Branch `dev-privacy-settings`. Size M. Builders: backend-dev, frontend-dev, docs-writer.
Reviewers: code-reviewer, user-tester, ui-ux-designer, security-auditor, performance-profiler.
database-designer: quick check of the missing-Preference predicate and receipt query.

## Scope (recommended)
- Settings → Privacy: "Share read receipts" and "Show when I'm online" (both on by default).
- Direct chats: "Seen" under your newest message once the other person read past it (time on hover).
- Groups: "Seen by N" under your newest message; names in a popover; "Seen by everyone" only when every current member who can see it has read it (no "N of M").
- Reciprocal: hide yours and you don't see others' (server-enforced). Same for online status.
- Not now: hide typing, "last seen".

## Data and frames
- `Preference.read_receipts`, `Preference.show_online` (BooleanField default True) + migration; missing row = default.
- No new read data: reuse `ReadState.last_read_at`; filter by `visible_for` and current membership.
- New room frame `seen` {user, name, read_at}, sent after commit only to authors whose messages were just read (from `presence.mark_read`), never if the reader hides receipts. No live retraction when someone turns receipts off (gone on next load).
- Presence: hidden users are left out of presence broadcasts and "· N online"; saving the setting sends `presence` to contacts.

## Questions (recommended first)
1. Default: on for everyone incl. existing users / off until opt-in / on for new accounts only.
2. Reciprocity: everywhere / none / DMs only.
3. Groups: "Seen by N" + names popover / DMs only / avatar row.
4. Hide online status in C4: yes, reciprocal / yes, not reciprocal / later.
5. Hide typing: not now / yes in C4.
6. Muted chats: receipts as usual / muting stops sending receipts.

## Risks
Late joiners or cleared history shown as "Seen" (visible_for filter + tests); default-on surprise
(CHANGELOG note, Privacy page text); missing Preference rows (explicit predicate + test);
50-member fan-out (author-only frames, query-count test); leaking who hides (no denominators).
Docs gap to fix: websocket-protocol.md intro claims read receipts already exist.

## Decided
Avk, 3 Dec 2026: "All recommended" (Q1–Q6, the first option in each row). Order: async delivery first, then C4, C3, C2.

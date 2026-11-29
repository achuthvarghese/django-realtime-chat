# P10d notifications and mute: agent reports, condensed

## database-designer
- `Membership.muted_at` nullable DateTimeField (plain ALTER TABLE ADD COLUMN on SQLite, no rebuild; a boolean default would rebuild chat_room_members); leaving deletes the row so rejoin resets mute. Migration chat/0008_membership_muted_at.
- `Preference`: notify_direct, notify_mentions, notify_reactions, notify_preview, all default True; account/0003_notification_preferences (rebuilds the small preference table on SQLite; fine). for_user gives defaults; no backfill.
- Reads: rooms_for annotate muted_at=F("memberships__muted_at") (join reused, no extra query) → "muted" key in summary rows; room_summaries_for_users: Exists annotation on the final users query.
- Writes: mute filter(...muted_at null).update(now); unmute selected filter(user=request.user, room_id__in=ids≤500, muted_at not null).update(None) (own rows only, idempotent).
- Push room_changed/inbox.room to the user's own inbox after mute changes (other tabs).
- Notify decision with no per-message queries: save_message loads Membership rows with select_related user (same single query) → event carries muted pks (server-only); InboxConsumer loads Preference at connect, updated by an inbox.preferences frame when saved; notify = not author, not muted, (direct & notify_direct) or (for_you & notify_mentions); room_activity gets notify + preview.
- Reactions: in set_reaction after commit, when on and author ≠ reactor and author in audience: one query for author's muted_at; inbox.reaction to the author's group.
- Risk: account/views.py:154-156 pref.save() without update_fields → lost update between appearance and notification forms; use update_fields (first-time save needs full save/update_or_create).
- Assumption: muted rooms keep their counts (UI hides the unread badge; "@" still shows).

## idea-planner (condensed)
- Verdict: go with changes; desktop browsers only, no service worker.
- Recommends a separate server-built `notify` inbox frame per recipient: {type:"notify", kind: direct|mention|reply|reaction, room, message, tag, title, body, url}. Server applies settings, mute, visible_for, membership, rate limit; client checks device switch, permission, hidden tab.
- Tabs: shared tags (room:<id>, reaction:<message id>) + BroadcastChannel "visible" check (~2 s).
- Tag per room with renotify; click focuses and opens /chat/?room=<id>; close a room's notifications on open/visible.
- No custom sound. Rate limit 10 per 60 s per recipient, silent drop. Shared core/ratelimit.py (reactions keep 10 per 5 s).
- Muted direct chats allowed; reactions in muted chats suppressed; mute resets on leave (Membership.muted_at).
- Server sends real unread + muted:true. Muted list most recently muted first. No-JS forms like Appearance.
- Mute change: room_refresh to own inbox only (room_changed goes to all members).
- Settings: notify_direct, notify_mentions, notify_replies, notify_reactions, notify_show_text (planner has separate replies).
- Fix: Details view builds every summary (chat/views.py:258) -> room_summary(user, room.id).
- Edit mentions never call notify_inboxes; lock with a test.
- Demo: Ops muted for maya (title (12)->(6)), one direct chat muted for arjun, lee show text off.
- Later phase idea: Web Push (service worker, VAPID) for closed tabs and Android.

## code-reviewer round 1 (cec5a94) — no must; OK after CR1
- CR1 (should, backend): reaction on/off loop exhausts author's notify budget (10/60 s) → blocks DM/mention notifications. Fix: per reactor+message+emoji dedupe (1 per 300 s) and/or separate reaction budget.
- CR2 (should, fe+be): settings JSON posts whole form → cross-tab lost update. Fix: send only changed field (`field`), server saves that one.
- CR3 (should, fe): several hidden tabs all notify with renotify → multiple alerts. Fix: elect one tab (Web Locks / last visible).
- CR4 (nit, fe): heartbeat only on chat page; visible Settings tab doesn't suppress.
- CR5 (nit, fe): revert on failure uses !box.checked; use remembered wanted.
- CR6 (nit, be): use message.visible_for.filter(pk=).exists(). CR7 (nit): unused imports in test_notifications.py.
- Gaps: tests for CR1 and CR2.

## ui-ux-designer round 1 (cec5a94) — ship after UX1, UX2
- UX1 (a11y): Details toggle has changing label + aria-pressed → double negative. Fix A: drop aria-pressed, keep changing label (template + details.js).
- UX2 (a11y): focus lost to BODY after unmuting last chat → focus empty state (tabIndex -1) / next checkbox.
- UX3: add [data-mute-hint] "You'll still be notified about mentions and replies." (hidden when unmuted); .details__mute flex column.
- UX4: Mute/Clear history buttons 19.5px → min-height 44px on pointer: coarse.
- UX5: renderDevice re-attaches live region label; keep label, replace siblings.
- UX6: Paper light muted preview 3.27:1 → color-mix instead of opacity (plain preview 4.15:1 pre-existing, log).
- UX7: titles "Maya Patel mentioned you in Ops" / "Maya Patel replied in Ops".
- UX8: disable Unmute selected until checked; typographic quotes; denied hint wording.
- Screenshots: team/notify/design/.

## security-auditor round 1 (cec5a94) — risk low; PoCs scratchpad/sec/test_poc_notify.py
- SN1 (low, be): one sender exhausts recipient's shared 10/60 s quota (DMs or reaction toggling). Fix: per-sender key notify:<recipient>:<sender> ~3/60 s before the shared one.
- SN2 (low, fe): deleted message's room:<id> notification stays. Fix: close room tag when stored frame.message matches on deleted message_updated / room_refresh (or server notify_retract); document OS copy.
- SN3 (info): "no text leaves the server" is overstated; room_activity still carries the text (preview). Reword docstring/docs to "no text in notifications".
- SN4 (info): memberships loaded before the atomic block; optional move inside.
- All visibility checks, CSRF, 404, unmute cap, next redirect, client text-only: OK.

## user-tester round 1 (cec5a94) — 54/60 pass; scripts team/notify/test/
- UT1 (major, fe): Android Chrome: Notification exists but constructor throws → shows "On" but nothing appears. Fix: treat as unsupported (probe constructor in try/catch / mobile UA data).
- UT2 (major, decision): maya title is (7) (unmuted unread 6 + muted Ops "@" 1) — correct per rule; demo_data.py:203 comment, core/tests.py:291 and docs say (6)/(12). Decision: (7) is right; fix comments/test to assert the title sum.
- UT3 (minor, fe): two hidden tabs both alert (= CR3).
- UT4 (minor): no way to mute without JS (Details opener JS-only) → defer, document.
- UT5 (a11y, fe): after Turn on denied, focus falls to body → focus status/section.
- UT6 (cosmetic, be): no-JS Unmute selected with nothing ticked gives no message.

## performance-profiler round 1 (cec5a94) — scripts team/notify/perf/
- Direct +1 q (+1.6 ms); 50-member mention-49 30 ms vs 20.8 (98 cache calls); set_reaction 9→12 q; rooms_for flat; Details 216→54 ms.
- PF1 (be+fe): unmute 500 → 500 room_refresh → 500 summary fetches/tab (~14.9 s). Fix: one own-inbox frame `rooms_muted {rooms, muted}`, client sets rows without fetch. → SENT round 1.
- PF2 (fe): bell SVG in every row (+7k nodes/1000 rooms, +526 KB) → only when muted / <use>. → SENT.
- PF3 (be): per-notified cost (separate sends + 2 cache calls each) → bulk get_many / piggyback inbox.message. DEFERRED (rare case, M effort).
- PF4 (fe): 1 s heartbeat → post on change + pagehide goodbye. → SENT.
- PF5 (be): for_reaction repeats audience checks → pass audience (12→10 q). → SENT.
- Pre-existing: notify_inboxes 50 sends; room_summaries_for_users 670 ms.

## code-reviewer round 2 (64a0f57) — CR1–CR7 fixed
- CR8 (must, fe+be): Web Locks key tag:message held 5 s → 2nd reaction on same message within 5 s dropped. Fix: server `nid` (uuid4 hex) per payload; election key = nid.
- CR9 (should, fe): visibleTabs never expire (no pagehide on crash) → slow heartbeat 15 s, expire 40 s.
- CR10 (should, fe): stale summary fetch can undo muted → mutedSeq guard in applyIdentity.
- CR11 (should, fe): fallback election drops early claims → keep claims for unknown keys ~1 s.
- CR12 (nit, be): per-sender 3/min stops a fast DM conversation at msg 3, stale text. Decision (orchestrator): over per-sender cap → still send with "silent": true (client: silent, renotify false; same tag replaces text); over shared cap → drop.
- CR13 (nit, fe): check permission before support probe in allowed().

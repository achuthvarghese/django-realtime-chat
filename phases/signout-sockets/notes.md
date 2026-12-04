# Sign-out closes the browser's other tabs

PR #47 (merged 4 Dec 2026), branch `dev-signout-sockets`. Found by user-tester in P13 (pre-existing).
Avk 4 Dec: "Small separate PR after P13". Built directly by the orchestrator.

- Bug: after signing out in one tab, the browser's other tabs kept live sockets and could still send.
- Fix: each room/inbox socket with a session cookie joins `session_<sha256(key)[:40]>`
  (`realtime.session_group`); `user_logout` calls `sessions.close_session_sockets(key)` after
  `logout()`, sending the existing `session.revoked` → 4001 → reconnect → 4401 → sign-in.
  Other browsers stay signed in.
- Tests: `account/test_signout_sockets.py` (fail without the fix). Browser check: tab B went to
  sign-in, second browser stayed. 829 passed; CI green.

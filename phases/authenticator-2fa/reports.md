## ui-ux-designer
1 verify page duplicate error; 2 label "Authenticator or recovery code"; 3 enterkeyhint; 4 turn-off hint above fields; 5 .recovery-actions wrap; 6 phone QR 200px centered; 7 pending hint copy; 8 slashed-zero key; 9 "On" badge; 11 "Cancel setup".
## security-auditor
H1 recover with TOTP alone = one-factor takeover → drop TOTP branch from recover (recovery codes only; operators reset_password --remove-2fa). M2 separate guess budget (gone with H1). L3 timing (gone with H1). Info4 pending marker survives password reset → store get_session_auth_hash in marker, compare at step 2. Rest fine. PoCs in scratchpad/sec2fa/.
## code-reviewer
1 flaky thread test (freeze step, capture exceptions, barrier); 2 confirm not atomic (wrap confirm+generate); 3 setup double-click IntegrityError; 4 JS quick retry only for 1006/4001 (4429 skips 10 s wait); 5 clear 2fa counters on success (minor); 6 admin redirect test.
## user-tester
Major: kicked device stuck on "Reconnecting…" (handshake 403, never 4401). Minor: second verify tab gets CSRF page. Cosmetic: copy status headless. Friction: no time hint on 429; Security page long.

"""Sign-in throttling, shared by the site and the admin login.

Failures count per account (5 in 15 minutes) and per client address (20 in
15 minutes), so one person's typos can't lock others out of the same address.
Successful sign-ins count nothing. A correct second-step code also clears
that account's 2FA failures (`clear_account`); the per-address count stays,
so guessing across many accounts is still capped. See core/ratelimit.py.
"""

from account.usernames import tidy
from core import ratelimit
from core.clientip import client_ip

ACCOUNT_LIMIT = 5
IP_LIMIT = 20
WINDOW = 15 * 60


def _keys(request, username, scope="login"):
    # Same normalisation as sign-in itself, so "Maya" and "maya " share one
    # counter.
    name = tidy(username or "").lower()
    keys = [(f"{scope}:user:{name}", ACCOUNT_LIMIT)]
    if request is not None:
        keys.append((f"{scope}:ip:{client_ip(request)}", IP_LIMIT))
    return keys


def is_blocked(request, username, scope="login"):
    return any(
        ratelimit.exceeded(key, limit, WINDOW)
        for key, limit in _keys(request, username, scope)
    )


def record_failure(request, username, scope="login"):
    for key, _limit in _keys(request, username, scope):
        ratelimit.record(key, WINDOW)


def clear_account(username, scope):
    """Forget this account's failures in `scope` (after a correct code).
    The per-address counter is left alone."""
    key, _limit = _keys(None, username, scope)[0]
    ratelimit.clear(key)

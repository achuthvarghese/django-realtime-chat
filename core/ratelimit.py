"""A small sliding-window rate limit kept in the Django cache.

    if not ratelimit.hit(f"react:{user.pk}", limit=10, window=5):
        refuse()

The window lives in the cache, so every process that shares the cache (and
every socket of a user) draws on the same count, and reconnecting doesn't
reset it. The read and write aren't atomic: racing callers can slip a few
over the limit, never far.
"""

import time

from django.core.cache import cache


def hit(key, limit, window, now=None):
    """Count one event for `key` and return True if it's allowed: fewer than
    `limit` events in the last `window` seconds. A refused event isn't
    counted, so a flood doesn't extend the wait."""
    now = time.time() if now is None else now
    recent = [t for t in cache.get(key, []) if now - t < window]
    if len(recent) >= limit:
        return False
    recent.append(now)
    cache.set(key, recent, timeout=int(window) + 1)
    return True


def hit_many(requests, now=None):
    """hit() for many (key, limit, window) at once, in two cache calls (one
    get_many, one set_many per window length) instead of two per key.
    Returns a list of booleans in the same order. Repeated keys count in
    order, as separate hit() calls would."""
    now = time.time() if now is None else now
    requests = list(requests)
    if not requests:
        return []
    stored = cache.get_many(list(dict.fromkeys(key for key, _l, _w in requests)))
    windows = {}
    changed = {}
    allowed = []
    for key, limit, window in requests:
        recent = [t for t in stored.get(key, []) if now - t < window]
        if len(recent) >= limit:
            allowed.append(False)
            continue
        recent.append(now)
        stored[key] = recent
        changed[key] = recent
        windows[key] = max(windows.get(key, 0), int(window) + 1)
        allowed.append(True)
    by_timeout = {}
    for key, recent in changed.items():
        by_timeout.setdefault(windows[key], {})[key] = recent
    for timeout, values in by_timeout.items():
        cache.set_many(values, timeout=timeout)
    return allowed


def exceeded(key, limit, window, now=None):
    """True if `key` already has `limit` events in the last `window` seconds.
    Counts nothing; pair with `record` to count only some events (failed
    sign-ins)."""
    now = time.time() if now is None else now
    return len([t for t in cache.get(key, []) if now - t < window]) >= limit


def record(key, window, now=None):
    """Count one event for `key`."""
    now = time.time() if now is None else now
    recent = [t for t in cache.get(key, []) if now - t < window]
    recent.append(now)
    cache.set(key, recent, timeout=int(window) + 1)


def clear(key):
    """Forget every event counted for `key`."""
    cache.delete(key)

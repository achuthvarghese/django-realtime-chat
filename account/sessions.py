"""Signing a user out of their other devices: delete their sessions and
close their open sockets.

Used after a password change or reset, when an account is deactivated, and by
"Sign out other devices". Sockets of the user (room and inbox) listen on the
`user_<pk>` group (chat/realtime.py) and ALL close with 4001 (session
changed), including the current browser's: it reconnects with its cookie and
gets in only if that session still exists, so a thief holding an old cookie
gets 4401 instead. Callers that keep the current session rotate its key first
(`request.session.cycle_key()`, or `update_session_auth_hash`).

Finding a user's sessions means scanning every unexpired session row and
decoding it, because the session table has no user column. That is fine at
self-hosted scale; revisit if a deployment has very many live sessions.

`user_changed` hooks (account/signals.py) call `revoke_sessions` for password
or is_active changes made outside the views (admin, shell, `changepassword`).
Code that revokes by itself, keeping a session, wraps the save in
`handling_revocation()` so the hook stays out of the way.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.utils import timezone

from chat.realtime import session_group, user_group

logger = logging.getLogger(__name__)

__all__ = [
    "close_session_sockets",
    "handling_revocation",
    "revoke_sessions",
    "user_group",
]

_handled = ContextVar("revocation_handled", default=False)


@contextmanager
def handling_revocation():
    """Saves inside this block don't trigger the automatic revoke hook; the
    caller calls `revoke_sessions` itself."""
    token = _handled.set(True)
    try:
        yield
    finally:
        _handled.reset(token)


def revocation_handled():
    return _handled.get()


def close_session_sockets(session_key):
    """Close every socket opened with this browser session (its other tabs)
    with 4001; they reconnect, the server finds the session gone and answers
    4401, and the page goes to sign-in. Failures are logged, not raised."""
    if not session_key:
        return
    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(
                session_group(session_key), {"type": "session.revoked"}
            )
    except Exception:
        logger.exception("Could not close the signed-out session's sockets")


def revoke_sessions(user, keep_session_key=None):
    """Delete the user's sessions except `keep_session_key`, and close all of
    their sockets. Returns how many sessions were deleted. Failures are
    logged, not raised: this runs after the password is already saved."""
    deleted = 0
    try:
        stale = [
            session.pk
            for session in Session.objects.filter(
                expire_date__gt=timezone.now()
            ).iterator()
            if session.pk != keep_session_key
            and session.get_decoded().get(SESSION_KEY) == str(user.pk)
        ]
        Session.objects.filter(pk__in=stale).delete()
        deleted = len(stale)
    except Exception:
        logger.exception("Could not revoke sessions: user=%s", user.pk)
    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(
                user_group(user.pk), {"type": "session.revoked"}
            )
    except Exception:
        logger.exception("Could not close sockets: user=%s", user.pk)
    return deleted

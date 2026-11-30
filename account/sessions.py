"""Signing a user out of their other devices: delete their sessions and
close their open sockets.

Used after a password change or reset, and by "Sign out other devices".
Sockets listen on the `user_<pk>` group (chat/realtime.py) and close with
4401 unless they belong to the session to keep.

Finding a user's sessions means scanning every unexpired session row and
decoding it, because the session table has no user column. That is fine at
self-hosted scale; revisit if a deployment has very many live sessions.
"""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.utils import timezone

from chat.realtime import user_group

logger = logging.getLogger(__name__)

__all__ = ["revoke_sessions", "user_group"]


def revoke_sessions(user, keep_session_key=None, keep_socket_key=None):
    """Delete the user's sessions except `keep_session_key`, and tell their
    sockets to close, except those of `keep_socket_key` (default: the same
    key). The two differ after a password change, which gives the current
    session a new key while its sockets still carry the old one. Returns how
    many sessions were deleted."""
    stale = [
        session.pk
        for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator()
        if session.pk != keep_session_key
        and session.get_decoded().get(SESSION_KEY) == str(user.pk)
    ]
    Session.objects.filter(pk__in=stale).delete()
    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(
                user_group(user.pk),
                {
                    "type": "session.revoked",
                    "keep": keep_socket_key or keep_session_key or "",
                },
            )
    except Exception:
        logger.exception(
            "Could not notify sockets of revoked sessions: user=%s", user.pk
        )
    return len(stale)

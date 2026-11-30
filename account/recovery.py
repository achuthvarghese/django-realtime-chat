"""Recovery codes: one-time codes that let someone who forgot their password
set a new one without an operator.

A set is 10 codes like ``k3m9x-7q2fh``. Only a keyed hash (HMAC-SHA256) of
each code is stored; the plain codes exist once, in the return value of
`generate`. Codes are checked after lowercasing and dropping spaces and
dashes, so people can type them loosely.

The key is ``settings.RECOVERY_CODE_KEY`` if set, otherwise derived from
``SECRET_KEY``. Rotating SECRET_KEY without setting RECOVERY_CODE_KEY
therefore invalidates every code.
"""

import hashlib
import hmac
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Min, Q
from django.utils import timezone

from account.models import RecoveryCode
from account.usernames import tidy

User = get_user_model()

# Lowercase letters and digits without the look-alikes (0 o, 1 l i).
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
GROUP_LENGTH = 5
GROUPS = 2
CODES_PER_SET = 10


def _key():
    configured = getattr(settings, "RECOVERY_CODE_KEY", "")
    if configured:
        return configured.encode()
    return hashlib.sha256(b"relay.recovery" + settings.SECRET_KEY.encode()).digest()


def normalise(code):
    """Lowercase, no whitespace or dashes."""
    return "".join(ch for ch in (code or "").lower() if not ch.isspace() and ch != "-")


def hash_code(code):
    return hmac.new(_key(), normalise(code).encode(), hashlib.sha256).hexdigest()


def _new_code():
    groups = (
        "".join(secrets.choice(ALPHABET) for _ in range(GROUP_LENGTH))
        for _ in range(GROUPS)
    )
    return "-".join(groups)


def generate(user):
    """Replace the user's codes with a fresh set and return the plain codes.
    Atomic: the user row is locked, so two requests can't leave a mix."""
    codes = set()
    while len(codes) < CODES_PER_SET:
        codes.add(_new_code())
    codes = sorted(codes)
    now = timezone.now()
    with transaction.atomic():
        # Serialises concurrent generate/revoke for one user. (SQLite
        # ignores the lock but runs write transactions one at a time.)
        User.objects.select_for_update().get(pk=user.pk)
        RecoveryCode.objects.filter(user=user).delete()
        RecoveryCode.objects.bulk_create(
            RecoveryCode(user=user, code_hash=hash_code(code), created_at=now)
            for code in codes
        )
    return codes


def verify_and_consume(username, code):
    """Use one code. Returns the user, or None for any failure (unknown or
    inactive user, wrong, used or missing code); callers can't tell which.
    The hash is always computed and there is one lookup either way."""
    code_hash = hash_code(code)
    match = (
        RecoveryCode.objects.filter(
            code_hash=code_hash,
            used_at__isnull=True,
            user__username__iexact=tidy(username or ""),
            user__is_active=True,
        )
        .select_related("user")
        .first()
    )
    if match is None:
        return None
    # Atomic claim: of two requests with the same code, one updates the row.
    claimed = RecoveryCode.objects.filter(pk=match.pk, used_at__isnull=True).update(
        used_at=timezone.now()
    )
    return match.user if claimed == 1 else None


def remaining(user):
    return RecoveryCode.objects.filter(user=user, used_at__isnull=True).count()


def status(user):
    """{"enabled", "remaining", "created_at"} in one query. Opted in means
    the user has any codes, used or not."""
    row = RecoveryCode.objects.filter(user=user).aggregate(
        total=Count("pk"),
        left=Count("pk", filter=Q(used_at__isnull=True)),
        created=Min("created_at"),
    )
    return {
        "enabled": row["total"] > 0,
        "remaining": row["left"],
        "created_at": row["created"],
    }


def revoke(user):
    """Turn recovery codes off: delete every code of the user."""
    RecoveryCode.objects.filter(user=user).delete()

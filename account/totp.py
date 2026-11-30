"""Authenticator app (optional two-step sign-in): TOTP, RFC 6238.

6 digits, 30-second steps, SHA1 (what every authenticator app supports).
A code is accepted for the previous, current and next step (clock drift) and
only once: `TOTPDevice.last_used_step` records the newest step used, and a
claim is one conditional UPDATE, so of two requests with the same code one
wins.

"2FA on" means a device row with `confirmed_at` set; every check here filters
on it. A row without it is a setup in progress and expires after an hour.

The base32 key is stored as a Fernet token (`settings.TOTP_KEYS`, first key
encrypts, all decrypt; empty derives one key from SECRET_KEY). A token that
can't be decrypted is logged and treated as no usable device, never a 500:
sign-in then accepts recovery codes only.
"""

import base64
import hashlib
import hmac
import logging
import time
from datetime import timedelta

import pyotp
import segno
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from account.models import TOTPDevice

logger = logging.getLogger(__name__)

DIGITS = 6
INTERVAL = 30
DRIFT_STEPS = 1
SETUP_TTL = timedelta(hours=1)


def _fernet():
    keys = list(getattr(settings, "TOTP_KEYS", None) or [])
    if not keys:
        digest = hashlib.sha256(b"relay.totp" + settings.SECRET_KEY.encode()).digest()
        keys = [base64.urlsafe_b64encode(digest).decode()]
    return MultiFernet([Fernet(key) for key in keys])


def _encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def _decrypt(device):
    """The base32 key, or None when the stored token can't be read."""
    try:
        return _fernet().decrypt(device.secret.encode()).decode()
    except (InvalidToken, ValueError, TypeError):
        logger.warning("Could not decrypt authenticator key: user=%s", device.user_id)
        return None


def normalise(code):
    return "".join(ch for ch in (code or "") if not ch.isspace())


def looks_like_code(code):
    code = normalise(code)
    return len(code) == DIGITS and code.isascii() and code.isdigit()


def _current_step():
    return int(time.time()) // INTERVAL


def _match_step(secret, code):
    """The step `code` is valid for (within the drift window), or None. All
    candidate steps are compared, so timing doesn't show which one matched."""
    code = normalise(code)
    if not looks_like_code(code):
        return None
    totp = pyotp.TOTP(secret, digits=DIGITS, interval=INTERVAL)
    now = _current_step()
    matched = None
    for step in range(now - DRIFT_STEPS, now + DRIFT_STEPS + 1):
        expected = totp.at(step * INTERVAL)
        if hmac.compare_digest(expected.encode(), code.encode()):
            matched = step
    return matched


def _fresh(device):
    return device.created_at > timezone.now() - SETUP_TTL


def status(user):
    """{"enabled", "pending", "confirmed_at"} in one query."""
    device = TOTPDevice.objects.filter(user=user).first()
    if device is None:
        return {"enabled": False, "pending": False, "confirmed_at": None}
    if device.confirmed_at is not None:
        return {"enabled": True, "pending": False, "confirmed_at": device.confirmed_at}
    return {"enabled": False, "pending": _fresh(device), "confirmed_at": None}


def is_enabled(user):
    return TOTPDevice.objects.filter(user=user, confirmed_at__isnull=False).exists()


def pending_device(user):
    """The unconfirmed, unexpired setup row, or None."""
    device = TOTPDevice.objects.filter(user=user, confirmed_at__isnull=True).first()
    if device is None or not _fresh(device):
        return None
    device.user = user
    return device


def start_setup(user):
    """Create (or replace) the pending device with a new key. Raises
    ValueError when 2FA is already on."""
    for attempt in range(2):
        try:
            with transaction.atomic():
                if TOTPDevice.objects.filter(
                    user=user, confirmed_at__isnull=False
                ).exists():
                    raise ValueError("Authenticator app is already on.")
                TOTPDevice.objects.filter(user=user, confirmed_at__isnull=True).delete()
                return TOTPDevice.objects.create(
                    user=user, secret=_encrypt(pyotp.random_base32())
                )
        except IntegrityError:
            # A second setup request (a double click) created the row
            # between our delete and create. Try once more; then keep theirs.
            if attempt:
                return TOTPDevice.objects.get(user=user)


def provisioning_uri(user, secret):
    return pyotp.TOTP(secret, digits=DIGITS, interval=INTERVAL).provisioning_uri(
        name=user.get_username(), issuer_name=settings.TOTP_ISSUER
    )


def device_secret(device):
    """The plain base32 key (for the setup page and the demo seed), or None."""
    return _decrypt(device)


def setup_details(device):
    """{"qr_svg", "secret_groups", "uri"} for the pending device, or None if
    its key can't be read. `qr_svg` is inline SVG markup (mark it safe)."""
    secret = _decrypt(device)
    if secret is None:
        return None
    uri = provisioning_uri(device.user, secret)
    qr = segno.make(uri, error="m")
    svg = qr.svg_inline(scale=4, border=0, omitsize=True)
    groups = " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))
    return {"qr_svg": svg, "secret_groups": groups, "uri": uri}


def confirm(user, code):
    """Finish setup if `code` is valid for the pending key. Sets
    `confirmed_at` and claims the step in one UPDATE."""
    device = pending_device(user)
    if device is None:
        return False
    secret = _decrypt(device)
    if secret is None:
        return False
    step = _match_step(secret, code)
    if step is None:
        return False
    claimed = TOTPDevice.objects.filter(
        pk=device.pk, confirmed_at__isnull=True, last_used_step__lt=step
    ).update(confirmed_at=timezone.now(), last_used_step=step)
    return claimed == 1


def verify(user, code):
    """Check a code against the confirmed device and use up its step."""
    device = TOTPDevice.objects.filter(user=user, confirmed_at__isnull=False).first()
    if device is None:
        return False
    secret = _decrypt(device)
    if secret is None:
        return False
    step = _match_step(secret, code)
    if step is None:
        return False
    claimed = TOTPDevice.objects.filter(
        pk=device.pk, confirmed_at__isnull=False, last_used_step__lt=step
    ).update(last_used_step=step)
    return claimed == 1


def cancel_setup(user):
    """Drop a setup in progress. A device that is already on is untouched."""
    TOTPDevice.objects.filter(user=user, confirmed_at__isnull=True).delete()


def disable(user):
    TOTPDevice.objects.filter(user=user).delete()


def cleanup():
    """Delete setups that were never confirmed and are over an hour old."""
    deleted, _ = TOTPDevice.objects.filter(
        confirmed_at__isnull=True, created_at__lt=timezone.now() - SETUP_TTL
    ).delete()
    return deleted

from django.conf import settings
from django.db import models
from django.utils import timezone

from core import theme


class Preference(models.Model):
    """Per-user appearance, notification and privacy settings. Rows are created on
    first save; until then the defaults apply (core/theme.py for
    appearance, every notification event on).

    The notify_* fields choose which events send a browser notification
    (see chat/notifications.py); whether notifications are on at all is a
    per-device choice kept in the browser."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="preference"
    )
    palette = models.CharField(
        max_length=20,
        choices=[(p.key, p.name) for p in theme.PALETTES],
        default=theme.DEFAULT_PALETTE,
    )
    mode = models.CharField(
        max_length=10, choices=theme.MODES, default=theme.DEFAULT_MODE
    )
    density = models.CharField(
        max_length=12, choices=theme.DENSITIES, default=theme.DEFAULT_DENSITY
    )
    notify_direct = models.BooleanField(default=True)
    notify_mentions = models.BooleanField(default=True)
    notify_replies = models.BooleanField(default=True)
    notify_reactions = models.BooleanField(default=True)
    # Off: notifications carry a generic body and no message text.
    notify_show_text = models.BooleanField(default=True)
    # Privacy, both reciprocal (see account/privacy.py): off hides your
    # read receipts and everyone else's from you, or your online status and
    # everyone else's from you.
    read_receipts = models.BooleanField(default=True)
    show_online = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    PRIVACY_FIELDS = ("read_receipts", "show_online")
    NOTIFY_FIELDS = (
        "notify_direct",
        "notify_mentions",
        "notify_replies",
        "notify_reactions",
        "notify_show_text",
    )

    def __str__(self):
        return f"{self.user} · {self.palette}/{self.mode}/{self.density}"

    @classmethod
    def for_user(cls, user):
        """The saved preference, or an unsaved one holding the defaults."""
        try:
            return user.preference
        except cls.DoesNotExist:
            return cls(user=user)


class RecoveryCode(models.Model):
    """One one-time recovery code. Only the keyed hash is stored (see
    account/recovery.py); the code itself is shown once, when generated.

    A user is opted in while they have any rows. All codes of one set share
    `created_at`; using one sets `used_at`."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="recovery_codes",
    )
    code_hash = models.CharField(max_length=64)  # hex HMAC-SHA256
    created_at = models.DateTimeField(default=timezone.now)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code_hash"], name="recoverycode_hash_uniq")
        ]
        indexes = [
            models.Index(fields=["user", "used_at"], name="recoverycode_user_used")
        ]

    def __str__(self):
        return f"Recovery code for {self.user}"


class TOTPDevice(models.Model):
    """A user's authenticator app (optional two-step sign-in). See
    account/totp.py. "2FA on" means `confirmed_at` is set; a row without it
    is a setup in progress.

    `secret` is a Fernet token of the base32 key, never the key itself.
    `last_used_step` is the newest 30-second step accepted, so a code works
    once."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="totp_device"
    )
    secret = models.CharField(max_length=200)
    created_at = models.DateTimeField(default=timezone.now)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_used_step = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(last_used_step__gte=0), name="totp_step_nonneg"
            )
        ]

    def __str__(self):
        return f"Authenticator app for {self.user}"

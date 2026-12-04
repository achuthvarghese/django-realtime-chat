"""Privacy settings as query helpers. A user with no Preference row has the
defaults: both switches on. Both switches are reciprocal: someone who hides
their read receipts (or online status) doesn't see other people's either."""

from django.db.models import Q

from account.models import Preference


def shares_receipts_q(prefix=""):
    """Filter for users who share read receipts. `prefix` is the path to
    the user from the queried model, e.g. "user__"."""
    return Q(**{f"{prefix}preference__isnull": True}) | Q(
        **{f"{prefix}preference__read_receipts": True}
    )


def shows_online_q(prefix=""):
    """Filter for users who show when they're online (see shares_receipts_q)."""
    return Q(**{f"{prefix}preference__isnull": True}) | Q(
        **{f"{prefix}preference__show_online": True}
    )


def _flag(user, field):
    # A fresh query: sockets keep their user object for a long time, so a
    # cached `user.preference` could be stale.
    value = (
        Preference.objects.filter(user_id=user.pk).values_list(field, flat=True).first()
    )
    return True if value is None else value


def shares_receipts(user):
    return _flag(user, "read_receipts")


def shows_online(user):
    return _flag(user, "show_online")

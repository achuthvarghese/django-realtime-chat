"""Sign a user out everywhere when their password changes or they are
deactivated by anything other than our own views: the admin, a shell,
`manage.py changepassword`. Views that keep the current session wrap their
save in `sessions.handling_revocation()`.

Not covered: `save(update_fields=["password"])` alone is treated as Django's
automatic hash upgrade at sign-in and ignored, so a hasher change doesn't
sign everyone out of their other devices. Code that saves only the
password field on purpose must call `sessions.revoke_sessions` itself.
"""

from django.contrib.auth import get_user_model
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from account import sessions

User = get_user_model()


@receiver(pre_save, sender=User, dispatch_uid="account.revoke.pre")
def remember_credentials(sender, instance, update_fields=None, **kwargs):
    instance._revoke_sessions = False
    if instance.pk is None or sessions.revocation_handled():
        return
    if update_fields is not None:
        fields = set(update_fields)
        if fields == {"password"} or not fields & {"password", "is_active"}:
            return
    old = (
        User.objects.filter(pk=instance.pk).values_list("password", "is_active").first()
    )
    if old is None:
        return
    password, is_active = old
    instance._revoke_sessions = password != instance.password or (
        is_active and not instance.is_active
    )


@receiver(post_save, sender=User, dispatch_uid="account.revoke.post")
def revoke_after_save(sender, instance, created, **kwargs):
    if getattr(instance, "_revoke_sessions", False):
        instance._revoke_sessions = False
        sessions.revoke_sessions(instance)

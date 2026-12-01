"""Reset a user's password from the command line.

    python manage.py reset_password <username>
    python manage.py reset_password <username> --revoke-codes
    python manage.py reset_password <username> --remove-2fa

Sets a random temporary password and prints it once to stdout. The user is
signed out everywhere and should change it after signing in. With
--revoke-codes their recovery codes are deleted too (use it when the codes
may have been seen by someone else). With --remove-2fa their authenticator
app is removed (use it when they lost the phone and have no recovery code).
"""

import secrets

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from account import recovery, sessions, totp
from account.usernames import tidy

User = get_user_model()


class Command(BaseCommand):
    help = "Set a random temporary password for a user and sign them out everywhere."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument(
            "--revoke-codes",
            action="store_true",
            help="Also delete the user's recovery codes.",
        )
        parser.add_argument(
            "--remove-2fa",
            action="store_true",
            help="Also remove the user's authenticator app.",
        )

    def handle(self, *args, username, revoke_codes=False, remove_2fa=False, **options):
        user = User.objects.filter(username__iexact=tidy(username)).first()
        if user is None:
            raise CommandError(f"No user named {username!r}.")
        password = secrets.token_urlsafe(12)
        with transaction.atomic():
            user.set_password(password)
            user.save(update_fields=["password"])
            if revoke_codes:
                recovery.revoke(user)
            if remove_2fa:
                totp.disable(user)
        sessions.revoke_sessions(user)
        self.stderr.write(f"Password reset for {user.username}. Temporary password:")
        self.stdout.write(password)

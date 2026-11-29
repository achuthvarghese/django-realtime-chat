"""System checks for deployment settings (run by `manage.py check`)."""

from django.conf import settings
from django.core.checks import Error, Warning, register


@register()
def deployment_settings(app_configs, **kwargs):
    if settings.DEBUG:
        return []
    problems = []
    if "*" in settings.ALLOWED_HOSTS:
        problems.append(
            Error(
                "ALLOWED_HOSTS must list the real host names, not '*'.",
                hint="Set DJANGO_ALLOWED_HOSTS=chat.example.com",
                id="relay.E001",
            )
        )
    if not settings.ALLOWED_HOSTS:
        problems.append(
            Error(
                "ALLOWED_HOSTS is empty, so every request is refused.",
                hint="Set DJANGO_ALLOWED_HOSTS=chat.example.com",
                id="relay.E002",
            )
        )
    if not settings.CSRF_TRUSTED_ORIGINS:
        problems.append(
            Warning(
                "CSRF_TRUSTED_ORIGINS is empty; form posts and WebSocket "
                "connections from your public https origin may be refused.",
                hint="Set DJANGO_CSRF_TRUSTED_ORIGINS=https://chat.example.com",
                id="relay.W001",
            )
        )
    return problems

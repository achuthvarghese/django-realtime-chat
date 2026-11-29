"""System checks for deployment settings (run by `manage.py check`)."""

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register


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


@register(Tags.security, deploy=True)
def client_address_source(app_configs, **kwargs):
    if settings.DEBUG or settings.TRUST_CLOUDFLARE:
        return []
    return [
        Warning(
            "RELAY_TRUST_CLOUDFLARE is off, so the client address is the "
            "connecting peer. Behind a proxy or tunnel every user shares one "
            "address and the per-address rate limits (sign-in, sign-up) "
            "apply to everyone together.",
            hint="Set RELAY_TRUST_CLOUDFLARE=true when the app is reachable "
            "only through the Cloudflare Tunnel.",
            id="relay.W002",
        )
    ]

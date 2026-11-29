"""The address a request really came from.

`REMOTE_ADDR` is the connecting peer: behind the Cloudflare Tunnel that is
the tunnel daemon, not the visitor. Cloudflare puts the visitor in
`CF-Connecting-IP`, but any client can send that header, so it is used only
when `RELAY_TRUST_CLOUDFLARE` is on (the app is reachable only through
Cloudflare). `X-Forwarded-For` is never used: its leftmost value is
whatever the client wrote.
"""

import ipaddress

from django.conf import settings


def client_ip(request):
    if settings.TRUST_CLOUDFLARE:
        candidate = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            pass  # missing or malformed: fall back to the peer address
    return request.META.get("REMOTE_ADDR", "")

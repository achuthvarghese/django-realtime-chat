"""The address a request really came from.

`REMOTE_ADDR` is the connecting peer: behind the Cloudflare Tunnel that is
the tunnel daemon, not the visitor. Cloudflare puts the visitor in
`CF-Connecting-IP`, but any client can send that header, so it is used only
when `RELAY_TRUST_CLOUDFLARE` is on *and* the peer is one of
`RELAY_TRUSTED_PROXIES` (the tunnel daemon). `X-Forwarded-For` is never used:
its leftmost value is whatever the client wrote.
"""

import ipaddress

from django.conf import settings


def _peer_is_trusted(peer):
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    for entry in settings.TRUSTED_PROXIES:
        try:
            if address in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def client_ip(request):
    peer = request.META.get("REMOTE_ADDR", "")
    if settings.TRUST_CLOUDFLARE and _peer_is_trusted(peer):
        candidate = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            pass  # missing or malformed: fall back to the peer address
    return peer

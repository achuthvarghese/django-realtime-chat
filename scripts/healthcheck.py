"""Container health check: GET /healthz on the local server, exit 0 if 200.

Uses only the standard library. The Host header must pass Django's host
validation: RELAY_HEALTH_HOST if set, otherwise the first entry of
DJANGO_ALLOWED_HOSTS with any leading dot removed (".example.com" is sent as
"example.com"; wildcard entries are skipped), otherwise "localhost".
"""

import os
import sys
import urllib.request


def health_host():
    explicit = os.environ.get("RELAY_HEALTH_HOST", "").strip()
    if explicit:
        return explicit
    for entry in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(","):
        entry = entry.strip().lstrip(".")
        if entry and "*" not in entry:
            return entry
    return "localhost"


request = urllib.request.Request(
    "http://127.0.0.1:8000/healthz", headers={"Host": health_host()}
)
try:
    with urllib.request.urlopen(request, timeout=4) as response:
        sys.exit(0 if response.status == 200 else 1)
except Exception:
    sys.exit(1)

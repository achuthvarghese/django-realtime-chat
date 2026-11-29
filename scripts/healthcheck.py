"""Container health check: GET /healthz on the local server, exit 0 if 200.

Uses only the standard library. The Host header is the first entry of
DJANGO_ALLOWED_HOSTS (or localhost), so Django's host validation passes.
"""

import os
import sys
import urllib.request

hosts = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")]
host = next((h for h in hosts if h and not h.startswith((".", "*"))), "localhost")
request = urllib.request.Request(
    "http://127.0.0.1:8000/healthz", headers={"Host": host}
)
try:
    with urllib.request.urlopen(request, timeout=4) as response:
        sys.exit(0 if response.status == 200 else 1)
except Exception:
    sys.exit(1)

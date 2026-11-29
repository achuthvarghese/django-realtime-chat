import logging
import time

from django.conf import settings
from django.db import connection
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render

logger = logging.getLogger(__name__)


HEALTH_CACHE_SECONDS = 5
_health = {"at": 0.0, "body": None, "status": 200}
_redis_client = None


def _redis():
    global _redis_client
    if _redis_client is None:
        import redis

        _redis_client = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=2)
    return _redis_client


def _check_health():
    db = "ok"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception as exc:
        logger.warning("healthz: database check failed (%s)", type(exc).__name__)
        db = "error"

    redis_state = "disabled"
    if settings.REDIS_URL:
        try:
            _redis().ping()
            redis_state = "ok"
        except Exception as exc:
            logger.warning("healthz: redis check failed (%s)", type(exc).__name__)
            redis_state = "error"

    healthy = db == "ok" and redis_state != "error"
    body = {
        "status": "ok" if healthy else "error",
        "version": settings.RELAY_VERSION,
        "db": db,
        "redis": redis_state,
    }
    return body, 200 if healthy else 503


def healthz(request):
    """Liveness and dependency check for the container and the tunnel: the
    release, the database and (when configured) Redis. No login, no secrets;
    503 when a dependency is down. The answer is reused for a few seconds, so
    polling can't load the database or Redis."""
    now = time.monotonic()
    if _health["body"] is None or now - _health["at"] >= HEALTH_CACHE_SECONDS:
        _health["body"], _health["status"] = _check_health()
        _health["at"] = now
    response = JsonResponse(_health["body"], status=_health["status"])
    response["Cache-Control"] = "no-store"
    return response


def csrf_failure(request, reason=""):
    """Render CSRF failures with the site's error page instead of Django's."""
    return render(request, "403_csrf.html", {"title": "Form expired"}, status=403)


def home(request):
    """Public landing page; signed-in users go straight to their chats."""
    if request.user.is_authenticated:
        return redirect("chat:chat")
    return render(
        request, "core/home.html", {"title": "Every conversation, on one line"}
    )


def styleguide(request):
    """Component gallery for development; not available when DEBUG is off."""
    if not settings.DEBUG:
        raise Http404
    sample_messages = [
        {"day": "Yesterday"},
        {
            "time": "18:02",
            "initials": "MR",
            "name": "Maya",
            "text": "Shipping the compact layout tonight",
        },
        {
            "time": "18:02",
            "text": "Rows are one line unless the text wraps",
            "cont": True,
        },
        {"day": "Today"},
        {
            "time": "09:38",
            "initials": "AK",
            "name": "Arjun",
            "text": "Morning. Pulled the branch",
        },
        {
            "time": "09:41",
            "initials": "YO",
            "name": "You",
            "text": "Consecutive messages skip the name",
            "mine": True,
        },
        {
            "time": "09:41",
            "text": "Times show on hover for those",
            "mine": True,
            "cont": True,
        },
    ]
    return render(
        request,
        "core/styleguide.html",
        {"title": "Style guide", "sample_messages": sample_messages},
    )

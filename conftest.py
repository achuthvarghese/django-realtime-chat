import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_cache():
    """Rate limits live in the cache; start every test with empty counters."""
    cache.clear()
    from core import views

    views._health.update(at=0.0, body=None)
    yield
    cache.clear()

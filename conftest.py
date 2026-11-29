import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_cache():
    """Rate limits live in the cache; start every test with empty counters."""
    cache.clear()
    yield
    cache.clear()

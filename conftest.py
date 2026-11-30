import pytest
from channels.testing import WebsocketCommunicator
from django.core.cache import cache

# Every WebsocketCommunicator a test opens is closed after the test, even when
# the test forgets to (or fails first). A communicator left open keeps its
# consumer task alive into the next test, which can stall the next socket
# connect and hang the whole run.
_open_communicators = []
_original_init = WebsocketCommunicator.__init__


def _tracking_init(self, *args, **kwargs):
    _original_init(self, *args, **kwargs)
    _open_communicators.append(self)


WebsocketCommunicator.__init__ = _tracking_init


@pytest.fixture(autouse=True)
async def close_communicators():
    yield
    while _open_communicators:
        communicator = _open_communicators.pop()
        if communicator.future.done():
            continue
        try:
            await communicator.disconnect(timeout=1)
        except Exception:
            communicator.future.cancel()


@pytest.fixture(autouse=True)
def clear_cache():
    """Rate limits live in the cache; start every test with empty counters."""
    cache.clear()
    from core import views

    views._health.update(at=0.0, body=None)
    yield
    cache.clear()

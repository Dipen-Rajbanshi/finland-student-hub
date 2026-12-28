import pytest

from app.services.rate_limit import SlidingWindowLimiter


def test_sliding_window_blocks_until_oldest_hit_expires():
    now = [0.0]
    limiter = SlidingWindowLimiter(limit=2, window_seconds=60, clock=lambda: now[0])

    assert limiter.retry_after("203.0.113.10") is None
    assert limiter.retry_after("203.0.113.10") is None
    assert limiter.retry_after("203.0.113.10") == 60

    now[0] = 59.2
    assert limiter.retry_after("203.0.113.10") == 1

    now[0] = 60.01
    assert limiter.retry_after("203.0.113.10") is None


def test_rate_limit_is_isolated_per_caller_and_can_reset():
    now = [100.0]
    limiter = SlidingWindowLimiter(limit=1, window_seconds=30, clock=lambda: now[0])

    assert limiter.retry_after("198.51.100.1") is None
    assert limiter.retry_after("198.51.100.1") is not None
    assert limiter.retry_after("198.51.100.2") is None

    limiter.reset()
    assert limiter.retry_after("198.51.100.1") is None


@pytest.mark.parametrize("limit", [0, -5])
def test_non_positive_limit_disables_the_limiter(limit):
    limiter = SlidingWindowLimiter(limit=limit, window_seconds=60)
    for _ in range(5):
        assert limiter.retry_after("203.0.113.99") is None

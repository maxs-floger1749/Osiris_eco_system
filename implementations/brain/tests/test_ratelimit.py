"""Rate limiting: bounded bursts, honest retry-after, and isolation per client."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain.ratelimit import RateLimiter  # noqa: E402


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RateLimiterTestCase(unittest.TestCase):
    def test_a_zero_rate_disables_the_limiter(self):
        limiter = RateLimiter(0)
        self.assertFalse(limiter.enabled)
        for _ in range(1000):
            self.assertEqual(limiter.allow("client"), (True, 0.0))

    def test_a_burst_is_spent_and_then_refused_with_a_retry_after(self):
        clock = FakeClock()
        limiter = RateLimiter(60, burst=3, clock=clock)
        self.assertEqual([limiter.allow("a")[0] for _ in range(3)],
                         [True, True, True])
        allowed, retry_after = limiter.allow("a")
        self.assertFalse(allowed)
        self.assertGreater(retry_after, 0.0)
        self.assertLessEqual(retry_after, 1.0)

    def test_tokens_refill_over_time(self):
        clock = FakeClock()
        limiter = RateLimiter(60, burst=2, clock=clock)
        self.assertTrue(limiter.allow("a")[0])
        self.assertTrue(limiter.allow("a")[0])
        self.assertFalse(limiter.allow("a")[0])
        clock.advance(1.0)
        self.assertTrue(limiter.allow("a")[0])
        self.assertFalse(limiter.allow("a")[0])
        clock.advance(5.0)
        self.assertTrue(limiter.allow("a")[0])
        self.assertTrue(limiter.allow("a")[0])
        self.assertFalse(limiter.allow("a")[0])

    def test_keys_are_isolated(self):
        clock = FakeClock()
        limiter = RateLimiter(60, burst=1, clock=clock)
        self.assertTrue(limiter.allow("a")[0])
        self.assertFalse(limiter.allow("a")[0])
        self.assertTrue(limiter.allow("b")[0])

    def test_the_key_set_stays_bounded(self):
        clock = FakeClock()
        limiter = RateLimiter(60, burst=1, max_keys=10, clock=clock)
        for index in range(200):
            limiter.allow(f"client-{index}")
        self.assertLessEqual(limiter.tracked(), 10)

    def test_eviction_drops_the_least_recently_used_key(self):
        clock = FakeClock()
        limiter = RateLimiter(60, burst=1, max_keys=2, clock=clock)
        limiter.allow("old")
        limiter.allow("kept")
        limiter.allow("new")
        self.assertFalse(limiter.allow("kept")[0])
        # "old" was evicted, so it starts with a fresh bucket instead of failing.
        self.assertTrue(limiter.allow("old")[0])

    def test_reset_clears_state(self):
        limiter = RateLimiter(60, burst=1, clock=FakeClock())
        limiter.allow("a")
        self.assertFalse(limiter.allow("a")[0])
        limiter.reset("a")
        self.assertTrue(limiter.allow("a")[0])
        limiter.reset()
        self.assertEqual(limiter.tracked(), 0)

    def test_a_negative_rate_is_refused(self):
        with self.assertRaises(ValueError):
            RateLimiter(-1)


if __name__ == "__main__":
    unittest.main()

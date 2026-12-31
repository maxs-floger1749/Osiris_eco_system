"""The restored event bus, driven through real async callbacks."""
import asyncio
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from observer import EventObserver  # noqa: E402


class EventObserverTestCase(unittest.TestCase):
    def setUp(self):
        self.bus = EventObserver()
        self.seen: list[str] = []

    def test_every_subscriber_receives_the_event(self):
        async def first(data):
            self.seen.append(f"first:{data}")

        async def second(data):
            self.seen.append(f"second:{data}")

        self.bus.subscribe("task", first)
        self.bus.subscribe("task", second)
        delivered = asyncio.run(self.bus.notify("task", "done"))
        self.assertEqual(delivered, 2)
        self.assertEqual(self.seen, ["first:done", "second:done"])

    def test_events_do_not_leak_between_types(self):
        async def handler(data):
            self.seen.append(str(data))

        self.bus.subscribe("alpha", handler)
        asyncio.run(self.bus.notify("beta", "ignored"))
        self.assertEqual(self.seen, [])
        self.assertEqual(self.bus.subscribers("beta"), 0)

    def test_one_failing_subscriber_does_not_silence_the_others(self):
        async def broken(data):
            raise RuntimeError("boom")

        async def healthy(data):
            self.seen.append("healthy")

        self.bus.subscribe("task", broken)
        self.bus.subscribe("task", healthy)
        with self.assertLogs(level="ERROR") as logs:
            delivered = asyncio.run(self.bus.notify("task", None))
        self.assertEqual(delivered, 1)
        self.assertEqual(self.seen, ["healthy"])
        self.assertIn("boom", "\n".join(logs.output))

    def test_unsubscribe_stops_delivery_and_reports_unknown_handlers(self):
        async def handler(data):
            self.seen.append("hit")

        self.bus.subscribe("task", handler)
        self.assertTrue(self.bus.unsubscribe("task", handler))
        self.assertEqual(self.bus.subscribers("task"), 0)
        self.assertEqual(asyncio.run(self.bus.notify("task", None)), 0)
        self.assertEqual(self.seen, [])
        with self.assertLogs(level="WARNING"):
            self.assertFalse(self.bus.unsubscribe("task", handler))


if __name__ == "__main__":
    unittest.main()

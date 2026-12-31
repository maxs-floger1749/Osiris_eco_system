import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from osiris_autonomous_developer.store import StateStore


class LeaseFencingTokenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / 'state.sqlite3')
        self.store.add_task('FENCE-001', 'Reject stale lease generations')
        self.store.set_enabled(True)
        self.first = self.store.claim_next_task('worker-A', lease_seconds=30)

    def tearDown(self):
        self.temp.cleanup()

    def test_reclaimed_task_gets_higher_token_and_rejects_stale_worker(self):
        with patch('osiris_autonomous_developer.store.time.time',
                   return_value=self.first['lease_expires_at'] + 1):
            second = self.store.claim_next_task('worker-B', lease_seconds=30)
        self.assertGreater(second['fencing_token'], self.first['fencing_token'])
        with self.assertRaises(PermissionError):
            self.store.assert_active_lease('FENCE-001', 'worker-A',
                                            self.first['fencing_token'])
        self.store.assert_active_lease('FENCE-001', 'worker-B',
                                       second['fencing_token'])

    def test_stale_token_cannot_finish_current_lease(self):
        with patch('osiris_autonomous_developer.store.time.time',
                   return_value=self.first['lease_expires_at'] + 1):
            second = self.store.claim_next_task('worker-B', lease_seconds=30)
        with self.assertRaises(PermissionError):
            self.store.finish_leased_task('FENCE-001', 'worker-A',
                                          self.first['fencing_token'], 'completed')
        self.store.finish_leased_task('FENCE-001', 'worker-B',
                                      second['fencing_token'], 'completed')


if __name__ == '__main__':
    unittest.main()

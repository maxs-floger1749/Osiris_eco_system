"""Cross-process proof that the queue stays exclusive and recoverable.

Every other test drives the store from one interpreter, so a lease could look
sound while two real workers double-execute a task. These tests start separate
processes against one database file.
"""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.store import BrainStore, LeaseError  # noqa: E402

ROOT = str(Path(__file__).resolve().parents[3])

WORKER = """
import json, sys, time
sys.path.insert(0, {root!r})
from implementations.brain.store import BrainStore
store = BrainStore({db!r})
owner = {owner!r}
claimed = []
for _ in range(200):
    ready = store.ready_tasks("p1", limit=1)
    if not ready:
        break
    try:
        task = store.claim_task("p1", ready[0]["task_id"], owner, 60)
    except Exception:
        continue
    claimed.append(task["task_id"])
    time.sleep(0.02)  # stand-in for agent work, so claims genuinely interleave
    store.finish_task("p1", task["task_id"], owner, task["fencing_token"],
                      "completed", result={{"summary": "done"}})
print(json.dumps(claimed))
"""

CRASHER = """
import os, sys
sys.path.insert(0, {root!r})
from implementations.brain.store import BrainStore
store = BrainStore({db!r})
task = store.claim_task("p1", "t1", "crasher", 300)
os._exit(9)
"""


class MultiProcessQueueTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "brain.db"
        self.store = BrainStore(self.db)
        self.store.create_project("p1", "Multi")

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, source: str, **fields) -> subprocess.CompletedProcess:
        script = source.format(root=ROOT, **fields)
        return subprocess.run([sys.executable, "-c", script],
                              capture_output=True, text=True, timeout=120)

    def _run_together(self, source: str, owners: list[str]
                      ) -> list[subprocess.CompletedProcess]:
        processes = [subprocess.Popen(
            [sys.executable, "-c", source.format(root=ROOT, db=str(self.db),
                                                 owner=owner)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for owner in owners]
        results = []
        for process in processes:
            out, err = process.communicate(timeout=120)
            results.append(subprocess.CompletedProcess(
                process.args, process.returncode, out, err))
        return results

    def test_four_processes_execute_each_task_exactly_once(self):
        total = 20
        self.store.add_tasks("p1", [
            {"task_id": f"t{index}", "kind": "status_report",
             "title": f"job {index}"} for index in range(total)
        ])

        workers = ["worker-a", "worker-b", "worker-c", "worker-d"]
        results = self._run_together(WORKER, workers)
        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr[-2000:])

        claims: list[str] = []
        for result in results:
            claims.extend(json.loads(result.stdout.strip().splitlines()[-1]))
        self.assertEqual(len(claims), len(set(claims)),
                         f"a task was claimed twice: {sorted(claims)}")
        self.assertEqual(sorted(claims), sorted(f"t{index}"
                                                for index in range(total)))

        tasks = self.store.list_tasks("p1")
        self.assertEqual({task["status"] for task in tasks}, {"completed"})
        self.assertEqual(sum(task["attempts"] for task in tasks), total)
        finished = [event for event in self.store.audit_events("p1")
                    if event["event_type"] == "task_finished"]
        self.assertEqual(len(finished), total)
        owners = {json.loads(event["payload_json"])["owner"] for event in finished}
        self.assertTrue(owners <= set(workers), owners)
        self.assertGreater(len(owners), 1, "no real parallelism: one owner did all")

    def test_a_crashed_worker_is_recovered_by_the_survivor(self):
        self.store.add_task("p1", "t1", "status_report", "job")

        crashed = self._run(CRASHER, db=str(self.db))
        self.assertEqual(crashed.returncode, 9, crashed.stderr[-2000:])
        self.assertEqual(self.store.get_task("p1", "t1")["status"], "in_progress")

        # Simulate the lease running out while the crashed process is gone.
        connection = sqlite3.connect(self.db)
        try:
            connection.execute("UPDATE brain_task_leases SET expires_at=0")
            connection.commit()
        finally:
            connection.close()

        recovered = self.store.recover_expired_leases("p1")
        self.assertEqual(recovered["requeued"], ["t1"], recovered)
        self.assertEqual(self.store.get_task("p1", "t1")["status"], "queued")

        ready = self.store.ready_tasks("p1")
        self.assertEqual([task["task_id"] for task in ready], ["t1"])
        claimed = self.store.claim_task("p1", "t1", "survivor", 60)
        finished = self.store.finish_task(
            "p1", "t1", "survivor", claimed["fencing_token"], "completed",
            result={"summary": "done"})
        self.assertEqual(finished["status"], "completed")

    def test_a_survivor_cannot_finish_a_lease_it_does_not_hold(self):
        self.store.add_task("p1", "t1", "status_report", "job")
        crashed = self._run(CRASHER, db=str(self.db))
        self.assertEqual(crashed.returncode, 9, crashed.stderr[-2000:])

        with self.assertRaises(LeaseError):
            self.store.finish_task("p1", "t1", "survivor", 1, "completed",
                                   result={"summary": "stolen"})
        self.assertEqual(self.store.get_task("p1", "t1")["status"], "in_progress")


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path

from core.brain.config import BrainConfig
from core.brain.orchestrator import BrainCore
from core.brain.role_workers import build_role_workers, create_brain_dispatcher


class RoleWorkersTests(unittest.TestCase):
    def test_build_role_workers_and_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = BrainConfig(
                root_dir=root,
                sqlite_path=root / "brain.sqlite3",
                providers=(),
            )
            core = BrainCore(config=cfg)
            workers = build_role_workers(core, use_model=False)
            self.assertEqual(set(workers.keys()), {"planner", "researcher", "coder", "verifier", "default"})

            disp = create_brain_dispatcher(
                brain=core,
                web_fetcher=lambda q: "evidence-ok",
                use_model=False,
            )
            rep = disp.run("Add offline fallback check", allow_web=True)
            self.assertEqual(rep.errors, {})
            self.assertEqual(len(rep.outputs), 4)
            self.assertIn("t3_impl", rep.outputs)


if __name__ == "__main__":
    unittest.main()

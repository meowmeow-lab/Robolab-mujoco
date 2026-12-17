"""Actual process restarts with persistent SQLite; no API calls or simulation."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPT = Path(__file__).with_name("pause_resume_compare.py")


def has_sqlite_saver():
    try:
        return importlib.util.find_spec("langgraph.checkpoint.sqlite") is not None
    except ModuleNotFoundError:
        return False


class ResumeGateTests(unittest.TestCase):
    def cli(self, root, *args, token=None):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--dir", str(root), *args],
            input=token + "\n" if token is not None else "", capture_output=True,
            encoding="utf8", timeout=30,
        )

    def successful(self, root, *args):
        proc = self.cli(root, *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def backend(self, backend):
        with TemporaryDirectory(prefix="robolab-review-") as root:
            first = self.successful(root, "pause", backend, "green", "blue")
            task, ticket = first.pop("task_id"), first.pop("approval_token")
            self.assertEqual(first["state"], "waiting")
            self.assertEqual(first["synthetic_dispatches"], 0)
            if backend == "langgraph":
                with sqlite3.connect(Path(root) / "graph.sqlite3") as conn:
                    found = conn.execute("SELECT count(*) FROM checkpoints WHERE thread_id=?", (task,)).fetchone()[0]
                self.assertGreater(found, 0)
            # The next command is a new process, not a resumed Python function.
            self.assertEqual(self.cli(root, "resume", task).returncode, 2)
            self.assertEqual(self.cli(root, "approve", task, token="wrong-token").returncode, 2)
            other = self.successful(root, "pause", backend, "yellow")
            self.assertEqual(self.cli(root, "approve", task, token=other["approval_token"]).returncode, 2)
            self.assertEqual(self.successful(root, "status", task)["synthetic_dispatches"], 0)
            self.assertEqual(self.successful(root, "status", other["task_id"])["state"], "waiting")
            # Two fresh processes try to claim the same exact approval; only one can.
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(self.cli, root, "approve", task, token=ticket) for _ in range(2)]
                approvals = [f.result() for f in futures]
            self.assertEqual(Counter(p.returncode for p in approvals), {0: 1, 2: 1})
            approved = self.successful(root, "status", task)
            self.assertEqual(approved["state"], "approved")
            self.assertEqual(approved["synthetic_dispatches"], 0)
            self.assertEqual(self.cli(root, "approve", task, token=ticket).returncode, 2)
            with sqlite3.connect(Path(root) / "gate.sqlite3") as conn:
                self.assertIsNone(conn.execute("SELECT token_digest FROM reviews WHERE id=?", (task,)).fetchone()[0])
            finished = self.successful(root, "resume", task)
            self.assertEqual(finished["state"], "finished")
            self.assertEqual(finished["synthetic_dispatches"], 1)
            self.assertEqual(finished["plan"], ["green", "blue"])
            self.assertEqual(self.successful(root, "resume", task), finished)
            self.assertEqual(self.successful(root, "status", other["task_id"])["synthetic_dispatches"], 0)

    def test_native_restart_gate(self):
        self.backend("native")

    @unittest.skipUnless(has_sqlite_saver(), "install langgraph-checkpoint-sqlite to run the graph test")
    def test_langgraph_restart_gate(self):
        self.backend("langgraph")


if __name__ == "__main__":
    unittest.main()

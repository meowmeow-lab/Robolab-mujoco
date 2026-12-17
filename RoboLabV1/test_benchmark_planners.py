"""Offline parity and boundary tests for RoboLab planner variants."""
import importlib.util
import unittest
from unittest.mock import patch

import benchmark_planners as b


class PlannerBenchmarkTest(unittest.TestCase):
    def test_native_contract(self):
        for seed in (3, 11, 19, 31):
            for case in b.cases(b.lab.Bench(seed).scene):
                with self.subTest(seed=seed, case=case.case_id):
                    with patch.object(b.lab, "ask", side_effect=AssertionError("unexpected network model")):
                        record = b.run_case(case, seed, "native")
                    self.assertTrue(record["passed"], record)

    def test_unknown_outcome_does_not_retry_or_verify(self):
        case = next(c for c in b.cases(b.lab.Bench(3).scene)
                    if c.case_id == "post_dispatch_no_retry")
        record = b.run_case(case, 3, "native")
        self.assertEqual(record["dispatches"], 1)
        self.assertEqual(record["executed"], ["blue"])
        self.assertEqual(record["verified"], [])
        self.assertEqual(record["outcome"], "needs_reconcile")

    @unittest.skipUnless(importlib.util.find_spec("langgraph"), "install optional LangGraph benchmark dependency")
    def test_langgraph_matches_native(self):
        with patch.object(b.lab, "ask", side_effect=AssertionError("unexpected network model")):
            report = b.compare([3, 11])
        self.assertEqual(report["summary"]["equivalent"], 20, [
            row for row in report["cases"] if not row["equivalent"]])
        for backend in b.BACKENDS:
            self.assertTrue(report["warmup_passed"][backend])


if __name__ == "__main__":
    unittest.main()

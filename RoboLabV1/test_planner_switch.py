"""Primary planner routing checks; all providers are local fakes."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import lab
import planner_runtime as planners
import web_server as web


class PlannerSwitchTests(unittest.TestCase):
    body = {"agent": True, "task": "请选择允许的方块，按用户偏好堆叠。"}

    def test_default_and_explicit_route_keep_confirmation(self):
        with patch.multiple(web, ARK=("mock", "dummy")), patch.object(planners, "graph_available", return_value=True):
            implicit = web.simulation_args("/run", self.body)
            explicit = web.simulation_args("/run", self.body | {"planner_backend": "langgraph"})
            native = web.simulation_args("/run", self.body | {"planner_backend": "native"})
            self.assertEqual(planners.select_backend(), ("langgraph", None))
        self.assertFalse(any(a.startswith("--planner-backend=") for a in implicit))
        self.assertEqual(explicit, implicit + ["--planner-backend=langgraph"])
        self.assertEqual(native, implicit + ["--planner-backend=native"])
        for args in (implicit, explicit, native):
            self.assertIn("--web-confirm", args)
            self.assertNotIn("--auto-simulation", args)

    def test_unknown_backend_rejected(self):
        with patch.multiple(web, ARK=("mock", "dummy")):
            with self.assertRaisesRegex(ValueError, "不支持的规划器"):
                web.simulation_args("/run", self.body | {"planner_backend": "unknown"})

    def test_missing_library_implicit_fallback_but_not_explicit(self):
        with patch.multiple(web, ARK=("mock", "dummy")), patch.object(planners, "graph_available", return_value=False):
            self.assertIn("--web-confirm", web.simulation_args("/run", self.body))
            self.assertEqual(planners.select_backend(), ("native", planners.GRAPH_UNAVAILABLE))
            with self.assertRaisesRegex(ValueError, "LangGraph 未安装"):
                web.simulation_args("/run", self.body | {"planner_backend": "langgraph"})

    def test_simple_web_needs_no_dependency_or_config(self):
        with patch.multiple(web, ARK=("", "")), patch.object(planners, "graph_available", side_effect=AssertionError):
            for backend in ("auto", "native", "langgraph"):
                args = web.simulation_args("/run", {"agent": True, "task": "底到顶 蓝绿", "planner_backend": backend})
                self.assertIn("--web-confirm", args)

    def run_cli(self, task, env, options=(), failure=None):
        def provider(_messages, _key, _model):
            if failure:
                raise failure
            return dict(tool_calls=[dict(id="local-stub", function=dict(
                name="submit", arguments=json.dumps(dict(order=["blue", "green"]))))])
        with TemporaryDirectory() as directory, patch.dict("os.environ", env, clear=True), patch("sys.argv", [
                "lab.py", "--ark", "--preview", "--jsonl", "--out", directory, "--command", task, *options,
        ]), patch.object(lab, "ask", side_effect=provider) as ask, patch.object(lab, "report"), redirect_stderr(io.StringIO()):
            code = lab.main()
            files = list(Path(directory).glob("*.jsonl"))
            self.assertEqual(len(files), 1)
            events = [json.loads(line) for line in files[0].read_text(encoding="utf8").splitlines()]
            self.assertNotIn("dispatch", [e["tool"] for e in events])
            return code, ask.call_count, events

    def test_cli_implicit_fallback_records_actual_and_reason(self):
        with patch.object(planners, "graph_available", return_value=False):
            code, calls, events = self.run_cli(self.body["task"], {"ARK_MODEL": "mock", "ARK_API_KEY": "dummy"})
        self.assertEqual((code, calls), (0, 1))
        self.assertEqual(events[0]["result"]["planner_backend"], "native")
        self.assertEqual(events[0]["result"]["planner_requested"], "auto")
        self.assertEqual(events[0]["result"]["planner_fallback"], planners.GRAPH_UNAVAILABLE)
        self.assertEqual(events[-1]["result"]["status"], "仅预览")

    @unittest.skipUnless(planners.graph_available(), "install requirements-planner-compare.txt to test actual LangGraph")
    def test_cli_implicit_default_calls_actual_graph_and_never_retries_on_model_error(self):
        code, calls, events = self.run_cli(self.body["task"], {"ARK_MODEL": "mock", "ARK_API_KEY": "dummy"})
        self.assertEqual((code, calls), (0, 1))
        self.assertEqual(events[0]["result"]["planner_backend"], "langgraph")
        self.assertIsNone(events[0]["result"]["planner_fallback"])
        code, calls, events = self.run_cli(self.body["task"], {"ARK_MODEL": "mock", "ARK_API_KEY": "dummy"},
                                          failure=RuntimeError("stub provider error"))
        self.assertEqual((code, calls), (1, 1))
        self.assertEqual(events[0]["result"]["planner_backend"], "langgraph")
        self.assertFalse(events[-1]["ok"])

    def test_cli_explicit_native_does_not_probe_graph(self):
        with patch.object(planners, "graph_available", side_effect=AssertionError):
            code, calls, events = self.run_cli(self.body["task"], {"ARK_MODEL": "mock", "ARK_API_KEY": "dummy"},
                                               options=("--planner-backend", "native"))
        self.assertEqual((code, calls), (0, 1))
        self.assertEqual(events[0]["result"]["planner_backend"], "native")
        self.assertIsNone(events[0]["result"]["planner_fallback"])

    def test_cli_simple_rules_need_no_credentials_or_graph(self):
        with patch.object(planners, "graph_available", side_effect=AssertionError):
            code, calls, events = self.run_cli("底到顶 蓝绿", {})
        self.assertEqual((code, calls), (0, 0))
        self.assertEqual(events[0]["result"]["planner_backend"], "local_rules")
        self.assertEqual(events[-1]["result"]["plan"], ["blue", "green"])


if __name__ == "__main__":
    unittest.main()

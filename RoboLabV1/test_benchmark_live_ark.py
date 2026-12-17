"""Synthetic HTTP coverage for the live runner; never contacts Ark."""
import contextlib
import io
import json
import os
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import benchmark_live_ark as live


def message(name, **arguments):
    return dict(content="", tool_calls=[dict(id="test_" + name, type="function",
        function=dict(name=name, arguments=json.dumps(arguments)))])


class SyntheticArk:
    def __init__(self):
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append((request, timeout))
        assert request.full_url == live.ARK_URL and request.method == "POST"
        data = json.loads(request.data)
        assert data["max_completion_tokens"] == live.MAX_COMPLETION_TOKENS
        assert {t["function"]["name"] for t in data["tools"]} == set(live.lab.TOOLS)
        msgs = data["messages"]
        command = msgs[1]["content"]
        if len(msgs) == 2:
            m = message("observe")
        else:
            previous = msgs[-2]["tool_calls"][0]["function"]["name"]
            if "不要堆叠" in command:
                m = message("decline", reason="只允许单塔堆叠")
            elif "最近" in command and previous == "observe":
                m = message("rank", exclude=[], direction="near", count=2)
            elif "最远" in command and previous == "observe":
                m = message("rank", exclude=[], direction="far", count=2)
            elif previous == "rank":
                m = message("submit", order=json.loads(msgs[-1]["content"]))
            else:
                m = message("submit", order=["blue", "green"])
        usage = dict(prompt_tokens=12, completion_tokens=3, total_tokens=15)
        if len(msgs) == 2:
            usage["prompt_tokens_details"] = {"cached_tokens": 2}
        return {"choices": [{"message": m}], "usage": usage}


class LiveBenchmarkTest(unittest.TestCase):
    def test_smoke_and_reporting(self):
        transport = SyntheticArk()
        probe = live.Probe("mock-key-never-persist", "mock-model-never-persist", 24, 3, transport)
        result = live.run_probe([3], probe, smoke=True)
        self.assertIsNone(result["aborted"])
        self.assertEqual(result["requests_attempted"], 10)
        self.assertEqual(result["complete_pair_count"], 2)
        self.assertEqual(result["same_outcome_and_plan"], 2)
        self.assertEqual([row["first"] for row in result["cases"]], ["native", "langgraph"])
        for backend in live.BACKENDS:
            s = result["summary"][backend]
            self.assertEqual(s["passed"], 2)
            self.assertEqual(s["protocol_passed"], 2)
            self.assertEqual(s["usage"]["total_tokens"], dict(reported=5, total=5, sum_reported=75))
            self.assertEqual(s["usage"]["cached_input_tokens"], dict(reported=2, total=5, sum_reported=4))
            self.assertEqual(s["usage"]["reasoning_tokens"], dict(reported=0, total=5, sum_reported=None))
        serialized = json.dumps(result)
        self.assertNotIn("mock-key-never-persist", serialized)
        self.assertNotIn("mock-model-never-persist", serialized)
        self.assertNotIn("只允许单塔堆叠", serialized)

    def test_fault_stops_both_without_retry(self):
        attempted = []
        def denied(request, _timeout):
            attempted.append(request)
            raise HTTPError(request.full_url, 403, "raw details not logged", {}, None)
        result = live.run_probe([3], live.Probe("mock", "mock", 24, 3, denied), smoke=True)
        self.assertEqual(len(attempted), 1)
        self.assertEqual(result["aborted"], "http_403")
        self.assertEqual(result["complete_pair_count"], 0)
        self.assertIsNone(result["cases"][0]["native"]["passed"])
        self.assertEqual(result["summary"]["native"]["usage"]["total_tokens"]["sum_reported"], None)
        self.assertNotIn("raw details", json.dumps(result))

    def test_cli_preflight_and_paid_gate(self):
        env = {"ARK_API_KEY": "test-key", "ARK_MODEL": "test-model"}
        buffer = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(live, "Path") as path_factory:
            write = path_factory.return_value.open
            write.return_value = contextlib.nullcontext(buffer)
            path = "report.json"
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as denied:
                live.main(["--smoke", "--output", str(path)])
            self.assertEqual(denied.exception.code, 2)
            write.assert_not_called()
            with patch.object(live, "default_transport", side_effect=AssertionError("network disabled")), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(live.main(["--preflight", "--smoke", "--output", str(path)]), 0)
            write.assert_not_called()
            with patch.object(live, "default_transport", SyntheticArk()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(live.main(["--allow-paid-api", "--smoke", "--output", str(path)]), 0)
            write.assert_called_once_with("x", encoding="utf-8")
            self.assertEqual(json.loads(buffer.getvalue())["complete_pair_count"], 2)

    def test_budget_reserve_and_environment_override(self):
        with self.assertRaises(ValueError):
            live.run_probe([3], live.Probe("mock", "mock", 23, 3, SyntheticArk()), smoke=True)
        with patch.dict(os.environ, {"ARK_API_KEY": "only-one"}, clear=True), patch.object(
                live, "read_config", side_effect=AssertionError("do not mix environments")):
            with self.assertRaises(ValueError):
                live.read_credentials()
        with patch.dict(os.environ, clear=True), patch.object(live.os, "name", "nt"), patch.object(
                live, "read_config", return_value=("saved-model", "saved-key")):
            self.assertEqual(live.read_credentials(), ("saved-key", "saved-model"))


if __name__ == "__main__":
    unittest.main()

"""Check both workbench variants route to the same guarded worker."""
import unittest
from unittest.mock import patch

import web_server as web


class PlannerSwitchTests(unittest.TestCase):
    def test_backend_opt_in_keeps_approval(self):
        body = {"agent": True, "task": "请选择允许的方块，按用户偏好堆叠。"}
        with patch.multiple(web, ARK=("mock", "dummy")), patch("importlib.util.find_spec", return_value=object()):
            default = web.simulation_args("/run", body)
            graph = web.simulation_args("/run", body | {"planner_backend": "langgraph"})
        self.assertEqual(graph, default + ["--planner-backend=langgraph"])
        self.assertIn("--web-confirm", graph)
        self.assertNotIn("--auto-simulation", graph)

    def test_unknown_backend_rejected(self):
        body = {"agent": True, "task": "按条件堆叠。", "planner_backend": "unknown"}
        with patch.multiple(web, ARK=("mock", "dummy")):
            with self.assertRaisesRegex(ValueError, "不支持的规划器"):
                web.simulation_args("/run", body)

    def test_missing_optional_library(self):
        body = {"agent": True, "task": "请选择允许的方块，按用户偏好堆叠。", "planner_backend": "langgraph"}
        with patch.multiple(web, ARK=("mock", "dummy")), patch("importlib.util.find_spec", return_value=None):
            with self.assertRaisesRegex(ValueError, "LangGraph 未安装"):
                web.simulation_args("/run", body)


if __name__ == "__main__":
    unittest.main()

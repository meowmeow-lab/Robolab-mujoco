"""Common RoboLab planning semantics; opt-in LangGraph changes scheduling only."""
from functools import lru_cache
import json
import time
from typing import TypedDict

MAX_TURNS = 6
BACKENDS = ("native", "langgraph")
GRAPH_UNAVAILABLE = "LangGraph 未安装或版本不兼容，请使用当前 Python 环境安装 requirements-planner-compare.txt"


def graph_available():
    try:
        from langgraph.graph import END, START, StateGraph
        from langgraph.runtime import Runtime
        from langsmith import tracing_context
    except ImportError:
        return False
    return True


def select_backend(requested="auto"):
    """Resolve before model/tool calls; never switch after a request has started."""
    if requested == "native":
        return "native", None
    if requested not in ("auto", "langgraph"):
        raise ValueError("不支持的规划器")
    if graph_available():
        return "langgraph", None
    if requested == "langgraph":
        raise ValueError(GRAPH_UNAVAILABLE)
    return "native", GRAPH_UNAVAILABLE


class PlannerSession:
    """A single planning invocation. No execution, retries outside the original policy, or persistence."""

    def __init__(self, run, provider, messages, expected, tools, check, refuse, parse_args):
        self.run, self.provider, self.messages = run, provider, messages
        self.expected, self.tools, self.check = expected, tools, check
        self.refuse, self.parse_args = refuse, parse_args
        self.retry_tool = None
        self.corrected = False
        self.turn = 0

    def request(self):
        self.check(self.turn < MAX_TURNS, "达到六轮调用上限")
        self.turn += 1
        start = time.perf_counter()
        msg = self.provider(self.messages)
        self.check(isinstance(msg, dict), "模型响应格式不正确")
        calls = msg.get("tool_calls") or []
        self.check(isinstance(calls, list) and len(calls) == 1,
                   "模型未返回单个工具调用，请使用支持 Function Calling 的模型")
        call = calls[0]
        self.check(isinstance(call, dict) and isinstance(call.get("function"), dict)
                   and isinstance(call.get("id"), str) and call["id"],
                   "模型工具调用缺少有效标识或函数")
        fn = call["function"]
        self.check(isinstance(fn.get("name"), str) and fn["name"] in self.tools,
                   "模型选择了不支持的工具")
        name = fn["name"]
        self.run.log("ark", {"turn": self.turn}, name, start)
        self.check(not self.retry_tool or name == self.retry_tool, "纠错时切换了工具，停止规划")
        self.response = msg, calls, call, fn, name, start

    def dispatch(self):
        run = self.run
        msg, calls, call, fn, name, start = self.response
        args, error = self.parse_args(name, fn.get("arguments"))
        if not error and name == "submit" and run.selection is not None and args["order"] != run.selection:
            # Only allow repair of a permutation, never a change of membership.
            if (isinstance(args["order"], list) and all(isinstance(v, str) for v in args["order"])
                    and sorted(args["order"]) == sorted(run.selection)):
                error = "顺序与 rank 结果不符。按底到顶提交 " + json.dumps(run.selection)
        if error:
            if self.corrected or self.turn == MAX_TURNS or name == "decline" or not isinstance(fn.get("arguments"), str):
                run.log("reject", {"tool": name}, error, start, False)
                raise self.refuse(error)
            self.retry_tool = name
            self.corrected = True
            run.log("repair", {"tool": name}, error, start, False)
            result = {"error": error, "retry": "仅根据错误修正当前工具参数，保留用户的所有条件，重新调用 " + name}
        else:
            if self.expected and name == "submit":
                self.check(args["order"] == self.expected, "计划与要求沿用的顺序不符，已停止")
            if name in ("rank", "submit") and run.scene is None:
                run.log("prerequisite", {"before": name}, "自动补充场景观察", start)
                run.call("observe", {})
            result = run.call(name, args)
            if self.retry_tool:
                run.log("repaired", {"tool": name}, "参数校验通过", start)
                self.retry_tool = None
        if run.plan:
            return "submitted"
        self.messages.extend([
            dict(role="assistant", content=msg.get("content") or "", tool_calls=calls),
            dict(role="tool", tool_call_id=call["id"], content=json.dumps(result)),
        ])
        self.check(self.turn < MAX_TURNS, "达到六轮调用上限")
        return "continue"


def run_native(session):
    while True:
        session.request()
        if session.dispatch() == "submitted":
            return


class GraphContext(TypedDict):
    session: PlannerSession


class Stage(TypedDict):
    route: str


@lru_cache(maxsize=1)
def langgraph_application():
    # Lazy import: native/legacy usage still does not require the LangGraph dependency.
    from langgraph.graph import END, START, StateGraph
    from langgraph.runtime import Runtime

    def request(_state: Stage, runtime: Runtime[GraphContext]):
        runtime.context["session"].request()
        return {"route": "called"}

    def dispatch(_state: Stage, runtime: Runtime[GraphContext]):
        return {"route": runtime.context["session"].dispatch()}

    graph = StateGraph(Stage, context_schema=GraphContext)
    graph.add_node("request_model", request)
    graph.add_node("validate_and_dispatch_tool", dispatch)
    graph.add_edge(START, "request_model")
    graph.add_edge("request_model", "validate_and_dispatch_tool")
    graph.add_conditional_edges(
        "validate_and_dispatch_tool",
        lambda state: state["route"],
        {"continue": "request_model", "submitted": END},
    )
    # No checkpointing or auto-retry: the app must preserve the native error semantics.
    return graph.compile()


def run_planner(session, backend):
    if backend == "native":
        return run_native(session)
    session.check(backend == "langgraph", "未知规划后端")
    try:
        app = langgraph_application()
        from langsmith import tracing_context
    except ImportError as exc:
        raise session.refuse("LangGraph 尚未安装或版本不兼容，请安装 langgraph>=1,<2") from exc
    # Do not send private task prompts/control context to third-party tracing.
    # Call limit is enforced by shared code; the graph cap is only a redundant stop.
    with tracing_context(enabled=False):
        app.invoke({"route": "start"}, config={"recursion_limit": 2 * MAX_TURNS + 4}, context={'session': session})

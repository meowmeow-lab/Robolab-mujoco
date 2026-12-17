"""Offline review/restart demonstration. Never calls a model or robot.

The approval ledger and synthetic-dispatch outbox are shared by both variants.
LangGraph additionally persists control position via its SQLite checkpointer.
"""
from contextlib import closing
from hashlib import sha256
import argparse
import json
from pathlib import Path
import re
import secrets
import sqlite3
from typing import TypedDict

BACKENDS = ("native", "langgraph")
COLORS = {"red", "green", "blue", "yellow"}


class GateError(ValueError):
    pass


def digest(token):
    return sha256(token.encode("utf8")).hexdigest()


class GateLedger:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.file = self.root / "gate.sqlite3"
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reviews(
                    id TEXT PRIMARY KEY, backend TEXT NOT NULL, plan TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('waiting','approved','finished')),
                    token_digest TEXT
                );
                CREATE TABLE IF NOT EXISTS fake_dispatch(
                    id TEXT PRIMARY KEY REFERENCES reviews(id), plan TEXT NOT NULL
                );
            """)

    def connect(self):
        db = sqlite3.connect(self.file, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def review(self, task_id):
        if not isinstance(task_id, str) or not re.fullmatch(r"[a-f0-9]{32}", task_id):
            raise GateError("无效的审查任务 ID")
        with closing(self.connect()) as db:
            row = db.execute("SELECT reviews.*, (SELECT count(*) FROM fake_dispatch f WHERE f.id=reviews.id) AS dispatched FROM reviews WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise GateError("找不到审查任务")
        return row

    def propose(self, backend, plan):
        if backend not in BACKENDS or not isinstance(plan, list) or not 1 <= len(plan) <= 4:
            raise GateError("需要有效后端与一到四个颜色")
        if any(not isinstance(c, str) or c not in COLORS for c in plan) or len(set(plan)) != len(plan):
            raise GateError("颜色不存在或重复")
        task_id, token = secrets.token_hex(16), secrets.token_urlsafe(24)
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO reviews VALUES(?, ?, ?, 'waiting', ?)",
                       (task_id, backend, json.dumps(plan), digest(token)))
        return task_id, token

    def approve(self, task_id, token):
        row = self.review(task_id)
        if row["state"] != "waiting":
            raise GateError("审批已经使用")
        if not isinstance(token, str) or len(token) > 128 or not secrets.compare_digest(row["token_digest"], digest(token)):
            raise GateError("审批凭证无效")
        with closing(self.connect()) as db, db:
            result = db.execute(
                "UPDATE reviews SET state='approved', token_digest=NULL WHERE id=? AND state='waiting' AND token_digest=?",
                (task_id, digest(token)),
            )
            if result.rowcount != 1:
                raise GateError("审批已经使用")

    def finish_synthetic(self, task_id, plan):
        # The marker and terminal state are in one transaction. This is not an
        # exactly-once claim for sending anything to an external controller.
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT plan,state FROM reviews WHERE id=?", (task_id,)).fetchone()
            if row is None or json.loads(row["plan"]) != plan:
                raise GateError("恢复计划与待审计划不一致")
            if row["state"] == "finished":
                return
            if row["state"] != "approved":
                raise GateError("未批准，禁止写入模拟下发")
            db.execute("INSERT INTO fake_dispatch VALUES (?,?)", (task_id, row["plan"]))
            db.execute("UPDATE reviews SET state='finished' WHERE id=?", (task_id,))

    def status(self, task_id):
        row = self.review(task_id)
        return {"task_id": task_id, "backend": row["backend"], "plan": json.loads(row["plan"]),
                "state": row["state"], "synthetic_dispatches": row["dispatched"]}


class ReviewState(TypedDict):
    task_id: str
    plan: list[str]
    phase: str


def graph_action(ledger, task_id, resume=False):
    try:
        from langgraph.graph import END, START, StateGraph
        from langgraph.types import Command, interrupt
        from langgraph.checkpoint.sqlite import SqliteSaver
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
        from langsmith import tracing_context
    except ImportError as exc:
        raise GateError("LangGraph 恢复演示需要 langgraph-checkpoint-sqlite") from exc

    def review(state):
        # interrupt() resumes by replaying this node: keep all prior work side-effect-free.
        reply = interrupt({"task_id": state["task_id"], "plan": state["plan"]})
        if reply != {"task_id": state["task_id"], "approve": True}:
            raise GateError("恢复审批与任务不符")
        return {"phase": "reviewed"}

    def finish(state):
        ledger.finish_synthetic(state["task_id"], state["plan"])
        return {"phase": "finished"}

    graph = StateGraph(ReviewState)
    graph.add_node("review", review)
    graph.add_node("synthetic_dispatch", finish)
    graph.add_edge(START, "review")
    graph.add_edge("review", "synthetic_dispatch")
    graph.add_edge("synthetic_dispatch", END)
    config = {"configurable": {"thread_id": task_id}}
    with closing(sqlite3.connect(ledger.root / "graph.sqlite3", check_same_thread=False)) as conn, tracing_context(enabled=False):
        # No arbitrary pickles and no tokens, messages, environment or model objects in graph state.
        app = graph.compile(checkpointer=SqliteSaver(conn, serde=JsonPlusSerializer(pickle_fallback=False)))
        checkpoint = app.get_state(config)
        if not checkpoint.values:
            result = app.invoke({"task_id": task_id, "plan": ledger.status(task_id)["plan"], "phase": "planned"}, config)
            if not result.get("__interrupt__"):
                raise GateError("未确认前没有成功进入审查暂停")
        if resume:
            app.invoke(Command(resume={"task_id": task_id, "approve": True}), config)
        else:
            checkpoint = app.get_state(config)
            if checkpoint.next != ("review",):
                raise GateError("未在预期审查节点暂停")


def propose(ledger, backend, plan):
    task_id, token = ledger.propose(backend, plan)
    if backend == "langgraph":
        graph_action(ledger, task_id)
    return {**ledger.status(task_id), "approval_token": token}


def resume(ledger, task_id):
    status = ledger.status(task_id)
    if status["state"] == "waiting":
        raise GateError("请先批准，尚未恢复模拟任务")
    if status["state"] == "finished":
        return status
    if status["backend"] == "langgraph":
        graph_action(ledger, task_id, resume=True)
    else:
        ledger.finish_synthetic(task_id, status["plan"])
    return ledger.status(task_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, required=True, help="local demo data directory")
    sub = parser.add_subparsers(dest="action", required=True)
    start = sub.add_parser("pause")
    start.add_argument("backend", choices=BACKENDS)
    start.add_argument("plan", nargs="+")
    for name in ("approve", "resume", "status"):
        sub.add_parser(name).add_argument("task_id")
    args = parser.parse_args()
    try:
        ledger = GateLedger(args.dir)
        if args.action == "pause":
            value = propose(ledger, args.backend, args.plan)
        elif args.action == "approve":
            # stdin keeps the one-use local ticket off the command line.
            ledger.approve(args.task_id, input().strip())
            value = ledger.status(args.task_id)
        elif args.action == "resume":
            value = resume(ledger, args.task_id)
        else:
            value = ledger.status(args.task_id)
        print(json.dumps(value, ensure_ascii=False))
    except (GateError, EOFError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()

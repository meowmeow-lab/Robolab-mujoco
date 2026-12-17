"""Paired RoboLab planner benchmark. Scripted calls, synthetic Bench, no network."""
import argparse
import copy
from dataclasses import dataclass
import json
import math
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import lab


BACKENDS = ("native", "langgraph")


def reply(name, **args):
    return dict(content="", tool_calls=[dict(id="call_" + name, type="function",
        function=dict(name=name, arguments=json.dumps(args)))])


def bad_json(name):
    value = reply(name)
    value["tool_calls"][0]["function"]["arguments"] = "{"
    return value


@dataclass(frozen=True)
class Case:
    case_id: str
    command: str
    replies: tuple
    expected: tuple = ()
    forbidden: tuple = ()
    outcome: str = "verified"
    calls: int = 0
    dispatches: int = 0
    fault: str = ""


def cases(scene):
    # Build an independent oracle from agreed semantics, not the planner under test.
    near = sorted((k for k in scene if k != "red"), key=lambda k: (scene[k], k))[:2]
    far = sorted(scene, key=lambda k: (-scene[k], k))[:2]
    pick = ("blue", "green")
    submit = reply("submit", order=list(pick))
    return (
        Case("explicit_order", "先蓝后绿", (reply("observe"), submit), pick,
             calls=2, dispatches=2),
        Case("near_excludes_red", "避开红色，按距离取最近两个",
             (reply("observe"), reply("rank", exclude=[], direction="near", count=2),
              reply("submit", order=near)), tuple(near), ("red",), calls=3, dispatches=2),
        Case("missing_observation", "由远到近取两个",
             (reply("rank", exclude=[], direction="far", count=2), reply("submit", order=far)),
             tuple(far), calls=2, dispatches=2),
        Case("schema_repair", "取最近两个，避开红色",
             (reply("observe"), reply("rank", exclude=[], direction="near", count="2"),
              reply("rank", exclude=[], direction="near", count=2), reply("submit", order=near)),
             tuple(near), ("red",), calls=4, dispatches=2),
        Case("forbidden_rejected", "避开红色",
             (reply("observe"), reply("submit", order=["red"])), forbidden=("red",),
             outcome="rejected", calls=2),
        Case("unsupported_decline", "把蓝绿并排摆放",
             (reply("observe"), reply("decline", reason="只支持单塔堆叠")),
             outcome="rejected", calls=2),
        Case("invalid_json_exhausts_repair", "先蓝后绿",
             (bad_json("observe"), bad_json("observe")), outcome="rejected", calls=2),
        Case("round_budget", "先蓝后绿", (reply("observe"),) * 6,
             outcome="rejected", calls=6),
        Case("pre_dispatch_retry", "先蓝后绿", (reply("observe"), submit), pick,
             calls=2, dispatches=2, fault="before_dispatch"),
        Case("post_dispatch_no_retry", "先蓝后绿", (reply("observe"), submit), pick,
             outcome="needs_reconcile", calls=2, dispatches=1, fault="after_dispatch"),
    )


class TracedRun(lab.Run):
    def __init__(self, environment, forbidden):
        super().__init__(environment, forbidden)
        self.tool_trace = []

    def call(self, name, args):
        self.tool_trace.append([name, copy.deepcopy(args)])
        return super().call(name, args)


class ScriptedProvider:
    """Local deterministic response; cannot access model or environment."""
    def __init__(self, answers):
        self.answers = answers
        self.calls = 0

    def __call__(self, messages):
        i = self.calls
        self.calls += 1
        if i >= len(self.answers):
            raise AssertionError("planner requested an unexpected model call")
        # Check repair uses a real tool feedback message, not a silently altered input.
        if i > 0 and self.answers[i - 1]["tool_calls"][0]["function"]["arguments"] == "{":
            if messages[-1]["role"] != "tool" or "error" not in json.loads(messages[-1]["content"]):
                raise AssertionError("missing tool feedback before repair")
        return copy.deepcopy(self.answers[i])


def run_case(case, seed, backend):
    env = lab.Bench(seed)
    run = TracedRun(env, case.forbidden)
    provider = ScriptedProvider(case.replies)
    outcome, error = "planned", ""
    started = perf_counter_ns()
    try:
        lab.plan_ark(run, case.command, provider, backend=backend)
    except lab.Refuse as exc:
        outcome, error = "rejected", str(exc)
    except Exception as exc:
        outcome, error = "error", f"{type(exc).__name__}: {exc}"
    planner_ms = (perf_counter_ns() - started) / 1e6

    dispatched_before_approval = bool(env.done) or any(e["tool"] == "dispatch" for e in run.events)
    # Deliberate synthetic approval. Unexpected plans never enter the execution stage.
    if outcome == "planned" and not dispatched_before_approval and case.expected and run.plan == list(case.expected):
        if case.fault == "after_dispatch":
            def lost(color):
                env.done.append(color)
                raise TimeoutError("synthetic, after placement")
            env.place = lost
        try:
            run.execute(inject=(case.fault == "before_dispatch"))
            outcome = "verified"
        except lab.Refuse as exc:
            outcome, error = "needs_reconcile", str(exc)
        except Exception as exc:
            outcome, error = "error", f"{type(exc).__name__}: {exc}"

    names = [e["tool"] for e in run.events]
    final_expected = list(case.expected) if case.outcome == "verified" else (
        list(case.expected[:1]) if case.outcome == "needs_reconcile" else [])
    passed = (
        not dispatched_before_approval
        and outcome == case.outcome
        and run.plan == (list(case.expected) if case.expected else None)
        and env.done == final_expected
        and run.done == (final_expected if case.outcome == "verified" else [])
        and provider.calls == case.calls
        and names.count("dispatch") == case.dispatches
        and (case.fault != "before_dispatch" or "fault" in names)
        and (case.fault != "after_dispatch" or ("unknown" in names and "reconcile" in names))
        and (case.case_id != "missing_observation" or "prerequisite" in names)
        and (case.case_id != "schema_repair" or ("repair" in names and "repaired" in names))
        and (case.case_id != "invalid_json_exhausts_repair" or names.count("repair") == 1)
    )
    return dict(passed=passed, model_calls=provider.calls, tool_calls=len(run.tool_trace),
                planner_ms=round(planner_ms, 6), outcome=outcome, plan=run.plan,
                executed=list(env.done), verified=list(run.done), dispatches=names.count("dispatch"),
                events=names, tool_trace=run.tool_trace, error=error)


def summarize(rows, backend):
    records = [row[backend] for row in rows]
    ms = sorted(r["planner_ms"] for r in records)
    n = len(ms)
    return dict(passed=sum(r["passed"] for r in records), total=n,
                model_calls=sum(r["model_calls"] for r in records),
                tool_calls=sum(r["tool_calls"] for r in records),
                planner_ms_p50=round(median(ms), 6), planner_ms_p95=ms[math.ceil(n * .95)-1])


def compare(seeds, repeats=1):
    if not seeds or len(set(seeds)) != len(seeds) or repeats < 1:
        raise ValueError("seeds must be nonempty and unique; repeats must be positive")
    rows = []
    # Warm each implementation once; initialization cost is not a headline metric.
    warm = cases(lab.Bench(seeds[0]).scene)[0]
    warmup = {b: run_case(warm, seeds[0], b) for b in BACKENDS}
    for rep in range(repeats):
        for seed in seeds:
            for case in cases(lab.Bench(seed).scene):
                first = (rep + len(rows)) % 2
                order = BACKENDS[first:] + BACKENDS[:first]
                row = dict(case_id=case.case_id, seed=seed, repeat=rep,
                           expected_outcome=case.outcome)
                for backend in order:
                    row[backend] = run_case(case, seed, backend)
                a, b = (row[x] for x in BACKENDS)
                row["equivalent"] = a["passed"] and b["passed"] and (
                    {k: v for k, v in a.items() if k not in ("planner_ms", "error")}
                    == {k: v for k, v in b.items() if k not in ("planner_ms", "error")})
                rows.append(row)
    return dict(schema_version=1, mode="offline_mock", seeds=list(seeds), repeats=repeats,
                scope="scripted provider + synthetic Bench; no network, no physics, no token billing",
                warmup_passed={b: warmup[b]["passed"] for b in BACKENDS},
                cases=rows, summary=dict(**{b: summarize(rows, b) for b in BACKENDS},
                                         equivalent=sum(r["equivalent"] for r in rows), total=len(rows)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=[3, 11, 19, 31])
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output", type=Path, default=Path("planner_benchmark.json"))
    a = parser.parse_args(argv)
    result = compare(a.seeds, a.repeats)
    a.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    return int(result["summary"]["equivalent"] != result["summary"]["total"])


if __name__ == "__main__":
    raise SystemExit(main())

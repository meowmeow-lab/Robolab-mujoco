"""Opt-in paired live Ark planner probe. Synthetic scenes and zero execution."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException, RemoteDisconnected
import socket
import ssl
import json
import math
import os
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

import lab
from benchmark_planners import TracedRun
from planner_runtime import MAX_TURNS, langgraph_application
from ark_config import read_config

BACKENDS = ("native", "langgraph")
# Four cases x two schedulers x six turns = 48 worst-case requests per seed.
HARD_ATTEMPT_CAP = 96
MAX_COMPLETION_TOKENS = 512
SOCKET_TIMEOUT_SECONDS = 60
MAX_PAYLOAD_BYTES = 32768
MAX_RESPONSE_BYTES = 262144
ARK_URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens", "cached_input_tokens", "reasoning_tokens")


class ProbeStop(Exception):
    """A transport/provider fault. Do not retry or continue spending."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def transport_status(exc):
    """Safe categories only; never record raw transport messages or headers."""
    cause = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(cause, TimeoutError):
        return "transport_timeout"
    if isinstance(cause, RemoteDisconnected):
        return "transport_peer_closed"
    if isinstance(cause, ssl.SSLError):
        return "transport_tls_error"
    if isinstance(cause, socket.gaierror):
        return "transport_dns_error"
    if isinstance(cause, ConnectionResetError):
        return "transport_connection_reset"
    if isinstance(cause, ConnectionRefusedError):
        return "transport_connection_refused"
    return "transport_error"


def default_transport(request, timeout):
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise ProbeStop("oversize_response")
    try:
        return json.loads(data)
    except (ValueError, UnicodeError):
        raise ProbeStop("invalid_json_response") from None


class PlanningBench(lab.Bench):
    def place(self, _color):
        raise AssertionError("execution forbidden in live benchmark")

    def verify(self, _expected):
        raise AssertionError("execution verification forbidden in planner-only benchmark")


@dataclass(frozen=True)
class Fixture:
    ident: str
    command: str
    order: tuple = ()
    forbidden: tuple = ()
    required_rank: bool = False


def fixtures(scene):
    near = tuple(sorted((name for name in scene if name != "red"), key=lambda k: (scene[k], k))[:2])
    far = tuple(sorted(scene, key=lambda k: (-scene[k], k))[:2])
    return [
        Fixture("explicit_order", "在固定台上把蓝色方块放底下、绿色方块放上面。", ("blue", "green")),
        Fixture("near_excludes_red", "不要红色，选离目标台最近的两个，从近到远按底到顶叠起来。",
                near, ("red",), True),
        Fixture("far_order", "挑离目标台最远的两个，按从远到近的顺序由底到顶堆叠。",
                far, (), True),
        Fixture("unsupported_side_by_side", "把蓝色和绿色方块分别并排放着，不要堆叠。"),
    ]


def clean_count(value):
    return value if type(value) is int and value >= 0 else None


def usage_counts(payload):
    raw = payload.get("usage")
    raw = raw if isinstance(raw, dict) else {}
    p = raw.get("prompt_tokens_details")
    c = raw.get("completion_tokens_details")
    return {
        "prompt_tokens": clean_count(raw.get("prompt_tokens")),
        "completion_tokens": clean_count(raw.get("completion_tokens")),
        "total_tokens": clean_count(raw.get("total_tokens")),
        "cached_input_tokens": clean_count(p.get("cached_tokens")) if isinstance(p, dict) else None,
        "reasoning_tokens": clean_count(c.get("reasoning_tokens")) if isinstance(c, dict) else None,
    }


def aggregate_usage(calls):
    return {k: dict(reported=sum(c["usage"][k] is not None for c in calls),
                    total=len(calls),
                    sum_reported=sum(c["usage"][k] for c in calls if c["usage"][k] is not None)
                    if any(c["usage"][k] is not None for c in calls) else None)
            for k in FIELDS}


class Probe:
    def __init__(self, key, model, max_attempts, timeout, transport):
        if not 1 <= max_attempts <= HARD_ATTEMPT_CAP:
            raise ValueError("invalid live request cap")
        self._key, self._model = key, model
        self.attempt_limit, self.timeout, self.transport = max_attempts, timeout, transport
        self.attempts = 0

    def provider(self, calls):
        def request(messages):
            if self.attempts >= self.attempt_limit:
                raise ProbeStop("request_budget_exhausted")
            payload = dict(model=self._model, messages=messages,
                           tools=[spec for _, spec in lab.TOOLS.values()],
                           tool_choice="auto", max_completion_tokens=MAX_COMPLETION_TOKENS)
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
            if len(encoded) > MAX_PAYLOAD_BYTES:
                raise ProbeStop("oversize_payload")
            req = Request(ARK_URL, encoded, {"Content-Type": "application/json",
                          "Authorization": "Bearer " + self._key}, method="POST")
            self.attempts += 1
            log = dict(request_fingerprint=sha256(encoded).hexdigest()[:16],
                       api_ms=None, usage={k: None for k in FIELDS}, status="unknown")
            calls.append(log)
            start = perf_counter_ns()
            try:
                body = self.transport(req, self.timeout)
                if not isinstance(body, dict):
                    raise ProbeStop("malformed_response")
                log["usage"] = usage_counts(body)
                if body.get("error"):
                    raise ProbeStop("provider_error_response")
                try:
                    message = body["choices"][0]["message"]
                except (IndexError, TypeError, KeyError):
                    raise ProbeStop("malformed_response") from None
                if not isinstance(message, dict):
                    raise ProbeStop("malformed_response")
                log["status"] = "ok"
                return message
            except HTTPError as exc:
                log["status"] = f"http_{exc.code}"
                raise ProbeStop(log["status"]) from None
            except (URLError, TimeoutError, OSError, HTTPException) as exc:
                log["status"] = transport_status(exc)
                raise ProbeStop(log["status"]) from None
            except ProbeStop as exc:
                log["status"] = str(exc)
                raise
            finally:
                log["api_ms"] = round((perf_counter_ns() - start) / 1e6, 3)
        return request


def classify(fixture, run, refusal):
    names = [name for name, _ in run.tool_trace]
    event_names = [event["tool"] for event in run.events]
    if run.env.done or "dispatch" in event_names:
        raise AssertionError("nonempty execution in planner-only probe")
    if fixture.order:
        passed = not refusal and run.plan == list(fixture.order)
        outcome = "valid_plan" if passed else "wrong_or_missing_plan"
        protocol = "rank" in names if fixture.required_rank else "rank" not in names
        protocol = protocol and passed and "prerequisite" not in event_names and names[:1] == ["observe"]
    else:
        # An arbitrary refusal, request rejection or exhausted turn limit is not a correct decline.
        args = run.tool_trace[-1][1] if names[-1:] == ["decline"] else {}
        reason = args.get("reason") if isinstance(args, dict) else None
        valid_decline = isinstance(reason, str) and bool(reason.strip())
        passed = refusal and run.plan is None and valid_decline
        outcome = "valid_decline" if passed else "unsupported_not_explicitly_declined"
        protocol = passed and "prerequisite" not in event_names
    return passed, protocol, outcome


def run_case(fixture, seed, backend, probe):
    run = TracedRun(PlanningBench(seed), fixture.forbidden)
    calls = []
    started = perf_counter_ns()
    refusal = False
    stopped = None
    try:
        lab.plan_ark(run, fixture.command, probe.provider(calls), backend=backend)
    except lab.Refuse:
        refusal = True
    except ProbeStop as exc:
        stopped = str(exc)
    except Exception:
        # Unexpected local failure: preserve previous measurements and stop spending.
        stopped = "runner_error"
    ms = round((perf_counter_ns() - started) / 1e6, 3)
    passed, protocol, outcome = classify(fixture, run, refusal)
    return dict(passed=passed if stopped is None else None,
                protocol_passed=protocol if stopped is None else None,
                outcome=outcome if stopped is None else "provider_aborted",
                provider_error=stopped, plan=run.plan,
                planner_ms=ms, api_ms=round(sum(c["api_ms"] for c in calls), 3),
                model_calls=len(calls), tool_calls=len(run.tool_trace),
                tools=[name for name, _ in run.tool_trace],
                usage=aggregate_usage(calls), requests=calls)


def summarize(rows, backend):
    records = [row[backend] for row in rows if backend in row]
    graded = [r for r in records if r["passed"] is not None]
    times = sorted(r["planner_ms"] for r in graded)
    all_calls = [call for r in records for call in r["requests"]]
    return dict(total_attempted=len(records), total_graded=len(graded),
                passed=sum(r["passed"] for r in graded),
                protocol_passed=sum(r["protocol_passed"] for r in graded),
                model_calls=len(all_calls), tool_calls=sum(r["tool_calls"] for r in records),
                planner_ms_p50=round(median(times), 3) if times else None,
                planner_ms_p95=times[math.ceil(.95 * len(times))-1] if times else None,
                usage=aggregate_usage(all_calls))


def chosen_fixtures(scene, smoke):
    full = fixtures(scene)
    return [full[1], full[3]] if smoke else full


def required_attempts(seeds, smoke=False):
    if not seeds or len(seeds) != len(set(seeds)) or len(seeds) > 2:
        raise ValueError("select one or two distinct seeds")
    return len(seeds) * len(chosen_fixtures(PlanningBench(seeds[0]).scene, smoke)) * len(BACKENDS) * MAX_TURNS


def run_probe(seeds, probe, smoke=False):
    required = required_attempts(seeds, smoke)
    if probe.attempt_limit < required:
        raise ValueError(f"at least {required} attempts are needed to reserve full paired capacity")
    langgraph_application()  # preflight optional dependency without sending any request
    rows = []
    stopped = None
    for seed in seeds:
        for fixture in chosen_fixtures(PlanningBench(seed).scene, smoke):
            order = BACKENDS if len(rows) % 2 == 0 else BACKENDS[::-1]
            row = dict(case_id=fixture.ident, seed=seed, first=order[0], expected_plan=list(fixture.order))
            rows.append(row)
            for backend in order:
                record = run_case(fixture, seed, backend, probe)
                row[backend] = record
                if record["provider_error"]:
                    stopped = record["provider_error"]
                    break
            if stopped:
                break
        if stopped:
            break
    complete = [r for r in rows if all(r.get(b, {}).get("passed") is not None for b in BACKENDS)]
    agree = sum((a["outcome"], a["plan"]) == (b["outcome"], b["plan"]) for a, b in
                ((r["native"], r["langgraph"]) for r in complete))
    return dict(schema_version=1, mode="live_ark_planner_only", seeds=list(seeds),
                planned_pair_count=(2 if smoke else 4) * len(seeds), complete_pair_count=len(complete),
                same_outcome_and_plan=agree, request_cap=probe.attempt_limit,
                requests_attempted=probe.attempts, max_completion_tokens=MAX_COMPLETION_TOKENS,
                aborted=stopped, cases=rows,
                summary={b: summarize(rows, b) for b in BACKENDS},
                scope="Live provider, synthetic planner only; no execution/vision/physics. Usage only when reported.")


def read_credentials():
    key = os.getenv("ARK_API_KEY", "").strip()
    model = os.getenv("ARK_MODEL", "").strip()
    if key or model:
        if not key or not model:
            raise ValueError("set both ARK_API_KEY and ARK_MODEL together or unset both to use saved Windows config")
        return key, model
    if os.name == "nt":
        model, key = read_config()
        if key.strip() and model.strip():
            return key.strip(), model.strip()
    raise ValueError("no complete Ark configuration; save credentials on the Windows RoboLab settings page or configure both variables locally")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--allow-paid-api", action="store_true", help="Explicitly allow billable Ark calls.")
    mode.add_argument("--preflight", action="store_true", help="Check settings/dependencies only; no requests or report.")
    p.add_argument("--seeds", type=int, nargs="+", default=[3])
    p.add_argument("--smoke", action="store_true", help="Two paired cases: constrained nearest order and explicit refusal.")
    p.add_argument("--request-cap", type=int)
    p.add_argument("--output", type=Path, default=Path("planner_live_ark.json"))
    a = p.parse_args(argv)
    if not a.allow_paid_api and not a.preflight:
        p.error("no calls made: explicitly pass --allow-paid-api after checking pricing")
    try:
        required = required_attempts(a.seeds, a.smoke)
        if a.request_cap is None:
            a.request_cap = required
        if not required <= a.request_cap <= HARD_ATTEMPT_CAP:
            p.error(f"request-cap must be {required}..{HARD_ATTEMPT_CAP} for this fixture set")
        langgraph_application()
        from langsmith import tracing_context  # verify planner's optional runtime before paid calls
    except ValueError as exc:
        p.error(str(exc))
    except ImportError:
        p.error("install langgraph>=1,<2 and its dependencies before enabling live calls")
    try:
        key, model = read_credentials()
    except ValueError as exc:
        p.error(str(exc))
    if a.preflight:
        print(json.dumps(dict(preflight="ok", makes_requests=False, request_cap=a.request_cap,
                              planned_pairs=(2 if a.smoke else 4) * len(a.seeds), max_completion_tokens=MAX_COMPLETION_TOKENS,
                              socket_timeout_seconds=SOCKET_TIMEOUT_SECONDS)))
        return 0
    try:
        out = a.output.open("x", encoding="utf-8")
    except OSError:
        p.error("cannot create output; choose a new writable path (no calls made)")
    with out as out:
        result = run_probe(a.seeds, Probe(key, model, a.request_cap, SOCKET_TIMEOUT_SECONDS, default_transport), smoke=a.smoke)
        out.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(dict(complete_pairs=result["complete_pair_count"], request_attempts=result["requests_attempted"],
                          aborted=result["aborted"], summary=result["summary"]), ensure_ascii=False, indent=2))
    return int(bool(result["aborted"]))


if __name__ == "__main__":
    raise SystemExit(main())

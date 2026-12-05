"""Prospective advisory-display replication with process-isolated case blocks.

No credentials or requests at import/prepare/audit. Every assigned block and
response survives infrastructure stops. Prior source and outcomes stay frozen.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import hashlib
import itertools
import json
import multiprocessing
import os
from pathlib import Path
import platform
import random
import re
import threading
import time
import urllib.error
import urllib.request

from compat import factorial, base, allocation, artifact, HERE, ROOT
from hiergoal.study_api import NoRedirect

PROTOCOL = json.loads((HERE / "protocol.json").read_text())
LIMITS = {k: PROTOCOL["api"][k] for k in (
    "endpoint", "model", "reasoning", "max_output_tokens", "max_request_bytes", "request_timeout_seconds")}
MAX_REQUESTS = PROTOCOL["api"]["physical_requests_max"]
MAX_CALLS = PROTOCOL["trajectory"]["logical_calls_max"]
TOKEN_STOP = PROTOCOL["trajectory"]["observed_token_stop"]
WORKERS = PROTOCOL["api"]["concurrency"]
MIN_INTERVAL = PROTOCOL["api"]["min_request_interval_seconds"]
CASE_MAX_REQUESTS = 29
ARMS = ("F", "full_off", "scoped_off")
DOMAINS = {"allocation": allocation, "artifact": artifact}
canonical, digest, write_json = base.canonical, base.digest, base.write_json
APIError, Halt = base.base.APIError, base.Halt


class IncompleteResponse(Exception):
    """Observed incomplete generation is a local model failure, not a global API outage."""


COMMON, PLAN = factorial.COMMON, factorial.PLAN
ACT = """Return exactly {\"actions\": [one to twelve physical action strings], \"notes\": \"optional text up to 500 characters\"}.
Any action from physical_actions may be proposed. suggested_actions is advice, NOT a restriction on which actions
you may submit. It may show all actions or actions supporting the current first-unsatisfied stage. Use your own judgment.
There is no hierarchical execution gate in this study: every listed physical action may be submitted, and only
the common physical validation, information boundaries, and resource limits determine whether it executes.
All actual physical outcomes are reported faithfully. Do not assume that a proposed operation executed.
Stages and their suggested supporting actions are recomputed after every executed operation.
Batches stop at physical rejection, authoritative notice, terminal state, operation budget, or a new-information boundary.
An assignment or edit depending on facts first revealed in the same batch must wait for a new response.
Discarded suffixes are recorded and do not execute. Read current facts, last_events, and remaining resources.
The external goal structure is fixed. Do not submit revisions or change stages. No free retry is provided."""
HEADER_FIELDS = ("x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
                 "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens")


def case_specs():
    condition_rng, seed_rng = random.Random(202612050601), random.Random(202612050602)
    specs = [{"domain": "allocation", "seed": seed_rng.randrange(100000000, 200000000),
              "condition": condition_rng.choice(("stable", "change")), "sampling_group": "primary"}
             for _ in range(128)]
    artifact_rng = random.Random(202612050603)
    seeds = [artifact_rng.randrange(200000000, 300000000) for _ in range(32)]
    profiles = list(itertools.product(("modern", "legacy"), ("decimal_dot", "decimal_comma"),
                                      ("iso", "dmy", "mdy"), ("latest_active", "sum_active", "first_active")))
    artifact_rng.shuffle(profiles)
    for index, (seed, profile) in enumerate(zip(seeds, profiles[:32])):
        specs.append({"domain": "artifact", "seed": seed, "condition": "stable" if index % 2 == 0 else "change",
                      "schema": profile[0], "money": profile[1], "dates": profile[2], "policy": profile[3],
                      "sampling_group": "descriptive"})
    for index, spec in enumerate(specs):
        spec["replication_index"] = index
    return specs


def all_cases():
    cases = []
    for spec in case_specs():
        if spec["domain"] == "allocation":
            case = allocation._case(spec["seed"], "A", condition=spec["condition"])
        else:
            case = artifact._case(spec["seed"], "A", spec["condition"], spec["schema"],
                                  spec["money"], spec["dates"], spec["policy"])
        case.update(phase="R", sampling_group=spec["sampling_group"], replication_index=spec["replication_index"])
        case["id"] += f"-r{spec['replication_index']:03d}"
        cases.append(case)
    return cases


def scheduled_indices():
    result = list(range(160))
    random.Random(202612050604).shuffle(result)
    return result


def case_orders():
    indices = list(range(160))
    random.Random(202612050605).shuffle(indices)
    permutations = list(itertools.permutations(ARMS))
    orders = [None] * 160
    for position, index in enumerate(indices):
        orders[index] = permutations[position % len(permutations)]
    return orders


def adapter(domain, arm):
    if arm not in ARMS:
        raise ValueError("Unassigned arm")
    return factorial.Adapter(DOMAINS[domain], display="scoped" if arm == "scoped_off" else "full", gate=False)


def body(role, payload, domain, concrete=False):
    if concrete or role not in ("plan", "act"):
        raise ValueError("Only fixed-plan advisory study roles are assigned")
    instructions = (COMMON + "\n" + DOMAINS[domain].COMMON_INSTRUCTIONS + "\n" +
                    factorial.DOMAIN_CLARIFICATIONS[domain] + "\n" + (PLAN if role == "plan" else ACT))
    return {"model": LIMITS["model"], "store": False, "reasoning": {"effort": "low"},
            "max_output_tokens": LIMITS["max_output_tokens"], "instructions": instructions,
            "input": "Task JSON:\n" + canonical(payload), "text": {"format": {"type": "json_object"}}}


@contextmanager
def runtime():
    changes = {"body": body, "MAX_REQUESTS": CASE_MAX_REQUESTS, "LIMITS": LIMITS,
               "MAX_CALLS": MAX_CALLS, "TOKEN_STOP": TOKEN_STOP}
    old = {key: getattr(base, key) for key in changes}
    try:
        for key, value in changes.items():
            setattr(base, key, value)
        yield
    finally:
        for key, value in old.items():
            setattr(base, key, value)


def manifest():
    paths = sorted(p for p in HERE.iterdir() if p.suffix in (".py", ".json", ".md"))
    paths.append(ROOT / ".github/workflows/goal-progression-replication-v01.yml")
    return {"protocol": PROTOCOL, "case_specs": case_specs(), "cases": all_cases(), "arms": list(ARMS),
            "case_orders": [list(x) for x in case_orders()], "scheduled_indices": scheduled_indices(),
            "limits": LIMITS, "max_requests": MAX_REQUESTS, "max_case_requests": CASE_MAX_REQUESTS,
            "instructions": {"common": COMMON, "plan": PLAN, "act": ACT,
                             "domain_clarifications": factorial.DOMAIN_CLARIFICATIONS,
                             "domains": {name: module.COMMON_INSTRUCTIONS for name, module in DOMAINS.items()}},
            "frozen_factorial_manifest": factorial.manifest(),
            "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}


def rows_for(case):
    rows = [base.make_row(case, arm) for arm in ARMS]
    for row in rows:
        row.update(sampling_group=case["sampling_group"], replication_index=case["replication_index"],
                   incomplete_model_responses=0)
    return rows


def pacing_interval(rpm, tpm, max_input):
    """Predeclared conservative pacing heuristic, not a quota guarantee."""
    values = [MIN_INTERVAL]
    if rpm:
        values.append(60 / (.8 * rpm))
    if tpm and max_input:
        values.append(60 * (1.25 * max_input + LIMITS["max_output_tokens"]) / (.8 * tpm))
    return max(values)


class Coordinator:
    """Shared process-safe reservation, pacing, model identity and stop state."""
    def __init__(self, state=None, ids=None, lock=None, event=None, *, paced=False, cap=MAX_REQUESTS):
        self.state = state if state is not None else {}
        self.ids = ids if ids is not None else {}
        self.lock = lock if lock is not None else threading.RLock()
        self.event = event if event is not None else threading.Event()
        self.paced, self.cap = paced, cap
        with self.lock:
            if "requests" not in self.state:
                self.state.update(requests=0, responses=0, stop_reason="", model="", next_start=0.0, last_start=0.0,
                                  minimum_rpm=0, minimum_tpm=0, max_observed_input_tokens=0,
                                  current_interval=MIN_INTERVAL)

    def snapshot(self):
        with self.lock:
            return {key: value for key, value in dict(self.state).items() if key not in ("next_start", "last_start")}

    def fail(self, reason):
        with self.lock:
            if not self.state["stop_reason"]:
                self.state["stop_reason"] = str(reason)
            self.event.set()

    def reserve(self, label):
        while True:
            with self.lock:
                if self.event.is_set():
                    return {"denied": self.state["stop_reason"] or "global_stop"}
                if self.state["requests"] >= self.cap:
                    self.state["stop_reason"] = "request_safety_limit"
                    self.event.set()
                    return {"denied": "request_safety_limit"}
                now = time.monotonic()
                remaining = self.state["next_start"] - now if self.paced else 0
                if remaining <= 0:
                    self.state["requests"] += 1
                    self.state["last_start"] = now
                    self.state["next_start"] = now + self.state["current_interval"]
                    return {"global_number": self.state["requests"],
                            "pacing": {key: self.state[key] for key in
                                       ("minimum_rpm", "minimum_tpm", "max_observed_input_tokens", "current_interval")}}
            self.event.wait(min(.25, remaining))

    def observe(self, record):
        with self.lock:
            self.state["responses"] += 1
            model, response_id = record["model"], record["response_id"]
            reason = ("cross_worker_model_changed" if self.state["model"] and model != self.state["model"] else
                      "duplicate_response_id" if response_id in self.ids else None)
            if not self.state["model"]:
                self.state["model"] = model
            self.ids[response_id] = True
            self._limits(record.get("rate_limit_headers", {}), record.get("input_tokens", 0))
            if reason:
                if not self.state["stop_reason"]:
                    self.state["stop_reason"] = reason
                self.event.set()
            return reason

    def observe_error(self, evidence):
        with self.lock:
            self._limits(evidence.get("rate_limit_headers", {}), evidence.get("input_tokens", 0))

    def _limits(self, headers, input_tokens):
        for key, field in (("minimum_rpm", "x-ratelimit-limit-requests"),
                           ("minimum_tpm", "x-ratelimit-limit-tokens")):
            value = headers.get(field)
            if type(value) is int and value > 0:
                self.state[key] = min(self.state[key], value) if self.state[key] else value
        self.state["max_observed_input_tokens"] = max(self.state["max_observed_input_tokens"], input_tokens)
        self.state["current_interval"] = pacing_interval(self.state["minimum_rpm"], self.state["minimum_tpm"],
                                                        self.state["max_observed_input_tokens"])
        if self.paced:
            self.state["next_start"] = max(self.state["next_start"], self.state["last_start"] + self.state["current_interval"])


class HeaderOpener:
    """Preserve the frozen no-redirect transport and record numeric limit fields."""
    def __init__(self, delegate=None):
        self.delegate = delegate or urllib.request.build_opener(NoRedirect())
        self.last = {}

    def capture(self, headers):
        self.last = {}
        headers = headers or {}
        for key in HEADER_FIELDS:
            value = headers.get(key)
            if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value):
                self.last[key] = int(value)

    def open(self, request, timeout):
        self.last = {}
        try:
            result = self.delegate.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            self.capture(exc.headers)
            raise
        self.capture(result.headers)
        return result


def live_backend():
    opener = HeaderOpener()
    transport = base.base.Responses(approved=True, limits=LIMITS, opener=opener)

    def backend(request):
        try:
            record = transport(request)
        except APIError as exc:
            raise APIError(str(exc), evidence={**exc.evidence, "rate_limit_headers": dict(opener.last)}) from None
        return {**record, "rate_limit_headers": dict(opener.last)}
    return backend


class Ledger(base.Ledger):
    def __init__(self, backend, emit, coordinator):
        super().__init__(backend, emit)
        self.coordinator = coordinator

    def call(self, row, role, payload, *, concrete=False):
        if self.requests >= CASE_MAX_REQUESTS:
            self.coordinator.fail("case_request_safety_limit")
            raise Halt("case_request_safety_limit")
        request = body(role, payload, row["domain"], concrete)
        if len(canonical(request).encode()) > LIMITS["max_request_bytes"]:
            self.coordinator.fail("request_byte_limit")
            raise Halt("request_byte_limit")
        permit = self.coordinator.reserve(row["label"])
        if "denied" in permit:
            self.emit({"kind": "request_not_started", "label": row["label"], "reason": permit["denied"]})
            raise Halt("global_stop:" + permit["denied"])
        self.requests += 1
        row["calls"] += 1
        self.emit({"kind": "request", "number": self.requests, "label": row["label"],
                   "role": role, "body": request, **permit})
        try:
            record = self.backend(request)
        except APIError as exc:
            known = exc.evidence.get("usage_known", False)
            self.unknown += int(not known)
            row["unknown_usage_requests"] += int(not known)
            i, o = exc.evidence.get("input_tokens", 0), exc.evidence.get("output_tokens", 0)
            self.input_tokens += i
            self.output_tokens += o
            row["tokens"] += i + o
            self.coordinator.observe_error(exc.evidence)
            self.coordinator.fail("api_error")
            self.emit({"kind": "error", "number": self.requests, "label": row["label"], "evidence": exc.evidence})
            raise Halt("api_error") from None
        self.responses += 1
        self.input_tokens += record["input_tokens"]
        self.output_tokens += record["output_tokens"]
        row["tokens"] += record["input_tokens"] + record["output_tokens"]
        self.emit({"kind": "response", "number": self.requests, "label": row["label"], "record": record})
        reason = self.coordinator.observe(record)
        if reason:
            self.emit({"kind": "global_response_reject", "reason": reason, "number": self.requests, "label": row["label"]})
            raise Halt(reason)
        if record["status"] != "completed":
            row["incomplete_model_responses"] = row.get("incomplete_model_responses", 0) + 1
            self.last_incomplete_row = copy.deepcopy(row)
            self.emit({"kind": "incomplete_model_response", "number": self.requests, "label": row["label"],
                       "policy": "terminal local FAIL; preserve usage; no repair or resampling"})
            raise IncompleteResponse("incomplete_model_response")
        value, mode = base.base.parse_reply(record["text"])
        row["format_errors"] += int(mode == "invalid")
        row["duplicate_recoveries"] += int(mode == "identical_duplicate")
        self.emit({"kind": "parse", "number": self.requests, "label": row["label"], "mode": mode})
        return value, mode


def run_case(case, backend, emit, coordinator=None, origin="SCRIPTED_TEST_ONLY"):
    coordinator = coordinator or Coordinator(cap=CASE_MAX_REQUESTS)
    rows = rows_for(case)
    table = {row["arm"]: row for row in rows}
    order = case_orders()[case["replication_index"]]
    emit({"kind": "begin", "origin": origin, "case": case["id"],
          "assigned_rows": copy.deepcopy(rows), "arm_order": list(order), "max_requests": CASE_MAX_REQUESTS})
    ledger, stop = Ledger(backend, emit, coordinator), "complete"
    with runtime():
        try:
            planning = adapter(case["domain"], "full_off")
            try:
                plan, shared, error = base.generate_plan(planning, case, ledger, emit, call_limit=MAX_CALLS)
            except IncompleteResponse:
                plan, shared, error = None, ledger.last_incomplete_row, None
                shared.update(status="FAIL", reason="incomplete_model_response")
                emit({"kind": "shared_plan", "label": shared["label"], "plan": None, "concrete_required": False,
                      "parse_mode": "incomplete_model_response", "row": copy.deepcopy(shared)})
            for arm in ARMS[1:]:
                row = table[arm]
                base.transfer_plan_cost(row, shared)
                row["incomplete_model_responses"] = shared.get("incomplete_model_responses", 0)
                row["initial_plan"] = copy.deepcopy(plan)
                if error:
                    row.update(status="UNCERTAIN" if shared["calls"] else "NOT_RUN", reason=str(error))
                elif plan is None:
                    row.update(status="FAIL", reason=shared["reason"])
                    base.end_row(planning, case, planning.initial(case), None, row, emit)
            if error:
                raise error
            for arm in order:
                row = table[arm]
                if row["status"] == "FAIL":
                    continue
                module = adapter(case["domain"], arm)
                state, arm_plan = module.initial(case), None if arm == "F" else copy.deepcopy(plan)
                try:
                    base.execute(module, case, arm, state, arm_plan, row, ledger, emit, call_limit=MAX_CALLS)
                except IncompleteResponse:
                    row.update(status="FAIL", reason="incomplete_model_response")
                    base.end_row(module, case, state, arm_plan, row, emit)
        except Halt as exc:
            stop = str(exc)
    for row in rows:
        if row["status"] == "NOT_RUN":
            row["reason"] = stop
    result = {"origin": origin, "case": case["id"], "replication_index": case["replication_index"],
              "stop": stop, "schedule_completed": stop == "complete", "rows": rows,
              "api_requests_started": ledger.requests, "api_responses_observed": ledger.responses,
              "input_tokens": ledger.input_tokens, "output_tokens": ledger.output_tokens,
              "observed_tokens": ledger.tokens, "unknown_usage_requests": ledger.unknown}
    emit({"kind": "summary", "result": result})
    return result


def worker(case, output, coordinator):
    """One process owns each case journal and its immutable response sequence."""
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    with (out / "journal.jsonl").open("x", encoding="utf-8") as stream:
        def emit(event):
            stream.write(canonical({**event, "recorded_at_utc": datetime.now(timezone.utc).isoformat()}) + "\n")
            stream.flush()
        try:
            result = run_case(case, live_backend(), emit, coordinator, origin="LIVE_OPENAI")
        except Exception as exc:
            coordinator.fail("unhandled_runner_error")
            emit({"kind": "runner_error", "exception_type": type(exc).__name__,
                  "reason": "unhandled_runner_error; inspect retained evidence without retry"})
            result = recover_partial(case, out, reason="unhandled_runner_error")
    write_json(out / "summary.json", result)
    base.save_artifacts(out)
    return {"case": case["id"], "replication_index": case["replication_index"],
            "stop": result["stop"], "api_requests_started": result["api_requests_started"]}


def recover_partial(case, out, *, reason="incomplete_case_evidence"):
    events = read_events(out / "journal.jsonl", allow_partial=True)
    rows = rows_for(case)
    table = {r["label"]: r for r in rows}
    shared = next((e for e in reversed(events) if e.get("kind") == "shared_plan"), None)
    if shared:
        for row in rows:
            if row["arm"] != "F":
                base.transfer_plan_cost(row, shared["row"])
                row["initial_plan"] = shared["plan"]
    ended = set()
    for event in events:
        if event.get("kind") == "case_end":
            table[event["row"]["label"]].update(event["row"])
            ended.add(event["row"]["label"])
    requests = [e for e in events if e.get("kind") == "request"]
    records = [e["record"] for e in events if e.get("kind") == "response"]
    errors = [e["evidence"] for e in events if e.get("kind") == "error"]
    for row in rows:
        if row["label"] in ended:
            continue
        own_requests = [e for e in requests if e["label"] == row["label"]]
        own_records = [e["record"] for e in events if e.get("kind") == "response" and e["label"] == row["label"]]
        own_errors = [e["evidence"] for e in events if e.get("kind") == "error" and e["label"] == row["label"]]
        row["calls"] += len(own_requests)
        row["tokens"] += sum(r.get("input_tokens", 0) + r.get("output_tokens", 0) for r in own_records + own_errors)
        row["unknown_usage_requests"] += max(0, len(own_requests) - len(own_records) -
                                              sum(bool(e.get("usage_known")) for e in own_errors))
        row.update(status="UNCERTAIN" if row["calls"] else "NOT_RUN", reason=reason)
    # A plan request interrupted before shared_plan also belongs logically to both advisory arms.
    if shared is None:
        planned_requests = [e for e in requests if e.get("role") == "plan"]
        planned_records = [e["record"] for e in events if e.get("kind") == "response" and "shared_plan" in e["label"]]
        planned_errors = [e["evidence"] for e in events if e.get("kind") == "error" and "shared_plan" in e["label"]]
        for row in rows[1:]:
            row["calls"] += len(planned_requests)
            row["tokens"] += sum(r.get("input_tokens", 0) + r.get("output_tokens", 0) for r in planned_records + planned_errors)
            row["unknown_usage_requests"] += max(0, len(planned_requests) - len(planned_records) -
                                                   sum(bool(e.get("usage_known")) for e in planned_errors))
            row.update(status="UNCERTAIN" if row["calls"] else "NOT_RUN", reason=reason)
    input_tokens = sum(r.get("input_tokens", 0) for r in records + errors)
    output_tokens = sum(r.get("output_tokens", 0) for r in records + errors)
    origin = next((e["origin"] for e in events if e.get("kind") == "begin"), "UNOBSERVED_ORIGIN")
    return {"origin": origin, "case": case["id"], "replication_index": case["replication_index"],
            "stop": reason, "schedule_completed": False, "rows": rows,
            "api_requests_started": len(requests), "api_responses_observed": len(records),
            "input_tokens": input_tokens, "output_tokens": output_tokens, "observed_tokens": input_tokens + output_tokens,
            "unknown_usage_requests": max(0, len(requests) - len(records) - sum(bool(e.get("usage_known")) for e in errors)),
            "partial_recovery": True, "claim": "Incomplete evidence retained; no successful completion inferred."}


def read_events(path, *, allow_partial=False):
    if not path.exists():
        return []
    result = []
    lines = path.read_text().splitlines()
    for index, line in enumerate(lines):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            if allow_partial and index == len(lines) - 1:
                break
            raise
        result.append({key: value for key, value in event.items() if key != "recorded_at_utc"})
    return result


def aggregate(out, *, stop_reason="", coordinator_snapshot=None, origin="LIVE_OPENAI"):
    cases, results, rows, missing = all_cases(), [], [], []
    records, request_numbers = [], []
    for case in cases:
        folder = out / "cases" / case["id"]
        if (folder / "summary.json").exists():
            result = json.loads((folder / "summary.json").read_text())
        elif folder.exists():
            result = recover_partial(case, folder)
        else:
            missing.append(case["id"])
            result = {"origin": origin, "case": case["id"], "replication_index": case["replication_index"],
                      "stop": "not_started_after_global_stop", "schedule_completed": False, "rows": rows_for(case),
                      "api_requests_started": 0, "api_responses_observed": 0, "input_tokens": 0,
                      "output_tokens": 0, "observed_tokens": 0, "unknown_usage_requests": 0}
            for row in result["rows"]:
                row["reason"] = "not_started_after_global_stop"
        results.append(result)
        rows.extend(result["rows"])
        for event in read_events(folder / "journal.jsonl", allow_partial=not result["schedule_completed"]):
            if event["kind"] == "response":
                records.append(event["record"])
            elif event["kind"] == "request":
                request_numbers.append(event["global_number"])
    completed = not stop_reason and all(r["schedule_completed"] for r in results)
    from analysis import analyze
    result = {"origin": origin, "schedule_completed": completed,
              "stop": "complete" if completed else stop_reason or "incomplete_case_evidence",
              "rows": rows, "cases": [{k: v for k, v in r.items() if k != "rows"} for r in results],
              "case_schedule": [cases[i]["id"] for i in scheduled_indices()], "unstarted_cases": missing,
              "coordinator": coordinator_snapshot,
              "analysis": analyze(rows, schedule_completed=completed, primary_n=128, artifact_n=32),
              "historical_outcomes_changed": False, "additional_api_requests_during_analysis": 0}
    for key in ("api_requests_started", "api_responses_observed", "input_tokens", "output_tokens",
                "observed_tokens", "unknown_usage_requests"):
        result[key] = sum(r[key] for r in results)
    result["observed_models"] = sorted({r["model"] for r in records})
    result["response_ids_unique"] = len({r["response_id"] for r in records}) == len(records)
    result["global_request_numbers_contiguous"] = sorted(request_numbers) == list(range(1, len(request_numbers) + 1))
    result["estimated_standard_uncached_usd"] = round((result["input_tokens"] * .10 + result["output_tokens"] * .50) / 1e6, 8)
    result["billing_receipt_observed"] = False
    assert len(rows) == 480 and result["api_requests_started"] <= MAX_REQUESTS
    return result


def run_live(out):
    context = multiprocessing.get_context("spawn")
    cases, sequence = all_cases(), scheduled_indices()
    with context.Manager() as manager:
        coordinator = Coordinator(manager.dict(), manager.dict(), manager.RLock(), manager.Event(), paced=True)
        with (out / "scheduler.jsonl").open("x", encoding="utf-8") as stream:
            def event(value):
                stream.write(canonical({**value, "recorded_at_utc": datetime.now(timezone.utc).isoformat()}) + "\n")
                stream.flush()
                print(canonical(value), flush=True)
            first = sequence[0]
            event({"kind": "case_started", "index": first, "case": cases[first]["id"], "mode": "first_assigned_block_alone"})
            info = worker(cases[first], str(out / "cases" / cases[first]["id"]), coordinator)
            event({"kind": "case_finished", **info, "coordinator": coordinator.snapshot()})
            if not coordinator.event.is_set():
                with ProcessPoolExecutor(max_workers=WORKERS, mp_context=context) as pool:
                    remaining = iter(sequence[1:])
                    pending = {}
                    def submit_one():
                        if coordinator.event.is_set():
                            return
                        try:
                            index = next(remaining)
                        except StopIteration:
                            return
                        case = cases[index]
                        event({"kind": "case_started", "index": index, "case": case["id"], "mode": "process_worker"})
                        future = pool.submit(worker, case, str(out / "cases" / case["id"]), coordinator)
                        pending[future] = index
                    for _ in range(WORKERS):
                        submit_one()
                    while pending:
                        done, _ = wait(pending, return_when=FIRST_COMPLETED)
                        for future in done:
                            index = pending.pop(future)
                            try:
                                info = future.result()
                            except Exception as exc:
                                coordinator.fail("worker_process_failure")
                                info = {"case": cases[index]["id"], "index": index,
                                        "stop": "worker_process_failure", "exception_type": type(exc).__name__}
                            event({"kind": "case_finished", **info, "coordinator": coordinator.snapshot()})
                            submit_one()
            snapshot = coordinator.snapshot()
            event({"kind": "schedule_ended", "coordinator": snapshot})
        result = aggregate(out, stop_reason=snapshot["stop_reason"], coordinator_snapshot=snapshot)
        write_json(out / "summary.json", result)
        return result


def prepare(out):
    cases = all_cases()
    assert len(cases) == 160 and len({c["id"] for c in cases}) == 160
    assert len([c for c in cases if c["sampling_group"] == "primary"]) == 128
    assert MAX_REQUESTS == 160 * CASE_MAX_REQUESTS == 4640
    assert MAX_CALLS == 10 and TOKEN_STOP == 30000 and WORKERS == 4 and MIN_INTERVAL == .75
    reports = []
    for case in cases:
        module = DOMAINS[case["domain"]]
        if case["domain"] == "allocation":
            assignments = allocation._witnesses()[1 if case["notice"] else 0]
            state = module.initial(case)
            actions = [e["action"] for e in allocation._finish(case, state, assignments)]
            plan = [["ready:J1", "ready:J2"], ["ready:J3", "ready:J4"], ["ready:J5", "ready:J6"], ["ready:J7", "ready:J8"]]
        else:
            actions = artifact._witness_actions(case, "state_machine")
            plan = [["ready:parser", "ready:policy", "ready:schema"], ["ready:date", "ready:money"], ["ready:output"], ["ready:checks"]]
        module.validate_plan(case, plan, initial_plan=True)
        witnesses = {}
        for arm in ARMS:
            adapted = adapter(case["domain"], arm)
            witness = factorial._offline_actions(adapted, case, adapted.initial(case), None if arm == "F" else plan, arm, actions)
            witness["logical_calls_including_plan"] = witness["action_calls"] + int(arm != "F")
            if not witness["root"] or witness["logical_calls_including_plan"] > MAX_CALLS:
                raise ValueError("Assigned case is not feasible under the specified budgets")
            witnesses[arm] = {k: v for k, v in witness.items() if k != "batches"}
        reports.append({"case": case["id"], "witnesses": witnesses, "api_requests": 0})
    frozen = manifest()
    write_json(out / "manifest.json", frozen)
    write_json(out / "assignments.json", [row for case in cases for row in rows_for(case)])
    result = {"apparatus": "PASS", "api_requests": 0, "empirical_efficacy": "NOT_MEASURED",
              "manifest_sha256": digest(frozen), "assigned_cases": 160, "assigned_trajectories": 480,
              "max_paid_requests": MAX_REQUESTS, "offline_feasibility": reports,
              "unique_allocation_seeds": len({c["seed"] for c in cases if c["domain"] == "allocation"}),
              "unique_artifact_seeds": len({c["seed"] for c in cases if c["domain"] == "artifact"})}
    write_json(out / "preparation.json", result)
    return result


def audit_case(case, folder):
    events = read_events(folder / "journal.jsonl")
    saved = json.loads((folder / "summary.json").read_text())
    if saved.get("partial_recovery"):
        if saved != recover_partial(case, folder, reason=saved["stop"]):
            raise ValueError("Partial evidence bookkeeping mismatch")
        return {"case": case["id"], "audit": "UNCERTAIN", "reason": "partial_case_evidence", "api_requests": 0}
    cursor = 0
    class ReplayCoordinator:
        def reserve(self, label):
            event = events[cursor]
            if event["kind"] == "request_not_started":
                return {"denied": event["reason"]}
            if event["kind"] != "request":
                raise ValueError("Expected recorded request reservation")
            return {key: event[key] for key in ("global_number", "pacing")}
        def observe(self, record):
            return events[cursor]["reason"] if cursor < len(events) and events[cursor]["kind"] == "global_response_reject" else None
        def observe_error(self, evidence):
            pass
        def fail(self, reason):
            pass
    def emit(event):
        nonlocal cursor
        if cursor >= len(events) or events[cursor] != event:
            raise ValueError(f"Semantic mismatch in {case['id']} at event {cursor}")
        cursor += 1
    def backend(request):
        event = events[cursor]
        if event["kind"] == "error":
            raise APIError("recorded_error", evidence=event["evidence"])
        if event["kind"] != "response":
            raise ValueError("Expected recorded response")
        return event["record"]
    result = run_case(case, backend, emit, ReplayCoordinator(), origin=events[0]["origin"])
    if cursor != len(events) or result != saved:
        raise ValueError("Journal tail or case summary mismatch")
    artifacts = 0
    for event in events:
        if event["kind"] == "case_end":
            target = folder / "task_artifacts" / event["row"]["label"].replace("/", "_")
            for name, content in event.get("artifacts", {}).items():
                if (target / name).read_text(encoding="utf-8") != content:
                    raise ValueError("Materialized artifact mismatch")
                artifacts += 1
    return {"case": case["id"], "audit": "PASS", "api_requests": 0,
            "requests_replayed": result["api_requests_started"], "task_artifacts_verified": artifacts}


def audit(out):
    if json.loads((out / "manifest.json").read_text()) != manifest():
        raise ValueError("Frozen manifest changed")
    if json.loads((out / "assignments.json").read_text()) != [row for case in all_cases() for row in rows_for(case)]:
        raise ValueError("Upfront assigned rows changed")
    saved = json.loads((out / "summary.json").read_text())
    reports = []
    for case in all_cases():
        folder = out / "cases" / case["id"]
        if (folder / "summary.json").exists():
            reports.append(audit_case(case, folder))
        else:
            reports.append({"case": case["id"], "audit": "NOT_RUN" if not folder.exists() else "UNCERTAIN", "api_requests": 0})
    result = aggregate(out, stop_reason="" if saved["schedule_completed"] else saved["stop"],
                       coordinator_snapshot=saved.get("coordinator"), origin=saved["origin"])
    if result != saved:
        raise ValueError("Whole-run aggregate mismatch")
    if saved["schedule_completed"] and (not saved["response_ids_unique"] or not saved["global_request_numbers_contiguous"]):
        raise ValueError("Whole-run response or request identity violation")
    return {"audit": "PASS" if all(r["audit"] == "PASS" for r in reports) else "UNCERTAIN",
            "api_requests": 0, "schedule_completed": saved["schedule_completed"],
            "requests_replayed": sum(r.get("requests_replayed", 0) for r in reports),
            "task_artifacts_verified": sum(r.get("task_artifacts_verified", 0) for r in reports),
            "cases": reports, "scope": "Semantic replay and artifact equality; incomplete coverage remains explicit, not provider attestation."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "run", "audit"))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-manifest")
    parser.add_argument("--approve-paid-api", action="store_true")
    args = parser.parse_args()
    if args.mode == "audit":
        result = audit(args.output)
        write_json(args.output / "audit.json", result)
        print(canonical({k: v for k, v in result.items() if k != "cases"}))
        return
    frozen = manifest()
    if args.mode == "run" and (not args.approve_paid_api or args.expected_manifest != digest(frozen)):
        raise ValueError("Explicit paid approval and exact frozen manifest required")
    args.output.mkdir(parents=True, exist_ok=False)
    if args.mode == "prepare":
        result = prepare(args.output)
        print(canonical({k: v for k, v in result.items() if k != "offline_feasibility"}))
        return
    write_json(args.output / "manifest.json", frozen)
    write_json(args.output / "assignments.json", [row for case in all_cases() for row in rows_for(case)])
    write_json(args.output / "execution.json", {
        "started_at_utc": datetime.now(timezone.utc).isoformat(), "github_sha": os.environ.get("GITHUB_SHA"),
        "github_run_id": os.environ.get("GITHUB_RUN_ID"), "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "python": platform.python_version(), "platform": platform.platform(), "endpoint": LIMITS["endpoint"],
        "model": LIMITS["model"], "reasoning": "low", "parallel_case_processes": WORKERS,
        "initial_assigned_case_alone": True, "minimum_request_interval_seconds": MIN_INTERVAL,
        "model_hardware_clock_internal_batch": "Provider-managed; unobserved"})
    result = run_live(args.output)
    print(canonical({k: v for k, v in result.items() if k not in ("rows", "cases", "case_schedule", "analysis")}))


if __name__ == "__main__":
    main()

"""Prospectively frozen 28-request maximum isolation experiment."""
from __future__ import annotations
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import choice
import mechanism
import continuation
from compat import base, world, HERE, ROOT

PHASES = (("mechanism", mechanism), ("choice", choice), ("continuation", continuation))
MAX_REQUESTS = 28


def manifest():
    paths = [p for p in HERE.iterdir() if p.suffix in (".py", ".json", ".md", ".gz")]
    paths += [ROOT / p for p in base.manifest()["source_sha256"]]
    paths.append(ROOT / ".github/workflows/goal-progression-isolation-v01.yml")
    return {"protocol": json.loads((HERE / "protocol.json").read_text()),
            "limits": base.LIMITS, "max_requests": MAX_REQUESTS,
            "base_manifest": base.manifest(),
            "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted(set(paths))}}


def run(backend, emit, origin="SCRIPTED_TEST_ONLY"):
    emit({"kind": "begin", "origin": origin, "max_requests": MAX_REQUESTS})
    results = {}
    requests = 0
    stopped = None
    for name, module in PHASES:
        if stopped is not None:
            results[name] = {"status": "NOT_RUN", "reason": stopped, "complete": False,
                             "api_requests_started": 0, "api_responses_observed": 0,
                             "observed_tokens": 0, "unknown_usage_requests": 0}
            continue

        def tagged(event):
            emit({"phase": name, **event})

        def bounded(request):
            nonlocal requests
            if requests >= MAX_REQUESTS:
                raise RuntimeError("Apparatus exceeded the frozen physical request maximum")
            requests += 1
            return backend(request)

        result = module.run(bounded, tagged, origin=origin)
        results[name] = result
        if result["stop"] in ("api_error", "incomplete_api_response", "request_byte_limit"):
            stopped = result["stop"]
    totals = {k: sum(r[k] for r in results.values()) for k in
              ("api_requests_started", "api_responses_observed", "observed_tokens", "unknown_usage_requests")}
    assert totals["api_requests_started"] == requests <= MAX_REQUESTS
    result = {"origin": origin, "stop": stopped or "complete", "phases": results, **totals,
              "complete": all(r["complete"] for r in results.values()),
              "general_efficacy": "UNCERTAIN", "historical_v02_outcome_changed": False}
    emit({"kind": "summary", "result": result})
    return result


def prepare(out):
    case, state, plan, payloads = choice.context()
    source = continuation.verify_source()
    checkpoint = continuation.checkpoint()
    assert checkpoint["state"]["tick"] == 11
    assert checkpoint["row"]["calls"] == 4 and checkpoint["row"]["tokens"] == 8979
    old = out / "base_preparation"
    old.mkdir()
    feasibility = base.prepare(old)
    m = manifest()
    base.write_json(out / "manifest.json", m)
    result = {"manifest_sha256": base.digest(m), "apparatus": "PASS", "api_requests": 0,
              "empirical_efficacy": "NOT_MEASURED", "max_paid_requests": MAX_REQUESTS,
              "choice_only_input_difference": "permitted_actions",
              "choice_action_counts": {k: len(v["permitted_actions"]) for k, v in payloads.items()},
              "source": source, "feasibility": feasibility,
              "continuation_checkpoint": {"tick": 11, "historical_calls": 4,
                                           "historical_tokens": 8979, "new_calls_max": 4,
                                           "remaining_observed_token_allowance": 7021}}
    base.write_json(out / "preparation.json", result)
    return result


def audit(out):
    if json.loads((out / "manifest.json").read_text()) != manifest():
        raise ValueError("Frozen manifest changed")
    saved = [json.loads(line) for line in (out / "journal.jsonl").read_text().splitlines()]
    events = [{k: v for k, v in event.items() if k != "recorded_at_utc"} for event in saved]
    cursor = 0

    def emit(event):
        nonlocal cursor
        if cursor >= len(events) or events[cursor] != event:
            raise ValueError(f"Semantic journal mismatch at event {cursor}")
        cursor += 1

    def backend(request):
        event = events[cursor]
        if event["kind"] == "error":
            raise base.APIError("recorded_error", evidence=event["evidence"])
        if event["kind"] != "response":
            raise ValueError("Missing recorded response")
        return event["record"]

    result = run(backend, emit, origin=events[0]["origin"])
    if cursor != len(events) or result != json.loads((out / "summary.json").read_text()):
        raise ValueError("Journal tail or summary mismatch")
    records = [e["record"] for e in events if e["kind"] == "response"]
    ids = [r["response_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("Repeated response ID")
    return {"audit": "PASS", "api_requests": 0, "requests_replayed": result["api_requests_started"],
            "complete": result["complete"], "observed_models": sorted(set(r["model"] for r in records)),
            "scope": "Semantic replay and internal record consistency; not independent provider attestation. Wall-clock metadata is not regenerated."}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("prepare", "live", "audit"))
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--approve-paid-api", action="store_true")
    p.add_argument("--expected-manifest")
    args = p.parse_args()
    if args.mode == "audit":
        result = audit(args.output)
        base.write_json(args.output / "audit.json", result)
        print(base.canonical(result))
        return
    m = manifest()
    if args.mode == "live" and (not args.approve_paid_api or args.expected_manifest != base.digest(m)):
        raise ValueError("Explicit paid approval and matching frozen manifest are required")
    args.output.mkdir(parents=True, exist_ok=False)
    if args.mode == "prepare":
        print(base.canonical(prepare(args.output)))
        return
    base.write_json(args.output / "manifest.json", m)
    base.write_json(args.output / "execution.json", {
        "started_at_utc": datetime.now(timezone.utc).isoformat(), "python": platform.python_version(),
        "platform": platform.platform(), "runner_os": os.environ.get("RUNNER_OS"),
        "github_sha": os.environ.get("GITHUB_SHA"), "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "endpoint": base.LIMITS["endpoint"], "model": base.LIMITS["model"],
        "reasoning": "low", "model_hardware": "Provider-managed; unobserved",
        "model_batch_and_clock": "Unobserved", "concurrent_requests": 1})
    backend = base.Responses(approved=True, limits=base.LIMITS)
    with (args.output / "journal.jsonl").open("x", encoding="utf-8") as stream:
        def emit(event):
            stream.write(base.canonical({**event, "recorded_at_utc": datetime.now(timezone.utc).isoformat()}) + "\n")
            stream.flush()
            if event["kind"] in ("request", "response", "error"):
                print(base.canonical({"progress": event["kind"], "phase": event.get("phase"),
                                      "number": event.get("number")}), flush=True)
        result = run(backend, emit, origin="LIVE_OPENAI")
    base.write_json(args.output / "summary.json", result)
    print(base.canonical(result))


if __name__ == "__main__":
    main()

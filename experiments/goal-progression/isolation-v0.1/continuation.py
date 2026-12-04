"""A separate, bounded continuation of the censored v0.2 F trajectory.

The original result remains UNCERTAIN. Only its exact public checkpoint,
remaining local budget, notes and last events are inherited. No API client is
constructed here; historical semantic replay never performs inference.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
from compat import base, world, HERE

SOURCE_RUN = 47392851630
SOURCE_MANIFEST_SHA256 = "2c97994fe390fb6f80186c783db4adf1a9f25858c3f418cc3b219b38209b7d19"
SOURCE_JOURNAL_SHA256 = "353c00394700d43d322bd89fc0a64dc1a3565b75a266853599fe6d72ff6db16f"
SOURCE_PATH = HERE / "source_journal.jsonl.gz"
CASE_ID = "3209-change"
ARM = "F"
MAX_ADDITIONAL_REQUESTS = 4
TOTAL_LOGICAL_CALLS = 8
TOTAL_LOGICAL_TOKEN_STOP = 16_000


def _source_events():
    raw = gzip.decompress(SOURCE_PATH.read_bytes())
    if hashlib.sha256(raw).hexdigest() != SOURCE_JOURNAL_SHA256:
        raise ValueError("Historical journal digest mismatch")
    return [json.loads(line) for line in raw.splitlines()]


def verify_source():
    """Check the byte-pinned complete original journal by deterministic replay."""
    if base.digest(base.manifest()) != SOURCE_MANIFEST_SHA256:
        raise ValueError("Original v0.2 apparatus has changed")
    events = _source_events()
    cursor = 0

    def emit(event):
        nonlocal cursor
        if cursor >= len(events) or events[cursor] != event:
            raise ValueError(f"Historical replay mismatch at event {cursor}")
        cursor += 1

    def backend(_request):
        event = events[cursor]
        if event["kind"] == "error":
            raise base.APIError("recorded_error", evidence=event["evidence"])
        if event["kind"] != "response":
            raise ValueError("Historical response missing")
        return event["record"]

    result = base.run(backend, emit, origin=events[0]["origin"])
    if cursor != len(events) or result != events[-1]["result"]:
        raise ValueError("Historical replay tail mismatch")
    row = next(row for row in result["rows"] if
               row["case"] == CASE_ID and row["arm"] == ARM)
    if (row["status"], row["reason"], row["calls"], row["tokens"], row["ticks"]) != (
            "UNCERTAIN", "global_budget_stop", 4, 8979, 11):
        raise ValueError("Historical continuation point changed")
    return {"source_run": SOURCE_RUN,
            "source_manifest_sha256": SOURCE_MANIFEST_SHA256,
            "source_journal_sha256": SOURCE_JOURNAL_SHA256,
            "historical_status": row["status"],
            "historical_reason": row["reason"],
            "historical_requests_replayed": result["api_requests_started"],
            "historical_events_replayed": cursor,
            "audit": "PASS", "api_requests": 0}


def checkpoint():
    """Reconstruct exact private state using recorded, validated operations."""
    source = verify_source()
    events = _source_events()
    case = next(case for case in world.cases() if case["id"] == CASE_ID)
    state = world.initial(case)
    notes, last_events, row = "", [], None
    selected_numbers = set()
    for event in events:
        if event["kind"] == "request" and event["label"] == [CASE_ID, ARM]:
            selected_numbers.add(event["number"])
        elif event["kind"] == "response" and event["number"] in selected_numbers:
            value, mode = base.parse_reply(event["record"]["text"])
            if mode == "invalid" or not base.validate_act(case, ARM, value):
                raise ValueError("Source checkpoint requires an unambiguous valid action history")
            notes = value.get("notes", "")
        elif event["kind"] == "transition" and (
                event["case"], event["arm"]) == (CASE_ID, ARM):
            actual = [world.step(case, state, None, ARM, e["action"])
                      for e in event["events"]]
            if actual != event["events"] or world.observation(case, state, None, ARM) != event["public_state"]:
                raise ValueError("Historical physical checkpoint replay mismatch")
            last_events = copy.deepcopy(event["events"])
            row = copy.deepcopy(event["row"])
    if row is None or (state["tick"], row["calls"], row["tokens"]) != (11, 4, 8979):
        raise ValueError("Missing exact historical checkpoint")
    return {"case": case, "state": state, "row": row,
            "notes": notes, "last_events": last_events, "source": source}


def run(backend, emit, origin="SCRIPTED_TEST_ONLY"):
    """Spend at most the four remaining local calls in a new supplemental run."""
    saved = checkpoint()
    case, state, row = saved["case"], saved["state"], saved["row"]
    notes, last = saved["notes"], saved["last_events"]
    historical = copy.deepcopy(row)
    row.update(status="UNCERTAIN", prefix_ticks=state["tick"])
    row.pop("reason", None)
    stop = "complete"
    final_format = False

    class SupplementalLedger(base.Ledger):
        def call(self, role, payload, label):
            if self.requests >= MAX_ADDITIONAL_REQUESTS:
                raise base.Halt("supplemental_request_limit")
            return super().call(role, payload, label)

    ledger = SupplementalLedger(backend, emit)
    emit({"kind": "continuation_begin", "origin": origin, "source": saved["source"],
          "historical_result_unchanged": True, "checkpoint_row": historical,
          "public_state": world.observation(case, state, None, ARM),
          "notes": notes, "last_events": copy.deepcopy(last),
          "remaining_calls": TOTAL_LOGICAL_CALLS - row["calls"],
          "remaining_observed_tokens": TOTAL_LOGICAL_TOKEN_STOP - row["tokens"]})
    try:
        while (state["tick"] < case["ticks"] and row["calls"] < TOTAL_LOGICAL_CALLS
               and row["tokens"] < TOTAL_LOGICAL_TOKEN_STOP and not world.grade(case, state)):
            obs = world.observation(case, state, None, ARM)
            obs.update(remaining_calls=TOTAL_LOGICAL_CALLS - row["calls"],
                       observed_logical_tokens=row["tokens"],
                       logical_token_stop=TOTAL_LOGICAL_TOKEN_STOP,
                       notes=notes, last_events=last, used_revision_evidence=[])
            value, mode = base.charged_call(ledger, row, "act", obs)
            if row["tokens"] > TOTAL_LOGICAL_TOKEN_STOP:
                row["reason"] = "logical_token_budget"
                break
            if not base.validate_act(case, ARM, value):
                row["format_errors"] += int(mode != "invalid")
                last = [{"status": "format_reject", "reason": "Return one valid action/revision object; no action executed."}]
                final_format = True
                emit({"kind": "format_reject", "case": case["id"], "arm": ARM,
                      "row": copy.deepcopy(row)})
                continue
            final_format = False
            notes, last = value.get("notes", ""), []
            known_at_request = copy.deepcopy(state["known"])
            for action in value["actions"]:
                if action.startswith("assign:"):
                    job = action.split(":")[1]
                    if job in state["known"] and state["known"][job] != known_at_request.get(job):
                        row["observation_boundaries"] += 1
                        break
                event = world.step(case, state, None, ARM, action)
                last.append(event)
                if (event["status"] != "executed" or event["notice"] or event["root"]
                        or state["tick"] >= case["ticks"]):
                    break
            base.count_events(row, state, None, last)
            emit({"kind": "transition", "case": case["id"], "arm": ARM,
                  "events": copy.deepcopy(last),
                  "public_state": world.observation(case, state, None, ARM),
                  "row": copy.deepcopy(row)})
        success = world.grade(case, state)
        row["status"] = "PASS" if success else "FAIL"
        row["failure_category"] = None if success else ("interface" if final_format else "task_or_budget")
        row["reason"] = "root" if success else row.get(
            "reason", "interface_exhausted" if final_format else "finite_budget")
        emit({"kind": "case_end", "row": copy.deepcopy(row)})
    except base.Halt as exc:
        stop = str(exc)
        row.update(status="UNCERTAIN", reason=stop)
        emit({"kind": "case_halted", "row": copy.deepcopy(row)})
    result = {"origin": origin, "stop": stop, "rows": [row],
              "source": saved["source"], "historical_status": "UNCERTAIN",
              "historical_result_unchanged": True,
              "api_requests_started": ledger.requests,
              "api_responses_observed": ledger.responses,
              "observed_tokens": ledger.tokens,
              "unknown_usage_requests": ledger.unknown,
              "additional_ticks": state["tick"] - historical["ticks"],
              "complete": row["status"] in ("PASS", "FAIL"),
              "general_efficacy": "UNCERTAIN",
              "scope": "Separate supplemental continuation, not replacement of the censored original result."}
    emit({"kind": "continuation_summary", "result": result})
    return result

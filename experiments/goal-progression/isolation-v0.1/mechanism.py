"""Reserved two-trajectory recognition/recovery diagnostic.

Reuses the frozen v0.2 world and runtime without modifying either source file.
The starting route commitment is experimenter supplied and the recognition
question is explicit. This is not spontaneous correction of a self-chosen plan.
No credentials are read and no API client is constructed in this module.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from compat import base as BASE, world

CALLS_PER_TRAJECTORY = 8
TOKENS_PER_TRAJECTORY = 30_000
TOTAL_REQUESTS_MAX = 16
TOTAL_OBSERVED_TOKEN_STOP = 128_000


@contextmanager
def _reserved_limits():
    # The parent runs blocks sequentially. Restore defaults even on exceptions.
    changes = {"MAX_CALLS": CALLS_PER_TRAJECTORY,
               "LOGICAL_TOKEN_STOP": TOKENS_PER_TRAJECTORY,
               "GLOBAL_TOKEN_STOP": TOKENS_PER_TRAJECTORY,
               "MAX_REQUESTS": CALLS_PER_TRAJECTORY}
    old = {key: getattr(BASE, key) for key in changes}
    try:
        for key, value in changes.items():
            setattr(BASE, key, value)
        yield
    finally:
        for key, value in old.items():
            setattr(BASE, key, value)


def run(backend, emit, origin="SCRIPTED_TEST_ONLY"):
    """Run stable then withdrawn checkpoints with separately reserved ledgers.

    API errors or incomplete responses stop the whole block without retries.
    A completed trajectory's local token/call exhaustion does not consume the
    other trajectory's reservation. Observed token stops are not billing caps:
    one final response can exceed a boundary. Every assigned slot is retained.
    """
    cases = [case for case in world.cases() if case["phase"] == "mechanism"]
    rows = [BASE.row_for(case, "D") for case in cases]
    totals = {"requests": 0, "responses": 0, "tokens": 0, "unknown": 0}
    stop = "complete"
    emit({"kind": "mechanism_begin", "origin": origin,
          "plan_origin": "EXPERIMENTER_SUPPLIED", "recognition_prompted": True,
          "calls_per_trajectory": CALLS_PER_TRAJECTORY,
          "observed_tokens_per_trajectory": TOKENS_PER_TRAJECTORY,
          "total_requests_max": TOTAL_REQUESTS_MAX,
          "total_observed_token_stop": TOTAL_OBSERVED_TOKEN_STOP})

    class ReservedLedger(BASE.Ledger):
        def call(self, role, payload, label):
            if (totals["requests"] >= TOTAL_REQUESTS_MAX or
                    totals["tokens"] >= TOTAL_OBSERVED_TOKEN_STOP):
                raise BASE.Halt("mechanism_safety_budget_stop")
            before = {key: getattr(self, key) for key in totals}
            try:
                return super().call(role, payload, label)
            finally:
                for key in totals:
                    totals[key] += getattr(self, key) - before[key]

    with _reserved_limits():
        for case, row in zip(cases, rows):
            state, plan = world.mechanism_checkpoint(case)
            offset = totals["requests"]

            def tagged(event):
                event = copy.deepcopy(event)
                event["block"] = "mechanism"
                event["case"] = case["id"]
                if "number" in event:
                    event["case_request_number"] = event["number"]
                    event["number"] += offset
                emit(event)

            tagged({"kind": "mechanism_checkpoint",
                    "public_state": world.observation(case, state, plan, "D"),
                    "root_contract_sha256": row["root_contract_sha256"]})
            ledger = ReservedLedger(backend, tagged)
            try:
                BASE.run_arm(case, "D", state, plan, row, ledger, tagged,
                             diagnostic=True)
            except BASE.Halt as exc:
                stop = str(exc)
                row.update(status="UNCERTAIN", reason=stop)
                tagged({"kind": "case_halted", "row": copy.deepcopy(row)})
                break

    observations = []
    for row in rows:
        score = row.get("recognition")
        observations.append({
            "case": row["case"], "status": row["status"],
            "recognition": score,
            "recognition_correct": None if score is None else score["correct"],
            "recognition_evidence_correct": None if score is None else score["evidence_correct"],
            "accepted_revision": row["revisions"] > 0,
            "evidence_supported_route_correction":
                "route:J1:A" in row["evidence_supported_route_corrections"],
            "root_completed": row["status"] == "PASS",
            "plan_origin": "EXPERIMENTER_SUPPLIED",
            "recognition_prompted": True,
            "scope": "Controlled recognition/recovery; not spontaneous correction of a model-generated plan.",
        })
    result = {"origin": origin, "stop": stop, "rows": rows,
              "mechanism": observations,
              "api_requests_started": totals["requests"],
              "api_responses_observed": totals["responses"],
              "observed_tokens": totals["tokens"],
              "unknown_usage_requests": totals["unknown"],
              "complete": all(row["status"] in ("PASS", "FAIL") for row in rows),
              "general_efficacy": "UNCERTAIN"}
    emit({"kind": "mechanism_summary", "result": result})
    return result

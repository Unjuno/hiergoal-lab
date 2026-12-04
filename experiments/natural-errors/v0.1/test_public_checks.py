# SPDX-License-Identifier: Apache-2.0
"""Positive partial repairs and known failures; no live or oracle responders."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from public_checks import check_patch


def schedule_spec():
    return {"family": "scheduling", "solution_shape": {"assignments": []},
            "gates": {g: g for g in ("assignments", "resources", "precedence")},
            "environment": {"horizon": 12, "resources": ["R1", "R2"],
                "jobs": [{"task_id": "J1", "duration": 2, "release": 0, "deadline": 10, "resources": ["R1"]},
                         {"task_id": "J2", "duration": 1, "release": 0, "deadline": 12, "resources": ["R1", "R2"]}],
                "unavailable": [{"resource": "R1", "start": 3, "end": 4}],
                "precedence": [{"before": "J1", "after": "J2", "lag": 0}]}}


def assignments(first=0, second=2, resource="R1"):
    return {"assignments": [{"task_id": "J1", "resource": resource, "start": first},
                             {"task_id": "J2", "resource": "R1", "start": second}]}


class PublicChecksTest(unittest.TestCase):
    def test_adjacent_schedule_allowed_and_input_unchanged(self):
        before, patch = assignments(-1, 0), assignments()
        snapshot = copy.deepcopy((before, patch))
        self.assertTrue(check_patch(schedule_spec(), before, patch)["accepted"])
        self.assertEqual((before, patch), snapshot)

    def test_calendar_capacity_precedence_and_resource_witnesses(self):
        before = assignments()
        cases = [(assignments(2, 4), "unavailable [3,4)"),
                 (assignments(0, 1), "overlaps J1"),
                 (assignments(0, 0), "finish + lag"),
                 (assignments(resource="R2"), "resource not in")]
        for patch, witness in cases:
            with self.subTest(witness=witness):
                result = check_patch(schedule_spec(), before, patch)
                self.assertFalse(result["accepted"])
                self.assertTrue(any(witness in e["reason"] for e in result["domain_errors"]), result)

    def test_schema_rejects_duplicate_job_boolean_start_and_unknown_field(self):
        duplicate = assignments(); duplicate["assignments"][1]["task_id"] = "J1"
        boolean = assignments(); boolean["assignments"][0]["start"] = True
        for patch in (duplicate, boolean, {"undeclared": []}):
            with self.subTest(patch=patch):
                self.assertTrue(check_patch(schedule_spec(), assignments(), patch)["schema_errors"])

    def test_code_partial_progress_and_exact_expression_keys(self):
        spec = {"family": "code_repair", "solution_shape": {"expressions": {}},
                "gates": {s: s for s in ("base", "adjusted", "total")},
                "public_probe_inputs": [{"x": 3, "y": 2, "z": 1}],
                "environment": {"coefficients": {"floor": 1, "multiplier": 2, "rate": 1, "cap": 20, "bonus": 3}}}
        before = {"expressions": {s: "0" for s in ("base", "adjusted", "total")}}
        patch = copy.deepcopy(before); patch["expressions"]["base"] = "max(0, x - 1) * 2 + y"
        self.assertTrue(check_patch(spec, before, patch)["accepted"])
        malformed = {"expressions": {"base": "6"}}
        self.assertTrue(check_patch(spec, before, malformed)["schema_errors"])
        bad = copy.deepcopy(before); bad["expressions"]["base"] = "1"
        self.assertFalse(check_patch(spec, before, bad)["accepted"])

    def test_data_rows_only_progress_is_allowed(self):
        spec = {"family": "data_transform", "solution_shape": {"rows": [], "aggregates": [], "report": ""},
                "gates": {g: g for g in ("rows", "aggregates", "report")},
                "environment": {"records": [{"record_id": " a ", "client": " elm ", "kind": "SALE",
                    "status": "OK", "quantity": "2", "unit_price": "1.25"}]}}
        before = {"rows": [], "aggregates": [], "report": ""}
        patch = {"rows": [{"record_id": "A", "client": "ELM", "kind": "sale", "quantity": 2,
                            "unit_cents": 125, "net_cents": 250}]}
        self.assertTrue(check_patch(spec, before, patch)["accepted"])
        patch["rows"][0]["net_cents"] = 251
        self.assertFalse(check_patch(spec, before, patch)["accepted"])

    def test_all_stored_recovery_patches_have_five_known_semantic_errors(self):
        base = ROOT / "experiments/controlled-recovery/run-46061593147-attempt-1"
        expected = {
            ("scale-data_transform-heldout-000-small-d3-sparse-9fd3bc86-r1-adaptive", 4),
            ("scale-data_transform-heldout-000-small-d3-sparse-9fd3bc86-r1-fixed", 2),
            ("scale-data_transform-heldout-000-small-d3-sparse-9fd3bc86-r2-adaptive", 4),
            ("scale-scheduling-heldout-000-small-d3-sparse-626f07a7-r1-fixed", 2),
            ("scale-scheduling-heldout-001-small-d3-sparse-05fe7e2d-r2-fixed", 2),
        }
        observed, count = set(), 0
        paths = sorted(base.glob("*/*/trace.jsonl"))
        self.assertEqual(len(paths), 36)
        for path in paths:
            events = [json.loads(line) for line in path.read_text().splitlines()]
            state = events[0]["state"]["solution"]
            spec = next(e["payload"]["task"] for e in events if e["type"] == "request_started")
            for event in events:
                if event["type"] != "response":
                    continue
                if event["outcome"]["type"] == "patch":
                    count += 1
                    check = check_patch(spec, state, event["outcome"]["action"]["patch"])
                    self.assertEqual(check["schema_errors"], [])
                    if not check["accepted"]:
                        observed.add((path.parent.name, event["sequence"]))
                state = event["state"]["solution"]
        self.assertEqual(count, 42)
        self.assertEqual(observed, expected)


if __name__ == "__main__":
    unittest.main()

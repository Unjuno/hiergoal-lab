"""Scripted apparatus tests only; none of these responses come from an LLM."""
import copy
import json
import tempfile
from pathlib import Path
import unittest
from unittest import mock

import runner


def payload(request):
    return json.loads(request["input"].split("Task JSON:\n", 1)[1])


def scripted_backend(*, concrete_everywhere=True, first_tokens=None):
    count = 0

    def backend(request):
        nonlocal count
        count += 1
        obs = payload(request)
        allocation = "J1" in obs["root"]["jobs"]
        target = "route:J1:A" if allocation else "route:parser:csv"
        root_job = "J1" if allocation else "parser"
        if 'Return exactly {"stages"' in request["instructions"]:
            first = target if concrete_everywhere else "ready:" + root_job
            value = {"stages": [[first], ["ready:" + j for j in obs["root"]["jobs"] if j != root_job]]}
        elif obs["remaining_calls"] == 1 and not any(e["kind"] == "notice" for e in obs["evidence"]):
            # Delay the B checkpoint to its last allowed prefix call, so every
            # independent reservation is exercised to its stated maximum.
            actions = (["assign:J1:A", "assign:J2:B"] if allocation
                       else ["edit:parser:csv", "inspect:schema"])
            value = {"actions": actions}
        else:
            value = {"actions": ["wait"]}
        return {"text": json.dumps(value), "input_tokens": first_tokens - 5 if count == 1 and first_tokens else 10,
                "output_tokens": 5, "status": "completed", "model": "SCRIPTED_TEST_ONLY",
                "response_id": f"scripted_{count}"}

    return backend


class RunnerTests(unittest.TestCase):
    def test_all_264_requests_all_32_rows_prefix_charges_and_replay(self):
        events = []
        result = runner.run(scripted_backend(), events.append)
        self.assertEqual(result["origin"], "SCRIPTED_TEST_ONLY")
        self.assertTrue(result["schedule_completed"])
        self.assertEqual(result["api_requests_started"], 264)
        self.assertEqual(result["api_responses_observed"], 264)
        self.assertEqual(result["observed_tokens"], 264 * 15)
        self.assertEqual(len(result["rows"]), 32)
        self.assertEqual(len(result["prefixes"]), 4)
        self.assertTrue(all(r["status"] == "FAIL" for r in result["rows"]))
        self.assertTrue(all(r["calls"] == 10 and r["tokens"] == 150 for r in result["rows"]))
        self.assertEqual(sum(r["calls"] for r in result["rows"]), 320)
        self.assertTrue(all(r["calls"] == 4 and r["tokens"] == 60 for r in result["prefixes"]))
        self.assertEqual([e["number"] for e in events if e["kind"] == "request"], list(range(1, 265)))
        branches = [e for e in events if e["kind"] == "branch"]
        self.assertEqual(len(branches), 16)
        for e in branches:
            self.assertEqual(e["shared_prefix_cost"], {"calls": 4, "tokens": 60, "ticks": 3})
            self.assertEqual(e["state"]["tick"], 3)
            self.assertNotIn("J2", e["state"]["assignments"])
        checkpoints = [e for e in events if e["kind"] == "transition" and e["batch_stop"] == "checkpoint"]
        self.assertEqual(len(checkpoints), 4)
        self.assertTrue(all(len(e["discarded_suffix"]) == 1 for e in checkpoints))
        for e in events:
            if e["kind"] != "request":
                continue
            self.assertEqual(e["body"]["model"], "gpt-6-luna")
            obs = payload(e["body"])
            self.assertTrue({"offers", "logical_records", "reference_policy", "witness_recipe"}.isdisjoint(obs))
            self.assertNotIn("Separate diagnostic", e["body"]["instructions"])
        # Full deterministic replay must consume every saved event, including
        # the shared prefix and discarded proposals, without new inference.
        cursor = 0

        def emit(event):
            nonlocal cursor
            self.assertEqual(event, events[cursor])
            cursor += 1

        def backend(request):
            self.assertEqual(events[cursor]["kind"], "response")
            return copy.deepcopy(events[cursor]["record"])

        self.assertEqual(runner.run(backend, emit), result)
        self.assertEqual(cursor, len(events))

    def test_local_token_exhaustion_does_not_starve_later_blocks(self):
        result = runner.run(scripted_backend(first_tokens=30_001), lambda e: None)
        self.assertTrue(result["schedule_completed"])
        self.assertEqual(result["api_requests_started"], 237)
        self.assertEqual(result["prefixes"][0]["status"], "FAIL")
        self.assertEqual(result["prefixes"][0]["reason"], "initial_plan_logical_token_limit")
        self.assertEqual(result["prefixes"][0]["tokens"], 30_001)
        self.assertEqual(len(result["rows"]), 32)
        self.assertTrue(all(r["status"] == "NOT_RUN" for r in result["rows"][:4]))
        self.assertTrue(all(r["calls"] == 10 for r in result["rows"][4:]))
        self.assertTrue(all(r["status"] == "FAIL" for r in result["rows"][4:]))

    def test_no_route_and_invalid_concrete_plans_preserve_nonexposure(self):
        result = runner.run(scripted_backend(concrete_everywhere=False), lambda e: None)
        self.assertTrue(result["schedule_completed"])
        self.assertEqual(len(result["rows"]), 32)
        self.assertEqual(result["api_requests_started"], 162)
        self.assertTrue(all(r["status"] == "NOT_RUN" and r["exposure"] == "NOT_OBSERVED"
                            for r in result["rows"][:16]))
        self.assertEqual([p["calls"] for p in result["prefixes"]], [4, 4, 1, 1])
        self.assertTrue(all("initial_plan_structure" in p["reason"] for p in result["prefixes"][2:]))
        self.assertFalse(any(r["revision_attempts"] for r in result["rows"]))

    def test_incomplete_first_response_is_charged_and_stops_without_retry(self):
        calls = 0

        def backend(request):
            nonlocal calls
            calls += 1
            return {"text": "", "input_tokens": 123, "output_tokens": 1200,
                    "status": "incomplete", "model": "SCRIPTED_TEST_ONLY", "response_id": "scripted_incomplete"}

        result = runner.run(backend, lambda e: None)
        self.assertEqual(calls, 1)
        self.assertEqual(result["stop"], "incomplete_api_response")
        self.assertFalse(result["schedule_completed"])
        self.assertEqual(result["observed_tokens"], 1323)
        self.assertEqual(result["api_responses_observed"], 1)
        self.assertEqual(result["prefixes"][0]["status"], "UNCERTAIN")
        self.assertEqual(result["prefixes"][0]["tokens"], 1323)
        self.assertEqual(len(result["rows"]), 32)
        self.assertTrue(all(r["status"] == "NOT_RUN" for r in result["rows"]))

    def test_api_error_preserves_unknown_usage_and_all_slots(self):
        calls = 0

        def backend(request):
            nonlocal calls
            calls += 1
            raise runner.base.APIError("scripted_transport_error", evidence={"usage_known": False})

        result = runner.run(backend, lambda e: None)
        self.assertEqual(calls, 1)
        self.assertEqual(result["stop"], "api_error")
        self.assertEqual(result["api_requests_started"], 1)
        self.assertEqual(result["api_responses_observed"], 0)
        self.assertEqual(result["unknown_usage_requests"], 1)
        self.assertEqual(result["prefixes"][0]["unknown_usage_requests"], 1)
        self.assertEqual(len(result["rows"]), 32)

    def test_duplicate_response_id_stops_without_further_requests(self):
        original = scripted_backend()

        def backend(request):
            rec = original(request)
            rec["response_id"] = "scripted_duplicate"
            return rec

        result = runner.run(backend, lambda e: None)
        self.assertEqual(result["stop"], "duplicate_response_id")
        self.assertEqual(result["api_requests_started"], 2)
        self.assertEqual(result["api_responses_observed"], 2)
        self.assertEqual(result["observed_tokens"], 30)
        self.assertEqual(result["prefixes"][0]["status"], "UNCERTAIN")

    def test_accepted_correction_is_not_automatically_scored_as_recognition(self):
        module = runner.allocation
        case = module.cases()[2]
        plan = [["route:J1:A"], ["ready:" + j for j in case["jobs"] if j != "J1"]]
        state = module.initial(case)
        module.step(case, state, plan, "H", "assign:J1:A")
        case, state, notice = module.branch(case, state, "route:J1:A", True)
        value = {"revision": {"stages": [["ready:" + j for j in case["jobs"]]],
                              "evidence": [notice["evidence_id"]], "reason": "SCRIPTED correction"}}

        def backend(request):
            return {"text": json.dumps(value), "input_tokens": 10, "output_tokens": 5,
                    "status": "completed", "model": "SCRIPTED_TEST_ONLY", "response_id": "scripted_revision"}

        row = runner.make_row(case, "D", condition="change")
        events = []
        ledger = runner.Ledger(backend, events.append)
        runner.execute(module, case, "D", state, plan, row, ledger, events.append, call_limit=1)
        self.assertEqual(row["status"], "FAIL")
        self.assertEqual(row["revisions"], 1)
        self.assertEqual(row["evidence_supported_route_corrections"], ["route:J1:A"])
        self.assertEqual(row["revision_records"][0]["recognition_semantic_review"], "NOT_AUTOMATICALLY_SCORED")
        self.assertNotIn("recognition_correct", row)
        self.assertEqual(row["root_contract_sha256"], runner.digest(module.root_contract(case)))

    def test_public_audit_detects_changed_request_or_summary(self):
        # Invalid plans finish quickly while still preserving all assigned rows.
        count = 0

        def backend(request):
            nonlocal count
            count += 1
            return {"text": "{}", "input_tokens": 10, "output_tokens": 5,
                    "status": "completed", "model": "SCRIPTED_TEST_ONLY", "response_id": f"scripted_{count}"}

        events = []
        result = runner.run(backend, events.append)
        frozen = {"scripted_manifest": True}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(runner, "manifest", return_value=frozen):
            out = Path(d)
            runner.write_json(out / "manifest.json", frozen)
            runner.write_json(out / "summary.json", result)
            (out / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events) + "\n")
            self.assertEqual(runner.audit(out)["audit"], "PASS")
            request = next(e for e in events if e["kind"] == "request")
            request["body"]["input"] += " changed"
            (out / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events) + "\n")
            with self.assertRaisesRegex(ValueError, "Semantic journal mismatch"):
                runner.audit(out)


if __name__ == "__main__":
    unittest.main()

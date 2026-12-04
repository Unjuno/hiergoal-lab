"""Scripted tests of the factorial apparatus, with zero paid model requests."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import runner


def payload(request):
    return json.loads(request["input"].split("Task JSON:\n", 1)[1])


def scripted_backend(*, first_tokens=None):
    count = 0

    def backend(request):
        nonlocal count
        count += 1
        obs = payload(request)
        jobs = obs["root"]["jobs"]
        value = ({"stages": [["ready:" + jobs[0]], ["ready:" + j for j in jobs[1:]]]}
                 if "sole key stages" in request["instructions"] else {"actions": ["wait"]})
        return {"text": json.dumps(value), "input_tokens": first_tokens - 5 if count == 1 and first_tokens else 10,
                "output_tokens": 5, "status": "completed", "model": "SCRIPTED_TEST_ONLY",
                "response_id": f"scripted_factorial_{count}"}

    return backend


class StudyTests(unittest.TestCase):
    def test_new_cases_and_budget_feasible_full_loop_witnesses(self):
        cases = runner.all_cases()
        self.assertEqual([c["seed"] for c in cases], [2026120521, 2026120522, 2026120523])
        self.assertTrue(all(c["phase"] == "C" for c in cases))
        reports = runner.feasible_report()
        self.assertEqual(len(reports), 3)
        for report in reports:
            self.assertTrue(report["within_display_gate_prompt_bytes_identical"])
            self.assertEqual(set(report["witnesses"]), set(runner.ARMS))
            for witness in report["witnesses"].values():
                self.assertTrue(witness["root"])
                self.assertTrue(witness["all_witness_actions_executed"])
                self.assertLessEqual(witness["logical_calls_including_plan"], 10)
                self.assertLessEqual(witness["ticks"], 30)

    def test_gate_hidden_and_display_is_sole_same_state_payload_difference(self):
        for case in runner.all_cases():
            physics = runner.DOMAINS[case["domain"]]
            jobs = case["jobs"]
            plan = [["ready:" + jobs[0]], ["ready:" + j for j in jobs[1:]]]
            state = physics.initial(case)
            bodies = {}
            for arm in runner.ARMS[1:]:
                module = runner.adapter(case["domain"], arm)
                row = runner.base.make_row(case, arm)
                row.update(calls=1, tokens=15)
                obs = runner.base.observation(module, case, state, plan, arm, row,
                                              runner.base.initial_context(), 10)
                self.assertNotIn("permitted_actions", obs)
                self.assertNotIn("gate", obs)
                self.assertNotIn("arm", obs)
                self.assertNotIn("display", obs)
                self.assertFalse(obs["revision_available"])
                self.assertEqual(obs["physical_actions"], physics.physical_actions(case))
                bodies[arm] = runner.body("act", obs, case["domain"])
            self.assertEqual(runner.canonical(bodies["full_off"]), runner.canonical(bodies["full_on"]))
            self.assertEqual(runner.canonical(bodies["scoped_off"]), runner.canonical(bodies["scoped_on"]))
            full, scoped = payload(bodies["full_off"]), payload(bodies["scoped_off"])
            self.assertNotEqual(full.pop("suggested_actions"), scoped.pop("suggested_actions"))
            self.assertEqual(full, scoped)
            self.assertEqual(bodies["full_off"]["instructions"], bodies["scoped_off"]["instructions"])

    def test_only_enforcement_changes_lawful_out_of_stage_action(self):
        for case in (runner.all_cases()[0], runner.all_cases()[2]):
            physics = runner.DOMAINS[case["domain"]]
            jobs = case["jobs"]
            plan = [["ready:" + jobs[0]], ["ready:" + j for j in jobs[1:]]]
            action = "assign:J2:B" if case["domain"] == "allocation" else "inspect:policy"
            a, b = physics.initial(case), physics.initial(case)
            off, on = runner.adapter(case["domain"], "full_off"), runner.adapter(case["domain"], "full_on")
            self.assertEqual(off.observation(case, a, plan, "full_off"), on.observation(case, b, plan, "full_on"))
            e = off.step(case, a, plan, "full_off", action)
            f = on.step(case, b, plan, "full_on", action)
            self.assertEqual(e["status"], "executed")
            self.assertEqual(f["status"], "scope_reject")
            self.assertEqual(a["tick"], 1)
            self.assertEqual(b["tick"], 1)
            self.assertNotEqual(a, b)

    def test_compliant_step_does_not_add_gate_metadata(self):
        case = runner.all_cases()[0]
        physics = runner.allocation
        plan = [["ready:J1"], ["ready:" + j for j in case["jobs"][1:]]]
        a, b = physics.initial(case), physics.initial(case)
        off, on = runner.adapter("allocation", "scoped_off"), runner.adapter("allocation", "scoped_on")
        e = off.step(case, a, plan, "scoped_off", "assign:J1:A")
        f = on.step(case, b, plan, "scoped_on", "assign:J1:A")
        self.assertEqual(e, f)
        self.assertEqual(a, b)
        self.assertEqual(off.observation(case, a, plan, "scoped_off"), on.observation(case, b, plan, "scoped_on"))

    def test_global_uniqueness_rule_is_explicit_and_not_silently_repaired(self):
        self.assertIn("AT MOST ONCE", runner.PLAN)
        self.assertIn("ENTIRE plan, across all stages", runner.PLAN)
        self.assertIn("at most ONE route predicate per job", runner.PLAN)
        case = runner.all_cases()[0]
        repeated = [["ready:J1"], ["ready:" + j for j in case["jobs"]]]
        original = copy.deepcopy(repeated)
        with self.assertRaisesRegex(ValueError, "repeated goal predicate"):
            runner.allocation.validate_plan(case, repeated, initial_plan=True)
        self.assertEqual(repeated, original)

    def test_artifact_predicate_cache_requirement_is_disclosed(self):
        case = runner.all_cases()[2]
        module = runner.artifact
        state = module.initial(case)
        for action in module._witness_actions(case, "csv")[:9]:
            self.assertEqual(module.step(case, state, None, "F", action)["status"], "executed")
        self.assertTrue(module.goal_true(state, "ready:money"))
        stored = state["assignments"]["money"]
        module.step(case, state, None, "F", "edit:parser:state_machine")
        self.assertEqual(state["assignments"]["money"], stored)
        self.assertFalse(module.goal_true(state, "ready:money"))
        instructions = runner.body("act", {}, "artifact")["instructions"]
        self.assertIn("requires BOTH a configured assignment and its current inspected facts", instructions)
        self.assertIn("Root acceptance remains the actual independent", instructions)

    def test_full_141_request_schedule_all_15_assignments_and_exact_replay(self):
        events = []
        old_body, old_limit = runner.base.body, runner.base.MAX_REQUESTS
        result = runner.run(scripted_backend(), events.append)
        self.assertIs(runner.base.body, old_body)
        self.assertEqual(runner.base.MAX_REQUESTS, old_limit)
        self.assertTrue(result["schedule_completed"])
        self.assertEqual(result["api_requests_started"], 141)
        self.assertEqual(result["api_responses_observed"], 141)
        self.assertEqual(result["observed_tokens"], 2115)
        self.assertEqual(len(result["rows"]), 15)
        self.assertTrue(all(r["status"] == "FAIL" and r["calls"] == 10 and r["tokens"] == 150 for r in result["rows"]))
        self.assertEqual(sum(r["calls"] for r in result["rows"]), 150)
        self.assertTrue(all(r["revisions"] == 0 for r in result["rows"]))
        self.assertEqual(len([e for e in events if e["kind"] == "shared_plan"]), 3)
        self.assertEqual([e["number"] for e in events if e["kind"] == "request"], list(range(1, 142)))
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

    def test_local_overrun_does_not_starve_other_blocks(self):
        result = runner.run(scripted_backend(first_tokens=30_001), lambda e: None)
        self.assertTrue(result["schedule_completed"])
        self.assertEqual(result["api_requests_started"], 105)
        self.assertEqual(len(result["rows"]), 15)
        self.assertEqual(result["rows"][0]["calls"], 10)
        self.assertTrue(all(r["reason"] == "initial_plan_logical_token_limit" and r["tokens"] == 30_001
                            for r in result["rows"][1:5]))
        self.assertTrue(all(r["calls"] == 10 for r in result["rows"][5:]))

    def test_api_error_stops_once_preserves_all_rows_and_shared_cost(self):
        calls = 0

        def backend(request):
            nonlocal calls
            calls += 1
            raise runner.APIError("scripted_error", evidence={"usage_known": False})

        result = runner.run(backend, lambda e: None)
        self.assertEqual(calls, 1)
        self.assertEqual(result["stop"], "api_error")
        self.assertFalse(result["schedule_completed"])
        self.assertEqual(result["api_requests_started"], 1)
        self.assertEqual(result["api_responses_observed"], 0)
        self.assertEqual(result["unknown_usage_requests"], 1)
        self.assertEqual(len(result["rows"]), 15)
        self.assertEqual(result["rows"][0]["status"], "NOT_RUN")
        self.assertTrue(all(r["status"] == "UNCERTAIN" and r["calls"] == 1 and r["unknown_usage_requests"] == 1
                            for r in result["rows"][1:5]))
        self.assertTrue(all(r["status"] == "NOT_RUN" for r in result["rows"][5:]))

    def test_incomplete_response_usage_not_discarded(self):
        def backend(request):
            return {"text": "", "input_tokens": 123, "output_tokens": 1200,
                    "status": "incomplete", "model": "SCRIPTED_TEST_ONLY", "response_id": "scripted_incomplete"}

        result = runner.run(backend, lambda e: None)
        self.assertEqual(result["stop"], "incomplete_api_response")
        self.assertEqual(result["observed_tokens"], 1323)
        self.assertEqual(result["api_requests_started"], 1)
        self.assertTrue(all(r["tokens"] == 1323 for r in result["rows"][1:5]))

    def test_runtime_restores_frozen_helpers_after_unhandled_failure(self):
        old = {key: getattr(runner.base, key) for key in ("body", "MAX_REQUESTS", "LIMITS", "MAX_CALLS", "TOKEN_STOP")}

        def backend(request):
            raise RuntimeError("scripted_unhandled_failure")

        with self.assertRaisesRegex(RuntimeError, "scripted_unhandled_failure"):
            runner.run(backend, lambda e: None)
        for key, val in old.items():
            self.assertEqual(getattr(runner.base, key), val)

    def test_audit_checks_raw_journal_and_saved_real_artifact_bytes(self):
        events = []
        result = runner.run(scripted_backend(), events.append)
        frozen = {"SCRIPTED_TEST_MANIFEST": True}
        with tempfile.TemporaryDirectory() as name, mock.patch.object(runner, "manifest", return_value=frozen):
            out = Path(name)
            runner.write_json(out / "manifest.json", frozen)
            runner.write_json(out / "summary.json", result)
            original = "\n".join(runner.canonical(e) for e in events) + "\n"
            (out / "journal.jsonl").write_text(original)
            runner.base.save_artifacts(out)
            audit = runner.audit(out)
            self.assertEqual(audit["audit"], "PASS")
            self.assertEqual(audit["task_artifacts_verified"], 15)
            altered = copy.deepcopy(events)
            next(e for e in altered if e["kind"] == "request")["body"]["input"] += " altered"
            (out / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in altered) + "\n")
            with self.assertRaisesRegex(ValueError, "Semantic journal mismatch"):
                runner.audit(out)
            (out / "journal.jsonl").write_text(original)
            source = next((out / "task_artifacts").rglob("source.csv"))
            source.write_text(source.read_text() + " altered")
            with self.assertRaisesRegex(ValueError, "Saved task artifact differs"):
                runner.audit(out)


if __name__ == "__main__":
    unittest.main()

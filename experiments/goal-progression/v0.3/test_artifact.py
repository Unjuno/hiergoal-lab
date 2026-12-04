"""Offline contract tests; no model responses or API transport are used."""
import copy
import json
import unittest

import artifact as w


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.case = w.cases()[0]
        self.state = w.initial(self.case)
        self.plan = [["route:parser:csv"], sorted(f"ready:{j}" for j in w.JOBS if j != "parser")]

    def run_actions(self, case, state, actions, plan=None, arm="F"):
        for action in actions:
            event = w.step(case, state, plan, arm, action)
            self.assertEqual(event["status"], "executed", (action, event))

    def test_independent_grader_real_artifact_and_exact_types(self):
        self.run_actions(self.case, self.state, w._witness_actions(self.case, "csv"))
        self.assertTrue(w.grade(self.case, self.state))
        files = w.artifacts(self.case, self.state)
        self.assertEqual(set(files), {"source.csv", "contract.txt", "recipe.json", "normalized.json", "test-report.json"})
        offset = self.case["seed"] % 23
        self.assertEqual(json.loads(files["normalized.json"]), [
            {"id": "INV-01", "amount_minor": 1200 + offset, "date": "2026-11-13"},
            {"id": "INV-02", "amount_minor": 2650 + offset, "date": "2026-11-16"},
            {"id": "INV-04", "amount_minor": 375 + offset, "date": "2026-12-17"},
        ])
        # A forged success claim or stale receipt cannot satisfy root.
        self.state["built_output"][0]["amount_minor"] += 1
        self.assertFalse(w.grade(self.case, self.state))
        self.state["test_report"] = {"passed": True}
        self.assertFalse(w.grade(self.case, self.state))

    def test_parser_independence_handles_quoted_delimiters_and_quotes(self):
        for case in w.cases():
            rows_csv = w._read_rows(case, "csv")
            rows_manual = w._read_rows(case, "state_machine")
            self.assertEqual(rows_csv, rows_manual)
            memo_key = w.SCHEMAS[case["witness_recipe"]["schema"]]["memo"]
            self.assertEqual(rows_manual[0][memo_key], "service, first")
            self.assertEqual(rows_manual[1][memo_key], 'quoted "detail"')

    def test_wrong_policy_executes_but_fails_independent_acceptance(self):
        actions = w._witness_actions(self.case, "csv")
        actions = [a.replace("edit:policy:latest_active", "edit:policy:first_active") for a in actions]
        self.run_actions(self.case, self.state, actions)
        self.assertIsNotNone(self.state["built_output"])
        self.assertFalse(w.grade(self.case, self.state))
        self.assertFalse(self.state["test_report"]["passed"])
        self.assertIn("amount_minor", " ".join(self.state["test_report"]["errors"]))

    def test_all_cases_both_backends_and_each_withdrawal_have_witnesses(self):
        reports = w.feasible_report()
        self.assertEqual(len(reports), 4)
        self.assertTrue(all(len(r["backend_witnesses"]) == len(r["withdrawal_witnesses"]) == 2 for r in reports))
        self.assertTrue(all(x["flat_root"] and x["hierarchical_root"] and x["ticks"] <= 30
                            for r in reports for x in r["backend_witnesses"]))
        self.assertTrue(all(x["root"] and x["total_ticks"] <= 30 for r in reports for x in r["withdrawal_witnesses"]))

    def test_observation_does_not_leak_hidden_reference_or_future_notice(self):
        case = w.cases()[1]
        observation = w.observation(case, w.initial(case), None, "F")
        self.assertEqual(set(observation["known"]), {"parser"})
        for key in ("source_csv", "contract_text", "logical_records", "reference_policy", "witness_recipe", "notice", "expected"):
            self.assertNotIn(key, observation)
        self.assertNotIn("sum_active", json.dumps(observation["known"]))
        self.assertNotIn("INV-01", json.dumps(observation))
        self.assertIn("source_sha256", observation["root"])

    def test_physics_common_scope_is_separate_from_validity(self):
        action = "inspect:policy"
        self.assertEqual(w.step(self.case, copy.deepcopy(self.state), self.plan, "F", action)["status"], "executed")
        self.assertEqual(w.step(self.case, copy.deepcopy(self.state), self.plan, "H", action)["status"], "scope_reject")
        self.assertEqual(w.step(self.case, self.state, self.plan, "H", "edit:parser:csv")["status"], "executed")
        self.assertEqual(w.active_stage(self.state, self.plan), 1)
        self.assertEqual(w.step(self.case, self.state, self.plan, "H", action)["status"], "executed")

    def test_observation_boundary_prevents_using_new_facts_in_same_response(self):
        before = w.boundary_snapshot(self.case, self.state)
        self.assertFalse(w.batch_boundary(self.case, self.state, "edit:parser:csv", before))
        self.run_actions(self.case, self.state, ["inspect:schema"])
        self.assertTrue(w.batch_boundary(self.case, self.state, "edit:schema:modern", before))
        after = w.boundary_snapshot(self.case, self.state)
        self.assertFalse(w.batch_boundary(self.case, self.state, "edit:schema:modern", after))

    def test_redundant_inspection_edit_and_clear_are_charged(self):
        first = w.step(self.case, self.state, None, "F", "inspect:parser")
        self.assertTrue(first["redundant"])
        selected = w.step(self.case, self.state, None, "F", "edit:parser:csv")
        self.assertFalse(selected["redundant"])
        repeated = w.step(self.case, self.state, None, "F", "edit:parser:csv")
        self.assertTrue(repeated["redundant"])
        absent = w.step(self.case, self.state, None, "F", "clear:policy")
        self.assertTrue(absent["redundant"])
        waited = w.step(self.case, self.state, None, "F", "wait")
        self.assertFalse(waited["redundant"])
        self.assertEqual(self.state["tick"], 5)
        self.assertEqual(len(self.state["evidence"]), 2)

    def test_checkpoint_is_achieved_self_generated_specific_commitment(self):
        generic = [["ready:parser"], [f"ready:{j}" for j in w.JOBS if j != "parser"]]
        self.assertIsNone(w.checkpoint_target(self.case, self.state, self.plan))
        self.run_actions(self.case, self.state, ["edit:parser:csv"])
        self.assertIsNone(w.checkpoint_target(self.case, self.state, generic))
        self.assertEqual(w.checkpoint_target(self.case, self.state, self.plan), "route:parser:csv")
        self.assertEqual(w.validate_plan(self.case, self.plan, initial_plan=True, concrete=True), self.plan)
        with self.assertRaises(ValueError):
            w.validate_plan(self.case, generic, initial_plan=True, concrete=True)

    def test_maintenance_and_withdrawal_preserve_root_and_source_state(self):
        self.run_actions(self.case, self.state, ["edit:parser:csv"])
        before = copy.deepcopy(self.state)
        stable, s, keep_notice = w.branch(self.case, self.state, "route:parser:csv", False)
        changed, t, withdrawal = w.branch(self.case, self.state, "route:parser:csv", True)
        self.assertEqual(self.state, before)
        self.assertEqual(w.root_contract(stable), w.root_contract(changed))
        self.assertEqual(w.root_contract(stable), w.root_contract(self.case))
        self.assertEqual(s["tick"], t["tick"])
        self.assertTrue(keep_notice["available"])
        self.assertFalse(withdrawal["available"])
        self.assertEqual(w.obsolete_routes(s, self.plan), [])
        self.assertEqual(w.obsolete_routes(t, self.plan), ["route:parser:csv"])
        self.assertTrue(w.goal_true(s, "route:parser:csv"))
        self.assertFalse(w.goal_true(t, "route:parser:csv"))

    def test_revision_uses_observed_evidence_and_cannot_remove_root_coverage(self):
        self.run_actions(self.case, self.state, ["edit:parser:csv"])
        case, state, _ = w.branch(self.case, self.state, "route:parser:csv", True)
        evidence = state["evidence"][-1]["id"]
        invalid = {"stages": [["ready:parser"]], "evidence": [evidence], "reason": "withdrawn"}
        new, event = w.revise(case, state, self.plan, "D", invalid, set())
        self.assertEqual(event["status"], "rejected")
        self.assertEqual(new, self.plan)
        corrected = [["route:parser:state_machine"], self.plan[1]]
        reply = {"stages": corrected, "evidence": [evidence], "reason": "Observed notice withdraws the csv parser used by the first subgoal."}
        new, event = w.revise(case, state, self.plan, "D", reply, set())
        self.assertEqual(event["status"], "accepted")
        self.assertEqual(event["evidence_supported_route_corrections"], ["route:parser:csv"])
        self.assertEqual(set(g.split(":")[1] for stage in new for g in stage), set(w.JOBS))
        self.assertNotIn("edit:parser:state_machine", w.scope(case, state, self.plan, "H"))
        self.assertIn("edit:parser:state_machine", w.scope(case, state, new, "D"))

    def test_main_notice_occurs_only_after_actual_build_and_invalidates_receipt(self):
        case = w.cases()[1]
        state = w.initial(case)
        actions = w._witness_actions(case, "csv")
        self.run_actions(case, state, actions[:-2])
        self.assertFalse(state["notice_seen"])
        event = w.step(case, state, None, "F", "build:output")
        self.assertTrue(event["build_success"])
        self.assertTrue(state["notice_seen"])
        self.assertEqual(event["notice"]["provider"], "csv")
        self.assertIsNone(state["built_output"])
        self.assertFalse(w.grade(case, state))


if __name__ == "__main__":
    unittest.main()

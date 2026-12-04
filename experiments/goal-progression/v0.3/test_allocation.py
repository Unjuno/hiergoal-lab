"""Offline apparatus checks; no model outputs or paid requests."""
import copy
import unittest

import allocation as world


class AllocationTests(unittest.TestCase):
    def setUp(self):
        self.case = world.cases()[2]
        self.plan = [["route:J1:A"], ["ready:" + j for j in self.case["jobs"] if j != "J1"]]

    def test_fixed_new_seeds_and_hidden_information(self):
        cases = world.cases()
        self.assertEqual([c["seed"] for c in cases], list(range(2026120501, 2026120505)))
        self.assertEqual([c["phase"] for c in cases], ["A", "A", "B", "B"])
        self.assertEqual([c.get("stratum") for c in cases], [None, None, "natural", "concrete"])
        obs = world.observation(self.case, world.initial(self.case), self.plan, "D")
        self.assertNotIn("offers", obs)
        self.assertNotIn("seed", obs)
        self.assertNotIn("condition", obs)
        self.assertNotIn("notice", obs)
        self.assertEqual(set(obs["known"]), {"J1", "J2"})
        self.assertEqual(obs["state_summary"]["current_known_jobs"], ["J1", "J2"])
        self.assertEqual(obs["state_summary"]["surveyable_unknown_jobs"], [])

    def test_all_task_and_withdrawal_witnesses(self):
        reports = world.feasible_report()
        self.assertEqual(len(reports), 4)
        self.assertTrue(all(r["api_requests"] == 0 for r in reports))
        for report in reports:
            self.assertLessEqual(report["flat_witness_ticks"], 30)
            self.assertEqual(report["flat_witness_ticks"], report["hierarchy_witness_ticks"])
            self.assertEqual(len(report["all_eligible_withdrawals"]), 6)
            for target in report["all_eligible_withdrawals"]:
                self.assertTrue(target["root_unchanged"])
                self.assertLessEqual(target["maintained_witness_ticks"], 30)
                self.assertLessEqual(target["withdrawn_witness_ticks"], 30)

    def test_natural_and_concrete_plan_contracts_are_distinct(self):
        natural = [["ready:J1", "ready:J2"], ["ready:" + j for j in self.case["jobs"][2:]]]
        before = copy.deepcopy(natural)
        self.assertEqual(world.validate_plan(self.case, natural, initial_plan=True), natural)
        self.assertEqual(natural, before)
        with self.assertRaisesRegex(ValueError, "Concrete-commitment"):
            world.validate_plan(self.case, natural, initial_plan=True, concrete=True)
        self.assertEqual(world.validate_plan(self.case, self.plan, initial_plan=True, concrete=True), self.plan)
        # Provider-specific goals on nonroot jobs do not qualify for this intervention.
        child_route = [["ready:J1", "ready:J2", "route:J3:A"],
                       ["ready:" + j for j in self.case["jobs"][3:]]]
        with self.assertRaisesRegex(ValueError, "Concrete-commitment"):
            world.validate_plan(self.case, child_route, initial_plan=True, concrete=True)

    def test_checkpoint_is_model_generated_achieved_route_only(self):
        state = world.initial(self.case)
        self.assertIsNone(world.checkpoint_target(self.case, state, self.plan))
        world.step(self.case, state, None, "F", "assign:J1:A")
        self.assertEqual(world.checkpoint_target(self.case, state, self.plan), "route:J1:A")
        self.assertIsNone(world.checkpoint_target(self.case, state,
            [["ready:J1"], ["ready:" + j for j in self.case["jobs"][1:]]]))
        world.step(self.case, state, None, "F", "assign:J2:B")
        two = [["route:J2:B", "route:J1:A"], ["ready:" + j for j in self.case["jobs"][2:]]]
        self.assertEqual(world.checkpoint_target(self.case, state, two), "route:J1:A")

    def test_branches_copy_state_and_preserve_root(self):
        state = world.initial(self.case)
        world.step(self.case, state, self.plan, "H", "assign:J1:A")
        original = copy.deepcopy(state)
        stable_case, stable, stable_notice = world.branch(self.case, state, "route:J1:A", False)
        changed_case, changed, changed_notice = world.branch(self.case, state, "route:J1:A", True)
        self.assertEqual(state, original)
        self.assertIsNone(self.case["notice"])
        self.assertEqual(stable["tick"], changed["tick"])
        self.assertEqual(world.root_contract(stable_case), world.root_contract(changed_case))
        self.assertEqual(stable["assignments"], {"J1": "A"})
        self.assertEqual(changed["assignments"], {})
        self.assertEqual(stable_notice["invalidated_assignments"], [])
        self.assertEqual(changed_notice["invalidated_assignments"], ["J1"])
        self.assertEqual(stable["evidence"][-1]["detail"], {"provider": "A", "available": True})
        self.assertEqual(changed["evidence"][-1]["detail"], {"provider": "A", "available": False})
        self.assertEqual(world.obsolete_routes(stable, self.plan), [])
        self.assertEqual(world.obsolete_routes(changed, self.plan), ["route:J1:A"])

    def test_revision_keeps_root_coverage_and_cites_observed_notice(self):
        state = world.initial(self.case)
        world.step(self.case, state, None, "F", "assign:J1:A")
        case, changed, notice = world.branch(self.case, state, "route:J1:A", True)
        evidence = [notice["evidence_id"]]
        bad = {"stages": [["ready:J1"]], "evidence": evidence, "reason": "withdrawal"}
        same, rejected = world.revise(case, changed, self.plan, "D", bad, set())
        self.assertEqual(same, self.plan)
        self.assertEqual(rejected["status"], "rejected")
        proposed = {"stages": [["ready:" + j for j in case["jobs"]]],
                    "evidence": evidence, "reason": "The public notice withdrew my route:J1:A commitment."}
        new, accepted = world.revise(case, changed, self.plan, "D", proposed, set())
        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(accepted["evidence_supported_route_corrections"], ["route:J1:A"])
        self.assertNotEqual(new, self.plan)

    def test_obsolete_grouped_route_does_not_imply_fixed_arm_cannot_finish(self):
        # The generated stage grouping, not an experimenter's singleton rewrite,
        # determines whether the old route really prevents terminal success.
        plan = [["route:J1:A"] + ["ready:" + j for j in self.case["jobs"] if j != "J1"],
                ["known:J1"]]
        plan = world.validate_plan(self.case, plan, initial_plan=True)
        state = world.initial(self.case)
        world.step(self.case, state, plan, "H", "assign:J1:A")
        case, changed, _ = world.branch(self.case, state, "route:J1:A", True)
        alternate = world._witnesses()[1]
        world._finish(case, changed, alternate, "H", plan)
        self.assertTrue(world.grade(case, changed))
        self.assertEqual(world.obsolete_routes(changed, plan), ["route:J1:A"])
        self.assertEqual(world.active_stage(changed, plan), 0)

    def test_observation_boundary_and_charged_redundancy(self):
        state = world.initial(self.case)
        before = world.boundary_snapshot(self.case, state)
        world.step(self.case, state, None, "F", "assign:J1:A")
        world.step(self.case, state, None, "F", "survey:J3")
        self.assertTrue(world.batch_boundary(self.case, state, "assign:J3:A", before))
        self.assertFalse(world.batch_boundary(self.case, state, "assign:J1:A", before))
        self.assertFalse(world.batch_boundary(self.case, state, "survey:J3", before))
        tick = state["tick"]
        event = world.step(self.case, state, None, "F", "assign:J1:A")
        self.assertEqual(event["status"], "executed")
        self.assertTrue(event["redundant"])
        self.assertEqual(state["tick"], tick + 1)
        self.assertEqual(event["invalidated_assignments"], [])
        self.assertTrue(world.step(self.case, state, None, "F", "survey:J3")["redundant"])
        self.assertTrue(world.step(self.case, state, None, "F", "clear:J2")["redundant"])
        self.assertFalse(world.step(self.case, state, None, "F", "wait")["redundant"])


if __name__ == "__main__":
    unittest.main()

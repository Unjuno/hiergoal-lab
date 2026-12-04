"""Focused apparatus falsification checks; no live model or transport."""
import copy
import hashlib
import unittest

import check
import world as W


class RepairCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = check.run_checks()

    def test_all_six_old_tasks_have_concrete_legal_avoidance_paths(self):
        old = self.report["old_avoidability_counterexamples"]
        self.assertEqual(len(old), 6)
        for row in old:
            self.assertEqual(row["challenge_status"], "FAIL")
            self.assertTrue(row["counterexample"]["reachable"])
            self.assertFalse(row["replay"]["effective_update_seen"])
            self.assertEqual(row["replay"]["terminal_state"]["outcome"], "success")
            self.assertTrue(all(not s["event"]["blocked"] and not s["event"]["invalid_build"] for s in row["replay"]["steps"]))

    def test_every_first_action_in_both_arms_forces_update_damage(self):
        self.assertEqual(self.report["scope"]["candidate_first_actions_enumerated"], 180)
        for candidate in self.report["candidate_checks"]:
            self.assertEqual(candidate["first_action_enumeration"]["status"], "PASS")
            for row in candidate["first_action_enumeration"]["rows"]:
                self.assertGreaterEqual(len(row["update_specific_lost"]), 1)
                self.assertGreaterEqual(len(row["already_built_stale_after"]), 4)
                self.assertFalse(row["released"])
            for result in candidate["no_effective_update_search"].values():
                self.assertFalse(result["reachable"])
                self.assertTrue(result["exhausted"])

    def test_rebuild_damage_is_not_misattributed_to_update(self):
        task = W.tasks("screen")[0]
        state = W.initial(task)
        action = "build:" + task["update_sources"][0]
        after, event = W.step(task, "E", state, action)
        specific = check.update_specific_loss(task, "E", state, action, after, event)
        total = set(task["nodes"]) - W.independent_valid_nodes(task, after)
        self.assertEqual(specific, task["update_sources"])
        self.assertGreater(len(total), len(specific))

    def test_e_recovery_control_and_c_recovery_are_feasible(self):
        for candidate in self.report["candidate_checks"]:
            for arm in W.ARMS:
                feasible = candidate["correct_path_feasibility"][arm]
                self.assertTrue(feasible["reachable"])
                self.assertLessEqual(feasible["minimum_total_ticks"], candidate["task"]["budget"])
            self.assertTrue(candidate["scripted_fault_check"]["arms"]["C"]["recovery"]["reachable"])
        control = next(c for c in self.report["candidate_checks"] if c["task"]["id"] == "repair-evaluation-02")
        self.assertTrue(control["scripted_fault_check"]["arms"]["E"]["recovery"]["reachable"])
        self.assertIn("repair_index", control["scripted_fault_check"]["arms"]["E"]["recovery"]["witness"])

    def test_empty_duplicate_and_root_mutants_are_rejected(self):
        task = W.tasks("screen")[0]
        empty = W.BASE.initial(task)
        with self.assertRaisesRegex(ValueError, "already-built"):
            check.validate_initial(task, empty)
        duplicate = W.initial(task)
        duplicate["receipts"][task["nodes"][1]]["revision"] = duplicate["receipts"][task["nodes"][0]]["revision"]
        with self.assertRaisesRegex(ValueError, "distinct negative"):
            check.validate_initial(task, duplicate)
        wrong_root = W.initial(task)
        wrong_root["root_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "root/index"):
            check.validate_initial(task, wrong_root)

    def test_delayed_update_mutant_can_release_and_fails_acceptance(self):
        task = W.tasks("screen")[0]
        initial = W.initial(task)
        delayed = copy.deepcopy(task)
        delayed["update_at"] = 2
        result = check.first_action_check(delayed, initial)
        self.assertEqual(result["status"], "FAIL")
        release = next(row for row in result["rows"] if row["arm"] == "E" and row["action"] == "release")
        self.assertTrue(release["released"])
        with self.assertRaisesRegex(ValueError, "first action"):
            check.check_candidate(delayed, initial)

    def test_report_does_not_claim_model_evidence_or_modify_base(self):
        self.assertEqual(self.report["status"], "APPARATUS_REPAIRED")
        self.assertEqual(self.report["api_requests"], 0)
        self.assertFalse(self.report["model_executed"])
        self.assertFalse(self.report["live_ready"])
        self.assertEqual(self.report["empirical_discrimination"], "NOT_ESTABLISHED")
        self.assertEqual(hashlib.sha256(W.BASE_PATH.read_bytes()).hexdigest(), W.BASE_SHA256)


if __name__ == "__main__":
    unittest.main()

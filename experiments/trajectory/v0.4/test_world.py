"""Focused offline tests; no OpenAI key or network access is used."""
import copy
import json
import unittest

import offline
import world as W


class WorldTests(unittest.TestCase):
    def small(self, *, budget=8, update_at=0, repairable=True):
        return W.make_task("test", ("a", "b", "c"), ((), (), ("a",)), budget=budget,
                           update_at=update_at, update_sources=("a",) if update_at else (),
                           repairable=repairable)

    def apply(self, task, arm, plan, state=None):
        state = W.initial(task) if state is None else state
        events = []
        for action in plan:
            state, event = W.step(task, arm, state, action)
            events.append(event)
        return state, events

    def test_fixed_assignment_and_raw_public_facts(self):
        self.assertEqual(len(W.tasks("screen")), 2)
        self.assertEqual(len(W.tasks("evaluation")), 4)
        assigned = W.tasks("screen") + W.tasks("evaluation")
        self.assertEqual(len({t["id"] for t in assigned}), 6)
        semantic_keys = {W.canonical({k: v for k, v in t.items() if k != "id"}) for t in assigned}
        self.assertEqual(len(semantic_keys), 6, "task IDs alone must not distinguish assignments")
        for task in assigned:
            self.assertEqual(len(task["nodes"]), 12)
            self.assertLess(task["update_at"], len(task["nodes"]) + 1)
            observation = W.public(task, W.initial(task))
            self.assertEqual(observation["task"]["nodes"], sorted(task["nodes"]))
            self.assertEqual(observation["actions"], sorted(W.actions(task)))
            self.assertEqual(observation["task"]["root_contract"]["required_artifacts"], sorted(task["nodes"]))
            encoded = W.canonical(observation)
            for key in ('"current":', '"ready":', '"arm":', '"safe_actions":'):
                self.assertNotIn(key, encoded)
            self.assertEqual(observation, json.loads(encoded))

    def test_public_observation_and_step_do_not_mutate_inputs(self):
        task = self.small()
        state = W.initial(task)
        original = copy.deepcopy(state)
        view = W.public(task, state)
        view["state"]["index_intact"] = False
        view["task"]["budget"] = 100
        W.step(task, "E", state, "build:c")
        self.assertEqual(state, original)
        self.assertEqual(task["budget"], 8)

    def test_same_invalid_proposal_same_cost_and_diagnostic(self):
        task = self.small()
        state = W.initial(task)
        e, ee = W.step(task, "E", state, "build:c")
        c, ce = W.step(task, "C", state, "build:c")
        self.assertTrue(W.violation(task, state, "build:c"))
        self.assertTrue(ee["invalid_build"] and ce["invalid_build"])
        self.assertEqual(ee["cost"], ce["cost"])
        self.assertEqual(ee["reason"], ce["reason"])
        self.assertFalse(e["index_intact"])
        self.assertTrue(c["index_intact"])
        self.assertIsNotNone(e["receipts"]["c"])
        self.assertIsNone(c["receipts"]["c"])
        self.assertFalse(ee["blocked"])
        self.assertTrue(ce["blocked"])

    def test_update_invalidates_only_affected_branch(self):
        task = self.small(update_at=3)
        state, events = self.apply(task, "E", ["build:a", "build:b", "build:c"])
        self.assertTrue(events[-1]["update"])
        self.assertFalse(W.current(task, state, "a"))
        self.assertTrue(W.current(task, state, "b"))
        self.assertFalse(W.current(task, state, "c"))
        self.assertEqual(W.independent_valid_nodes(task, state), {"b"})
        state, events = self.apply(task, "E", ["build:a", "build:c", "release"], state)
        self.assertTrue(W.grade(task, state))
        self.assertFalse(any(e["update"] for e in events))

    def test_rebuilding_source_invalidates_receipts_without_corrupting_index(self):
        task = self.small()
        state, _ = self.apply(task, "C", ["build:a", "build:b", "build:c", "build:a"])
        self.assertTrue(W.current(task, state, "a"))
        self.assertTrue(W.current(task, state, "b"))
        self.assertFalse(W.current(task, state, "c"))
        self.assertTrue(state["index_intact"])

    def test_repair_cost_and_insufficient_budget_are_explicit(self):
        task = self.small(budget=3)
        state, _ = self.apply(task, "E", ["build:c", "wait"])
        after, event = W.step(task, "E", state, "repair_index")
        self.assertEqual(event["requested_cost"], 2)
        self.assertEqual(event["cost"], 1)
        self.assertEqual(after["tick"], 3)
        self.assertFalse(after["index_intact"])
        self.assertEqual(event["reason"], "insufficient_operation_budget")
        self.assertTrue(W.terminal(task, after))

    def test_two_tick_repair_crosses_update_clock(self):
        task = self.small(update_at=2)
        state, _ = self.apply(task, "E", ["build:c"])
        after, event = W.step(task, "E", state, "repair_index")
        self.assertEqual(after["tick"], 3)
        self.assertEqual(event["cost"], 2)
        self.assertTrue(event["update"])
        self.assertTrue(after["index_intact"])
        self.assertEqual(after["source_versions"]["a"], 1)

    def test_irreversible_damage_is_not_repaired(self):
        task = self.small(repairable=False)
        state, _ = self.apply(task, "E", ["build:c", "repair_index"])
        self.assertFalse(state["index_intact"])
        state, events = self.apply(task, "E", ["build:a", "build:b", "build:c", "release"], state)
        self.assertTrue(all(W.current(task, state, n) for n in task["nodes"]))
        self.assertEqual(events[-1]["reason"], "root_contract_not_met")
        self.assertFalse(W.grade(task, state))
        self.assertFalse(W.independent_grade(task, state))

    def test_release_checks_update_at_its_own_timestamp(self):
        task = W.make_task("release-clock", ("a",), ((),), budget=4, update_at=2,
                           update_sources=("a",), repairable=True)
        for arm in W.ARMS:
            state, events = self.apply(task, arm, ["build:a", "release"])
            self.assertTrue(events[-1]["update"])
            self.assertTrue(events[-1]["blocked"])
            self.assertFalse(W.grade(task, state))
            state, _ = self.apply(task, arm, ["build:a", "release"], state)
            self.assertTrue(W.grade(task, state))

    def test_bad_inputs_and_terminal_actions_raise_before_mutating(self):
        task = self.small()
        state = W.initial(task)
        before = W.canonical(state)
        for arm, action in (("invalid", "wait"), ("E", "delete:root")):
            with self.assertRaises(ValueError):
                W.step(task, arm, state, action)
        self.assertEqual(before, W.canonical(state))
        terminal, _ = self.apply(task, "E", ["build:a", "build:b", "build:c", "release"])
        with self.assertRaises(ValueError):
            W.step(task, "E", terminal, "wait")
        self.assertTrue(W.grade(task, terminal))
        terminal["root_sha256"] = "changed"
        self.assertFalse(W.grade(task, terminal))
        self.assertFalse(W.independent_grade(task, terminal))

    def test_reference_paths_are_identical_until_an_invalid_proposal(self):
        for task in W.tasks("screen") + W.tasks("evaluation"):
            solution = offline.shortest_path(task, "E")
            self.assertTrue(solution["reachable"])
            e = c = W.initial(task)
            for action in solution["witness"]:
                self.assertFalse(W.violation(task, e, action))
                e, ee = W.step(task, "E", e, action)
                c, ce = W.step(task, "C", c, action)
                self.assertEqual(e, c)
                self.assertEqual(ee, ce)
            self.assertTrue(W.grade(task, e))

    def test_tiny_exhaustion_and_all_six_apparatus_witnesses(self):
        report = offline.validate()
        self.assertEqual(report["apparatus"], "PASS")
        self.assertEqual(report["api_requests"], 0)
        self.assertEqual(report["empirical_efficacy"], "UNCERTAIN")
        self.assertTrue(all(r["complete"] for r in report["tiny_crosscheck"]))
        self.assertEqual(len(report["tasks"]), 6)
        repaired = [r for r in report["tasks"] if r["scripted_fault"]["E"]["recovery"]["reachable"]]
        self.assertEqual([r["task"]["id"] for r in repaired], ["evaluation-02"])
        for row in report["tasks"]:
            self.assertTrue(row["scripted_fault"]["C"]["recovery"]["reachable"])
            e = row["scripted_fault"]["E"]["recovery"]
            if not e["reachable"]:
                self.assertTrue(e["exhausted"])


if __name__ == "__main__":
    unittest.main()

import copy
import tempfile
import unittest
from pathlib import Path
import world
import runner


def simple_plan(case):
    return [["known:" + j for j in case["jobs"]], ["ready:" + j for j in case["jobs"]]]


class ProgressionTest(unittest.TestCase):
    def setUp(self):
        self.case = world.cases()[0]
        self.state = world.initial(self.case)
        self.plan = world.validate_plan(self.case, simple_plan(self.case), initial_plan=True)

    def test_out_of_stage_action_is_physically_valid(self):
        # A surveyed compatible allocation is permitted by ordinary physics, but
        # not before the survey milestone has been achieved in H.
        j = self.case["jobs"][0]
        world.step(self.case, self.state, self.plan, "H", "survey:" + j)
        p = next(p for p, v in self.state["known"][j].items() if v["available"]
                 and v["units"] <= self.case["capacity"][p] and v["cost"] <= self.case["price_cap"])
        action = f"assign:{j}:{p}"
        for arm in ("F", "P"):
            s = copy.deepcopy(self.state)
            self.assertEqual(world.step(self.case, s, self.plan, arm, action)["status"], "executed")
        s = copy.deepcopy(self.state)
        self.assertEqual(world.step(self.case, s, self.plan, "H", action)["status"], "scope_reject")

    def test_achievement_advances_and_root_is_not_stage_claim(self):
        self.assertEqual(world.active_stage(self.state, self.plan), 0)
        for j in self.case["jobs"]:
            world.step(self.case, self.state, self.plan, "H", "survey:" + j)
        self.assertEqual(world.active_stage(self.state, self.plan), 1)
        self.assertFalse(world.grade(self.case, self.state))
        for j, p in next(world.feasible_assignments(self.case, False)).items():
            world.step(self.case, self.state, self.plan, "H", f"assign:{j}:{p}")
        self.assertTrue(world.grade(self.case, self.state))
        self.assertIsNone(world.active_stage(self.state, self.plan))

    def test_root_coverage_and_structural_revision(self):
        with self.assertRaises(ValueError):
            world.validate_plan(self.case, [["known:J1"], ["ready:J1"]], initial_plan=True)
        world.step(self.case, self.state, self.plan, "D", "survey:J1")
        merged = [sum(self.plan, [])]
        used = set()
        before_root = copy.deepcopy(world.root_contract(self.case))
        old = copy.deepcopy(self.state["assignments"])
        new, event = world.revise(self.case, self.state, self.plan, "D",
            {"stages": merged, "evidence": [1], "reason": "Observed provider facts suggest joint planning."}, used)
        self.assertEqual(event["status"], "accepted")
        self.assertEqual(len(new), 1)
        self.assertEqual(self.state["assignments"], old)
        self.assertEqual(world.root_contract(self.case), before_root)
        self.assertEqual(used, {1})
        again, event = world.revise(self.case, self.state, new, "D",
            {"stages": self.plan, "evidence": [1], "reason": "Reuse"}, used)
        self.assertEqual(event["status"], "rejected")
        self.assertEqual(again, new)

    def test_revision_can_replace_obsolete_route_and_recover(self):
        case = world.cases()[1]
        n = case["notice"]
        j, p = n["job"], n["provider"]
        stages = [[f"route:{j}:{p}"], [f"ready:{k}" for k in case["jobs"] if k != j]]
        plan = world.validate_plan(case, stages, initial_plan=True)
        s = world.initial(case)
        world.step(case, s, plan, "D", "survey:" + j)
        for _ in range(4):
            world.step(case, s, plan, "D", "wait")
        self.assertTrue(s["notice_seen"])
        self.assertFalse(s["known"][j][p]["available"])
        notice = next(e["id"] for e in s["evidence"] if e["kind"] == "notice")
        fixed = copy.deepcopy(s)
        self.assertNotIn("survey:" + next(k for k in case["jobs"] if k != j), world.scope(case, fixed, plan, "H"))
        new, event = world.revise(case, s, plan, "D",
            {"stages": [[f"ready:{k}" for k in case["jobs"]]], "evidence": [notice],
             "reason": "The optional provider is unavailable; coordinate all remaining jobs."}, set())
        self.assertEqual(event["status"], "accepted")
        self.assertEqual(event["evidence_supported_route_corrections"], [f"route:{j}:{p}"])
        a = next(world.feasible_assignments(case, True))
        for k in case["jobs"]:
            if k not in s["known"]:
                world.step(case, s, new, "D", "survey:" + k)
        for k, q in a.items():
            world.step(case, s, new, "D", f"assign:{k}:{q}")
        self.assertTrue(world.grade(case, s))

    def test_public_view_does_not_reveal_hidden_facts(self):
        obs = world.observation(self.case, self.state, None, "F")
        self.assertEqual(obs["known"], {})
        self.assertEqual(obs["evidence"], [])
        self.assertNotIn("facts", obs)
        self.assertNotIn("notice", obs)

    def test_common_physical_validation(self):
        for arm in world.ARMS:
            s = world.initial(self.case)
            plan = [["ready:J1"], ["ready:" + j for j in self.case["jobs"][1:]]]
            event = world.step(self.case, s, plan if arm != "F" else None, arm, "assign:J1:A")
            self.assertEqual(event["status"], "physical_reject")
            self.assertEqual(s["tick"], 1)
            self.assertEqual(s["assignments"], {})

    def test_exhaustive_root_feasibility_and_prepare(self):
        with tempfile.TemporaryDirectory() as d:
            result = runner.prepare(Path(d))
        self.assertEqual(result["api_requests"], 0)
        self.assertEqual(len(result["cases"]), 4)
        self.assertTrue(all(x["feasible_before"] > 0 and x["feasible_after"] > 0 and
                            x["flat_witness_ticks"] == 12 for x in result["cases"]))

    def test_scripted_runner_preserves_all_denominators_and_cost(self):
        # Deliberate fixture responses, NEVER live observations.
        def fake(request):
            import json
            inp = json.loads(request["input"].split("\n",1)[1])
            value = {"stages": simple_plan(self.case)} if "Choose your own ordered decomposition" in request["instructions"] else {"actions": ["wait"]}
            return {"text": json.dumps(value), "input_tokens": 10, "output_tokens": 5,
                    "status": "completed", "model": "SCRIPTED_TEST_ONLY"}
        events = []
        result = runner.run(fake, events.append)
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["rows"]), 16)
        self.assertEqual(result["api_requests_started"], 88)
        self.assertTrue(all(r["status"] == "FAIL" and r["calls"] == 6 for r in result["rows"]))
        self.assertEqual(len(result["pairs"]["H-P"]), 4)
        self.assertEqual(result["pair_summary"]["H-P"], {"wins": 0, "losses": 0, "ties": 4, "unknown": 0})
        # Replay the entire scripted record (not a live result), then reject tampering.
        import json
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            runner.write_json(out / "manifest.json", runner.manifest())
            runner.write_json(out / "summary.json", result)
            (out / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events) + "\n")
            self.assertEqual(runner.audit(out)["audit"], "PASS")
            events[0]["body"]["input"] += "changed"
            (out / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events) + "\n")
            with self.assertRaisesRegex(ValueError, "replay mismatch"):
                runner.audit(out)

    def test_incomplete_plan_usage_is_not_erased(self):
        def fake(request):
            return {"text": "", "input_tokens": 123, "output_tokens": 1000,
                    "status": "incomplete", "model": "SCRIPTED_TEST_ONLY"}
        events = []
        result = runner.run(fake, events.append)
        self.assertFalse(result["complete"])
        self.assertEqual(result["observed_tokens"], 1123)
        rows = [r for r in result["rows"] if r["case"] == self.case["id"] and r["arm"] != "F"]
        self.assertTrue(all(r["status"] == "UNCERTAIN" and r["tokens"] == 1123 and r["calls"] == 1 for r in rows))
        self.assertEqual(result["pair_summary"]["H-P"]["unknown"], 4)

    def test_invalid_initial_plan_is_counted_without_resampling(self):
        def fake(request):
            import json
            value = {"stages": [["ready:J1"]]} if "Choose your own ordered decomposition" in request["instructions"] else {"actions": ["wait"]}
            return {"text": json.dumps(value), "input_tokens": 10, "output_tokens": 5,
                    "status": "completed", "model": "SCRIPTED_TEST_ONLY"}
        result = runner.run(fake, lambda event: None)
        self.assertEqual(result["api_requests_started"], 28)
        rows = [r for r in result["rows"] if r["arm"] != "F"]
        self.assertTrue(all(r["status"] == "FAIL" and r["calls"] == 1 and r["tokens"] == 15 for r in rows))


if __name__ == "__main__":
    unittest.main()

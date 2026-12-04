"""Offline apparatus checks; scripted replies are never model observations."""
import copy
import json
import unittest

import choice


class ChoiceTests(unittest.TestCase):
    @staticmethod
    def record(value, *, raw=False, status="completed"):
        return {"text": value if raw else json.dumps(value), "input_tokens": 10,
                "output_tokens": 5, "status": status, "model": "SCRIPTED_TEST_ONLY"}

    def test_only_permitted_actions_change_between_frozen_prompts(self):
        case, state, plan, payloads = choice.context()
        full, scoped = payloads["full"], payloads["scoped"]
        self.assertEqual([key for key in full if full[key] != scoped[key]],
                         ["permitted_actions"])
        self.assertEqual(len(full["permitted_actions"]), 41)
        self.assertEqual(len(scoped["permitted_actions"]), 11)
        self.assertEqual(full["physical_actions"], scoped["physical_actions"])
        for display, arm in (("full", "P"), ("scoped", "H")):
            public = choice.world.observation(case, state, plan, arm)
            self.assertTrue(all(payloads[display][key] == value for key, value in public.items()))
            request = choice.base.body("act", payloads[display])
            self.assertEqual(request, choice.fixture()[display + "_body"])
            self.assertEqual(request["model"], "gpt-6-luna")
            self.assertEqual(request["reasoning"], {"effort": "low"})
            self.assertFalse(request["store"])
            self.assertNotIn("offers", payloads[display])
            self.assertNotIn("notice", payloads[display])

    def test_fixed_proposal_can_have_a_real_direct_gate_difference(self):
        case, state, _, _ = choice.context()
        # Deliberately constructed unit-test condition, not the study plan.
        plan = choice.world.validate_plan(case, [["ready:J1"],
            ["ready:" + job for job in case["jobs"] if job != "J1"]], initial_plan=True)
        provider = next(p for p, offer in state["known"]["J2"].items() if offer["available"])
        actions = ["assign:J2:" + provider]
        originals = copy.deepcopy((case, state, plan, actions))
        off = choice.replay_proposal(case, state, plan, actions, False)
        on = choice.replay_proposal(case, state, plan, actions, True)
        self.assertEqual(off["events"][0]["status"], "executed")
        self.assertEqual(on["events"][0]["status"], "scope_reject")
        self.assertEqual(off["state"]["assignments"], {"J2": provider})
        self.assertEqual(on["state"]["assignments"], {})
        self.assertEqual(off["state"]["tick"], 1)
        self.assertEqual(on["state"]["tick"], 1)
        self.assertEqual((case, state, plan, actions), originals)

    def test_newly_revealed_offer_assignment_stops_both_replays(self):
        case, state, plan, _ = choice.context()
        actions = ["assign:J1:B", "assign:J2:C", "survey:J3", "assign:J3:A"]
        originals = copy.deepcopy((case, state, plan, actions))
        results = [choice.replay_proposal(case, state, plan, actions, enforced)
                   for enforced in (False, True)]
        self.assertEqual(results[0], results[1])
        for result in results:
            self.assertEqual(result["stop"], "observation_boundary")
            self.assertEqual(len(result["events"]), 3)
            self.assertEqual(result["unexecuted_suffix"], 1)
            self.assertNotIn("J3", result["state"]["assignments"])
            self.assertIn("J3", result["state"]["known"])
            self.assertEqual(result["parent_assignments"], {"J1": "B", "J2": "C"})
            self.assertTrue(result["parent_pair_complete"])
        self.assertEqual((case, state, plan, actions), originals)

    def test_fixed_slots_preserve_interface_failure_and_missing_parent_pair(self):
        requests, events = [], []
        original_fixture = choice.fixture()

        def scripted(request):
            requests.append(copy.deepcopy(request))
            if len(requests) == 1:
                return self.record("invalid JSON", raw=True)
            if len(requests) == 2:
                return self.record({"actions": ["wait"]})
            return self.record({"actions": ["assign:J1:B", "assign:J2:C"]})

        result = choice.run(scripted, events.append)
        self.assertEqual(result["api_requests_started"], 8)
        self.assertEqual(result["api_responses_observed"], 8)
        self.assertEqual(result["observed_tokens"], 120)
        self.assertEqual(result["origin"], "SCRIPTED_TEST_ONLY")
        self.assertEqual(result["general_efficacy"], "UNCERTAIN")
        self.assertTrue(result["complete"])
        displays = [row["display"] for row in result["rows"]]
        self.assertEqual(displays, ["full", "scoped", "scoped", "full",
                                    "full", "scoped", "scoped", "full"])
        self.assertEqual([row["block"] for row in result["rows"]], [1, 1, 2, 2, 3, 3, 4, 4])
        self.assertEqual(result["rows"][0]["status"], "INTERFACE_FAIL")
        self.assertEqual(result["by_display"]["full"]["observed"], 3)
        self.assertEqual(result["by_display"]["scoped"]["observed"], 4)
        self.assertEqual(result["by_display"]["scoped"]["parent_pair_missing"], 1)
        self.assertEqual(result["by_display"]["scoped"]["parent_pairs"], {"B/C": 3, "None/None": 1})
        self.assertTrue(all(row["tokens"] == 15 for row in result["rows"]))
        self.assertEqual(requests, [original_fixture[display + "_body"] for display in displays])
        self.assertEqual(choice.fixture(), original_fixture)
        self.assertEqual(events[-1]["result"], result)

    def test_api_error_stops_without_retry_and_keeps_all_assigned_slots(self):
        def scripted(request):
            raise choice.base.APIError("scripted_error", evidence={"usage_known": False})

        result = choice.run(scripted, lambda event: None)
        self.assertEqual(result["stop"], "api_error")
        self.assertEqual(result["api_requests_started"], 1)
        self.assertEqual(result["api_responses_observed"], 0)
        self.assertEqual(result["unknown_usage_requests"], 1)
        self.assertEqual([row["status"] for row in result["rows"]], ["UNCERTAIN"] + ["NOT_RUN"] * 7)
        self.assertFalse(result["complete"])


if __name__ == "__main__":
    unittest.main()

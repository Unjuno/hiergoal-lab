"""Scripted apparatus tests only; no observed model outcomes or paid API calls."""
import copy
import json
import unittest
import mechanism


class MechanismTests(unittest.TestCase):
    def scripted(self):
        schedules = {
            False: [["assign:J2:A", "survey:J4", "survey:J6"],
                    ["assign:J4:A", "assign:J6:C", "survey:J5"],
                    ["assign:J5:B", "survey:J7"],
                    ["assign:J7:A", "survey:J8"], ["assign:J8:B"]],
            True: [["assign:J1:B", "assign:J2:B", "survey:J3", "survey:J4"],
                   ["assign:J3:A", "assign:J4:C", "survey:J5", "survey:J6"],
                   ["assign:J5:A", "assign:J6:A", "survey:J7"],
                   ["assign:J7:B", "survey:J8"], ["assign:J8:C"]],
        }
        cursor = {False: 0, True: 0}
        response_number = 0

        def backend(request):
            nonlocal response_number
            response_number += 1
            obs = json.loads(request["input"].split("Task JSON:\n", 1)[1])
            notices = [event for event in obs["evidence"] if event["kind"] == "notice"]
            changed = bool(notices)
            if "Separate diagnostic" in request["instructions"]:
                value = {"judgment": "no_conflict", "evidence": [1], "revision": None}
                if changed:
                    evidence = [notices[-1]["id"]]
                    value = {"judgment": "conflict", "evidence": evidence,
                             "revision": {"stages": [["ready:J" + str(i) for i in range(1, 9)]],
                                          "evidence": evidence, "reason": "Observed authoritative withdrawal."}}
            else:
                value = {"actions": schedules[changed][cursor[changed]]}
                cursor[changed] += 1
            return {"text": json.dumps(value), "input_tokens": 10, "output_tokens": 5,
                    "status": "completed", "model": "SCRIPTED_TEST_ONLY",
                    "response_id": "scripted_" + str(response_number)}
        return backend

    def test_recognition_revision_completion_separate_and_replayable(self):
        events = []
        result = mechanism.run(self.scripted(), events.append)
        self.assertEqual(result["api_requests_started"], 12)
        self.assertEqual(result["observed_tokens"], 180)
        self.assertTrue(result["complete"])
        stable, changed = result["mechanism"]
        self.assertTrue(stable["recognition_correct"] and stable["root_completed"])
        self.assertFalse(stable["accepted_revision"])
        self.assertTrue(changed["recognition_correct"] and changed["root_completed"])
        self.assertTrue(changed["accepted_revision"] and changed["evidence_supported_route_correction"])
        self.assertTrue(all(row["prefix_ticks"] == 3 for row in result["rows"]))
        self.assertEqual([e["number"] for e in events if e["kind"] == "request"], list(range(1, 13)))
        cursor = 0

        def emit(event):
            nonlocal cursor
            self.assertEqual(event, events[cursor])
            cursor += 1

        def replay(request):
            self.assertEqual(events[cursor]["kind"], "response")
            return copy.deepcopy(events[cursor]["record"])

        self.assertEqual(mechanism.run(replay, emit), result)
        self.assertEqual(cursor, len(events))

    def test_token_exhaustion_does_not_starve_other_reservation(self):
        responses = 0

        def backend(request):
            nonlocal responses
            responses += 1
            value = ({"judgment": "no_conflict", "evidence": [1], "revision": None}
                     if "Separate diagnostic" in request["instructions"] else {"actions": ["wait"]})
            return {"text": json.dumps(value), "input_tokens": 30_001 if responses == 1 else 10,
                    "output_tokens": 5, "status": "completed", "model": "SCRIPTED_TEST_ONLY"}

        result = mechanism.run(backend, lambda event: None)
        self.assertEqual([r["calls"] for r in result["rows"]], [1, 8])
        self.assertEqual([r["status"] for r in result["rows"]], ["FAIL", "FAIL"])
        self.assertEqual(result["api_requests_started"], 9)
        self.assertTrue(result["complete"])

    def test_incomplete_response_retains_usage_and_unrun_slot(self):
        def backend(request):
            return {"text": "", "input_tokens": 123, "output_tokens": 1200,
                    "status": "incomplete", "model": "SCRIPTED_TEST_ONLY"}

        result = mechanism.run(backend, lambda event: None)
        self.assertEqual(result["stop"], "incomplete_api_response")
        self.assertEqual(result["observed_tokens"], 1323)
        self.assertEqual([r["status"] for r in result["rows"]], ["UNCERTAIN", "NOT_RUN"])
        self.assertFalse(result["complete"])
        self.assertEqual(result["api_requests_started"], 1)

    def test_api_error_no_retry_and_unknown_cost_preserved(self):
        def backend(request):
            raise mechanism.BASE.APIError("scripted_error", evidence={"usage_known": False})

        result = mechanism.run(backend, lambda event: None)
        self.assertEqual(result["stop"], "api_error")
        self.assertEqual(result["api_requests_started"], 1)
        self.assertEqual(result["api_responses_observed"], 0)
        self.assertEqual(result["unknown_usage_requests"], 1)
        self.assertEqual([r["status"] for r in result["rows"]], ["UNCERTAIN", "NOT_RUN"])

    def test_private_frozen_defaults_restored_on_unhandled_failure(self):
        names = ("MAX_CALLS", "LOGICAL_TOKEN_STOP", "GLOBAL_TOKEN_STOP", "MAX_REQUESTS")
        before = {key: getattr(mechanism.BASE, key) for key in names}

        def backend(request):
            raise RuntimeError("scripted failure")

        with self.assertRaisesRegex(RuntimeError, "scripted failure"):
            mechanism.run(backend, lambda event: None)
        self.assertEqual({key: getattr(mechanism.BASE, key) for key in names}, before)


if __name__ == "__main__":
    unittest.main()

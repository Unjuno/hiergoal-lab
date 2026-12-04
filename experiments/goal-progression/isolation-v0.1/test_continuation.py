"""Offline tests for exact provenance, budgets and checkpoint semantics."""
import copy
import json
import unittest
from unittest.mock import patch

import continuation as study


def record(value, number, tokens=200):
    return {"response_id": f"scripted_{number}", "model": "gpt-6-luna",
            "status": "completed", "input_tokens": tokens, "output_tokens": 0,
            "text": study.base.canonical(value), "elapsed_seconds": 0.0}


class ContinuationTests(unittest.TestCase):
    def test_exact_source_checkpoint(self):
        saved = study.checkpoint()
        self.assertEqual(saved["source"]["historical_requests_replayed"], 45)
        self.assertEqual(saved["source"]["api_requests"], 0)
        self.assertEqual(saved["source"]["historical_status"], "UNCERTAIN")
        self.assertEqual((saved["state"]["tick"], saved["row"]["calls"], saved["row"]["tokens"]), (11, 4, 8979))
        self.assertEqual(saved["state"]["assignments"], {"J1": "B", "J2": "C"})
        self.assertEqual(saved["notes"], "")
        self.assertEqual([event["action"] for event in saved["last_events"]], ["survey:J3", "survey:J4"])

    def test_bad_source_digest_stops_before_api(self):
        with patch.object(study, "SOURCE_JOURNAL_SHA256", "0" * 64):
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                study.run(lambda _: self.fail("API called"), lambda _: None)

    def test_notes_events_and_only_four_new_calls(self):
        requests, events = [], []

        def backend(request):
            requests.append(request)
            return record({"actions": ["wait"]}, len(requests))

        result = study.run(backend, events.append)
        first = json.loads(requests[0]["input"].split("Task JSON:\n", 1)[1])
        self.assertEqual(first["remaining_calls"], 4)
        self.assertEqual(first["observed_logical_tokens"], 8979)
        self.assertEqual(first["logical_token_stop"], 16000)
        self.assertEqual(first["last_events"], events[0]["last_events"])
        self.assertEqual(first["notes"], events[0]["notes"])
        self.assertEqual(result["api_requests_started"], 4)
        self.assertEqual(result["observed_tokens"], 800)
        self.assertEqual(result["rows"][0]["calls"], 8)
        self.assertEqual(result["rows"][0]["status"], "FAIL")
        self.assertEqual(result["historical_status"], "UNCERTAIN")

    def test_scripted_witness_and_information_boundary(self):
        saved = study.checkpoint()
        case, state = saved["case"], saved["state"]
        assignment = next(candidate for candidate in study.world.feasible_assignments(case, True)
                          if all(candidate[job] == provider for job, provider in state["assignments"].items()))
        first = [f"assign:{job}:{assignment[job]}" for job in ("J3", "J4", "J5", "J6")]
        first += ["survey:J7", "survey:J8"]
        tail = [f"assign:{job}:{assignment[job]}" for job in ("J7", "J8")]
        replies = iter([first + tail, tail])
        calls = 0

        def backend(_request):
            nonlocal calls
            calls += 1
            return record({"actions": next(replies)}, calls)

        result = study.run(backend, lambda _: None)
        self.assertEqual(result["rows"][0]["status"], "PASS")
        self.assertEqual(result["api_requests_started"], 2)
        self.assertEqual(result["rows"][0]["observation_boundaries"], 1)
        self.assertEqual(result["rows"][0]["ticks"], 19)

    def test_token_crossing_discards_response_actions(self):
        result = study.run(lambda _: record({"actions": ["wait"]}, 1, tokens=7022), lambda _: None)
        row = result["rows"][0]
        self.assertEqual((row["status"], row["reason"]), ("FAIL", "logical_token_budget"))
        self.assertEqual((row["calls"], row["tokens"], row["ticks"]), (5, 16001, 11))
        self.assertEqual(result["api_requests_started"], 1)

    def test_api_error_stops_without_retry(self):
        def backend(_request):
            raise study.base.APIError("scripted_error", evidence={"usage_known": False, "request_attempted": True})

        result = study.run(backend, lambda _: None)
        self.assertEqual(result["stop"], "api_error")
        self.assertEqual(result["rows"][0]["status"], "UNCERTAIN")
        self.assertEqual(result["api_requests_started"], 1)
        self.assertEqual(result["unknown_usage_requests"], 1)
        self.assertEqual(result["rows"][0]["ticks"], 11)


if __name__ == "__main__":
    unittest.main()

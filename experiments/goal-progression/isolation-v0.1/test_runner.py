"""End-to-end orchestration and evidence replay; scripted responses only."""
import json
from pathlib import Path
import tempfile
import unittest
import runner
from compat import base


class RunnerTests(unittest.TestCase):
    def test_exact_maximum_and_complete_semantic_audit(self):
        events, calls = [], []

        def backend(request):
            calls.append(request)
            return {"response_id": "scripted_integration_" + str(len(calls)),
                    "model": "SCRIPTED_TEST_ONLY", "status": "completed",
                    "input_tokens": 10, "output_tokens": 5,
                    "text": '{"actions":["wait"]}', "elapsed_seconds": 0.0}

        result = runner.run(backend, events.append)
        self.assertEqual(len(calls), 28)
        self.assertEqual(result["api_requests_started"], 28)
        self.assertTrue(result["complete"])
        self.assertFalse(result["historical_v02_outcome_changed"])
        self.assertEqual([result["phases"][k]["api_requests_started"] for k in
                          ("mechanism", "choice", "continuation")], [16, 8, 4])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            base.write_json(out / "manifest.json", runner.manifest())
            base.write_json(out / "summary.json", result)
            (out / "journal.jsonl").write_text("".join(base.canonical({**e, "recorded_at_utc": "scripted"}) + "\n" for e in events))
            self.assertEqual(runner.audit(out)["requests_replayed"], 28)
            # An altered state/summary must not pass simply because usage agrees.
            changed = json.loads((out / "summary.json").read_text())
            changed["complete"] = False
            base.write_json(out / "summary.json", changed)
            with self.assertRaisesRegex(ValueError, "summary mismatch"):
                runner.audit(out)

    def test_provider_error_stops_all_later_phases(self):
        calls = []

        def backend(request):
            calls.append(request)
            raise base.APIError("scripted", evidence={"usage_known": False})

        result = runner.run(backend, lambda event: None)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["stop"], "api_error")
        self.assertFalse(result["complete"])
        for name in ("choice", "continuation"):
            self.assertEqual(result["phases"][name]["status"], "NOT_RUN")


if __name__ == "__main__":
    unittest.main()

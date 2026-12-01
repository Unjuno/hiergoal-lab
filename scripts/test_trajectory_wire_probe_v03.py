# SPDX-License-Identifier: Apache-2.0
"""Mock-only corrected-wire probe and admission regression tests."""
import contextlib
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch
from scripts import trajectory_wire_probe_v03 as p
r = p.wire

class MockOpener:
    def __init__(self, mode):
        self.mode, self.bodies = mode, []

    def open(self, request, timeout):
        body = json.loads(request.data)
        self.bodies.append(body)
        assert body == r.wire_body(p.logical_body())
        assert timeout == r.live.LIMIT["request_timeout_seconds"]
        if self.mode == "http":
            raise urllib.error.HTTPError(request.full_url, 400, "fixture",
                {"x-request-id": "req_fixture"},
                io.BytesIO(b'{"error":{"type":"invalid_request_error","param":"input","message":"private"}}'))
        return io.BytesIO(json.dumps({
            "model": r.live.LIMIT["model"], "id": "resp_fixture", "status": "completed",
            "usage": {"input_tokens": 400, "output_tokens": 8},
            "output": [{"type": "message", "content": [{"type": "output_text",
                "text": '{"ok":true}' if self.mode == "ok" else '{"ok":1}'}]}]
        }).encode())

class ProbeTests(unittest.TestCase):
    def run_fixture(self, mode):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "OPENAI_API_KEY": "FIXTURE_NOT_A_KEY", "OPENAI_BASE_URL": r.live.LIMIT["endpoint"].removesuffix("/responses")
        }, clear=True), patch("socket.socket.connect", side_effect=AssertionError("network forbidden")), contextlib.redirect_stdout(io.StringIO()):
            directory = Path(tmp)
            opener = MockOpener(mode)
            result = p.probe_once(directory, opener=opener)
            self.assertEqual(len(opener.bodies), 1)
            self.assertEqual(result["send_intents"], 1)
            self.assertTrue(result["wire_verified"])
            self.assertNotIn("FIXTURE_NOT_A_KEY", (directory / p.RESULT).read_text())
            with self.assertRaises(ValueError):
                p.probe_once(directory, opener=opener)
            self.assertEqual(len(opener.bodies), 1)
            if mode == "http":
                diagnostic = r.load(directory / p.DIAG)
                self.assertEqual(diagnostic["diagnostics"]["http_status"], 400)
                self.assertEqual(diagnostic["request_sha256"], result["expected_wire_record"]["wire_sha256"])
            return result

    def test_fixed_wire_one_nonresearch_request(self):
        body = p.logical_body()
        self.assertEqual(len(body["input"].encode()), 1136)
        self.assertNotIn("json", body["input"].lower())
        self.assertNotIn("task", json.loads(body["input"]))
        self.assertEqual(self.run_fixture("ok")["status"], "PASS")

    def test_http_and_wrong_json_never_pass_or_retry(self):
        self.assertEqual(self.run_fixture("http")["status"], "FAIL")
        self.assertEqual(self.run_fixture("wrong")["status"], "FAIL")

    def test_admission_and_job_gate(self):
        commit = "a" * 40
        run = {"id": 100, "path": r.WIRE_PROBE_WORKFLOW, "display_title": r.WIRE_PROBE_TITLE,
               "event": "workflow_dispatch", "head_branch": "main", "head_sha": commit,
               "run_attempt": 1, "actor": {"login": r.ci.OWNER},
               "triggering_actor": {"login": r.ci.OWNER}, "created_at": "2026-12-01T00:00:00Z",
               "status": "completed", "conclusion": "success"}
        steps = [{"name": name, "status": "completed", "conclusion": "success"}
                 for name in (r.WIRE_PROBE_STEP, "Retain sanitized probe evidence")]
        job = {"name": "probe", "status": "completed", "conclusion": "success", "steps": steps}
        self.assertEqual(r.check_probe_success(run, commit, [job]), "100")
        p.first_dispatch(run, [run])
        with self.assertRaises(ValueError):
            p.first_dispatch(run, [run, {**run, "id": 99}])
        for bad_run in ({**run, "run_attempt": 2}, {**run, "head_sha": "b" * 40},
                        {**run, "conclusion": "failure"}, {**run, "event": "push"}):
            with self.assertRaises(ValueError):
                r.check_probe_success(bad_run, commit, [job])
        for bad_job in ({**job, "steps": steps[:1]}, {**job, "steps": [{**steps[0], "conclusion": "skipped"}, steps[1]]}):
            with self.assertRaises(ValueError):
                r.check_probe_success(run, commit, [bad_job])
        with patch.object(r, "probe_runs", return_value=[run]), patch.object(r, "verify_probe_run", return_value="100"):
            self.assertEqual(r.successful_probe(commit), "100")
        with patch.object(r, "probe_runs", return_value=[]), self.assertRaises(ValueError):
            r.successful_probe(commit)
        expected = r.identity("101", "screen", commit)
        r.check_probe_authorization({"probe_run_id": "100", "probe_commit": commit}, expected)
        with self.assertRaises(ValueError):
            r.check_probe_authorization({"probe_run_id": "100", "probe_commit": "b" * 40}, expected)

if __name__ == "__main__":
    unittest.main()

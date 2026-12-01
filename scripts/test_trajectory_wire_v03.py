# SPDX-License-Identifier: Apache-2.0
"""No network, no real keys, all mock observations confined to temporary paths."""
import contextlib
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch
from scripts import trajectory_wire_v03 as r

class FakeHTTP:
    def __init__(self, fail_at=None, mode="optimal"):
        from test_live import Fixture
        self.fixture = Fixture(mode)
        self.fail_at = fail_at
        self.bodies = []
    def open(self, req, timeout):
        assert timeout == r.live.LIMIT["request_timeout_seconds"]
        body = json.loads(req.data)
        assert req.data == r.live.canonical(body).encode()
        assert "json" in body["input"].lower()
        assert body["input"].startswith(r.PREFIX)
        self.bodies.append(body)
        body = {**body, "input": body["input"][len(r.PREFIX):]}
        if len(self.bodies) == self.fail_at:
            raise urllib.error.HTTPError(req.full_url, 400, "not recorded",
                    {"x-request-id": "req_offline_fixture"},
                    io.BytesIO(b'{"error":{"type":"invalid_request_error","code":"invalid_parameter","param":"input","message":"FIXTURE_NOT_A_KEY"}}'))
        result = self.fixture(body)
        return io.BytesIO(r.live.canonical({"id": result["response_id"], "model": result["model"],
             "status": result["status"], "usage": {k: result[k] for k in ("input_tokens", "output_tokens")},
             "output": [{"type": "message", "content": [{"type": "output_text", "text": result["text"]}]}]}).encode())

class RestartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "live"
        self.dest = self.root / "archive"
        self.diagnostic = self.root / r.DIAG
        self.auth = self.root / "authorization.json"
        self.ident = r.identity("9000000001", "screen", "a" * 40)
        r.save(self.auth, {**self.ident, **r.LINEAGE, "screen_run_id": "",
                          "probe_run_id": "9000000000", "probe_commit": self.ident["commit"]})
        self.m = r.ci.frozen()
        env = patch.dict(os.environ, {"OPENAI_API_KEY": "FIXTURE_NOT_A_KEY",
                                     "OPENAI_BASE_URL": "https://api.openai.com/v1"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        for target in ("socket.socket.connect", "socket.socket.connect_ex", "socket.create_connection"):
            guard = patch(target, side_effect=AssertionError("network forbidden"))
            guard.start()
            self.addCleanup(guard.stop)

    def run_fake(self, fail_at=None, mode="optimal"):
        fake = FakeHTTP(fail_at, mode)
        with contextlib.redirect_stdout(io.StringIO()):
            code = r.run_frozen("screen", self.src, self.diagnostic, opener=fake)
        return code, fake, r.load(self.src / "summary.json")

    def export(self, outcome):
        r.export(self.src, self.dest, self.auth, outcome, self.diagnostic)
        return r.verify_public(self.dest, self.ident)

    def test_old_exact_stop_and_probe(self):
        self.assertEqual(r.old_evidence(), self.m)
        with patch.object(r, "SECOND_DIAG_BLOB", "0" * 40):
            with self.assertRaises(ValueError):
                r.old_evidence()

    def test_successful_screen_uses_original_requests_and_audit(self):
        code, fake, summary = self.run_fake()
        self.assertEqual(code, 0)
        self.assertTrue(summary["complete"])
        self.assertFalse(summary["screen_eligible"])
        self.assertEqual(summary["calls_started"], 9)
        self.assertEqual(len(fake.bodies), 9)
        self.assertFalse(self.diagnostic.exists())
        self.export("success")
        self.assertEqual(r.load(self.dest / r.DIAG_AUDIT)["status"], "NO_HTTP_ERROR")
        self.assertEqual(r.load(self.dest / r.WIRE_AUDIT)["status"], "PASS")
        self.assertEqual(r.live.audit_run(self.dest, self.m, "screen"), summary)
        with patch.object(r, "ARCHIVE", self.root):
            self.dest.rename(r.archive_path(self.ident["run_id"]))
            with self.assertRaisesRegex(ValueError, "screen stop rule"):
                r.screen_evidence(self.ident["run_id"], self.m)

    def test_http_error_is_linked_without_retry_or_key(self):
        code, fake, summary = self.run_fake(2)
        self.assertEqual(code, 1)
        self.assertEqual(len(fake.bodies), 2)
        self.assertEqual(summary["rows"][0]["status"], "PASS")
        self.assertEqual(summary["rows"][1]["status"], "UNCERTAIN")
        self.assertEqual(sum(x["status"] == "NOT_RUN" for x in summary["rows"]), 4)
        self.assertFalse(summary["complete_usage"])
        self.assertEqual(summary["known_tokens"], 300)
        self.export("failure")
        d = r.load(self.dest / r.DIAG)
        self.assertEqual(d["diagnostics"]["http_status"], 400)
        self.assertEqual(d["diagnostics"]["error_param"], "input")
        self.assertEqual(r.load(self.dest / r.DIAG_AUDIT)["status"], "PASS")
        self.assertEqual(r.load(self.dest / r.WIRE_AUDIT)["status"], "PASS")
        self.assertNotIn("FIXTURE_NOT_A_KEY", (self.dest / r.DIAG).read_text())
        self.assertEqual(r.live.audit_run(self.dest, self.m, "screen"), summary)
        (self.dest / r.DIAG).write_text("{}")
        with self.assertRaises(ValueError):
            r.verify_public(self.dest, self.ident)

    def test_missing_sidecar_preserves_failure(self):
        code, _, summary = self.run_fake(1)
        self.assertEqual(code, 1)
        self.diagnostic.unlink()
        self.export("failure")
        self.assertEqual(r.load(self.dest / r.DIAG_AUDIT)["status"], "MISSING")
        self.assertEqual(r.load(self.dest / "ci-audit.json"), summary)

    def test_eligible_screen_and_matched_evaluation(self):
        code, _, summary = self.run_fake(mode="bad")
        self.assertEqual(code, 0)
        self.assertTrue(summary["screen_eligible"])
        self.export("success")
        with patch.object(r, "ARCHIVE", self.root):
            self.dest.rename(r.archive_path(self.ident["run_id"]))
            screen, _ = r.screen_evidence(self.ident["run_id"], self.m)
            output = self.root / "evaluation"
            fake = FakeHTTP()
            with contextlib.redirect_stdout(io.StringIO()):
                status = r.run_frozen("evaluation", output, self.root / "eval-diag.json", screen=screen, opener=fake)
            self.assertEqual(status, 0)
            result = r.live.audit_run(output, self.m, "evaluation")
            self.assertEqual(result["assigned"], 24)
            self.assertEqual(result["contrasts"]["C-B"]["both_pass"], 6)
            self.assertEqual(result["calls_started"], 36)

    def test_duplicate_dispatch_and_archive_rejected(self):
        current = {"id": 10, "created_at": "2026-11-30T00:00:00Z", "display_title": r.TITLE + "screen",
                   "event": "workflow_dispatch", "head_branch": "main"}
        with patch.object(r, "ARCHIVE", self.root):
            r.unique(current, [current], "screen")
            with self.assertRaises(ValueError):
                r.unique(current, [current, {**current, "id": 9}], "screen")
            with self.assertRaises(ValueError):
                r.unique(current, [], "screen")
            p = r.archive_path("9")
            p.mkdir()
            r.save(p / "receipt.json", {"identity": {"phase": "screen"}})
            with self.assertRaises(ValueError):
                r.unique(current, [current], "screen")

    def test_dispatch_first_attempt_owner_only(self):
        env = {"GITHUB_REPOSITORY": r.ci.REPO, "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1",
               "GITHUB_ACTOR": r.ci.OWNER, "GITHUB_TRIGGERING_ACTOR": r.ci.OWNER,
               "GITHUB_RUN_ID": self.ident["run_id"], "GITHUB_SHA": self.ident["commit"]}
        event = {"repository": {"full_name": r.ci.REPO}, "sender": {"login": r.ci.OWNER},
                 "inputs": {"mode": "screen", "screen_run_id": ""}}
        self.assertEqual(r.check_event(event, env), (self.ident, ""))
        for k, v in (("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_EVENT_NAME", "push"),
                     ("GITHUB_TRIGGERING_ACTOR", "other")):
            with self.assertRaises(ValueError):
                r.check_event(event, {**env, k: v})
        event["inputs"]["mode"] = "evaluation"
        with self.assertRaises(ValueError):
            r.check_event(event, env)

    def test_original_rejected_payload_regression(self):
        path = r.previous.archive_path(r.SECOND_ID) / "screen-0-0-18686-A.jsonl"
        body = json.loads(path.read_text().splitlines()[1])["body"]
        self.assertNotIn("json", body["input"].lower())
        fixed = r.wire_body(body)
        self.assertIn("json", fixed["input"].lower())
        self.assertEqual(fixed["input"], r.PREFIX + body["input"])
        self.assertEqual({**fixed, "input": fixed["input"][len(r.PREFIX):]}, body)
        self.assertEqual(json.loads(fixed["input"][len(r.PREFIX):]), json.loads(body["input"]))
        code, fake, summary = self.run_fake()
        self.assertEqual(code, 0)
        self.assertEqual(fake.bodies[0], fixed)
        self.export("success")
        (self.dest / r.WIRE_LOG).write_text("{}\n")
        with self.assertRaises(ValueError):
            r.verify_public(self.dest, self.ident)

    def test_wire_byte_cap_before_transport(self):
        from test_live import Opener
        body = r.live.body_for(r.live.World(r.live.task_from_dict(self.m["slots"]["screen"][0]["task"]), "A"), "A", [], "", 0, 0)
        body["input"] = r.live.canonical({"padding": "x" * r.live.LIMIT["max_request_bytes"]})
        fake = Opener()
        req = r.urllib.request.Request(r.live.LIMIT["endpoint"], data=r.live.canonical(body).encode(), method="POST")
        opener = r.DiagnosticOpener(fake, "fixture", self.diagnostic)
        with self.assertRaises(ValueError):
            opener.open(req, r.live.LIMIT["request_timeout_seconds"])
        self.assertEqual(fake.requests, [])
        rows = r.wire_path(self.diagnostic).read_text().splitlines()
        self.assertEqual(json.loads(rows[0])["disposition"], "BLOCKED_WIRE_SIZE")

if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
"""CI adapter tests; no credential/network or persistent mock observations."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import trajectory_ci_v03 as ci

class CIAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ident = ci.identity("9000000001", "screen", "a" * 40)
        self.auth = self.root / "authorization.json"
        ci.save(self.auth, {**self.ident, "screen_run_id": ""})
        for target in ("socket.socket.connect", "socket.socket.connect_ex",
                       "socket.create_connection"):
            p = patch(target, side_effect=AssertionError("network forbidden"))
            p.start()
            self.addCleanup(p.stop)

    def test_frozen_manifest(self):
        self.assertEqual(ci.frozen()["manifest_sha256"], ci.MANIFEST)
        self.assertEqual(len(ci.frozen()["slots"]["screen"]), 6)
        self.assertEqual(len(ci.frozen()["slots"]["evaluation"]), 24)

    def test_owner_event_and_no_implicit_rerun(self):
        env = {"GITHUB_REPOSITORY": ci.REPO, "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1",
               "GITHUB_ACTOR": ci.OWNER, "GITHUB_TRIGGERING_ACTOR": ci.OWNER,
               "GITHUB_RUN_ID": self.ident["run_id"], "GITHUB_SHA": self.ident["commit"]}
        event = {"repository": {"full_name": ci.REPO}, "sender": {"login": ci.OWNER},
                 "inputs": {"mode": "screen", "screen_run_id": ""}}
        self.assertEqual(ci.check_event(event, env), (self.ident, ""))
        for key, value in (("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_EVENT_NAME", "push"),
                           ("GITHUB_REF", "refs/heads/feature"), ("GITHUB_ACTOR", "other")):
            with self.assertRaises(ValueError):
                ci.check_event(event, {**env, key: value})
        event["inputs"]["mode"] = "evaluation"
        with self.assertRaises(ValueError):
            ci.check_event(event, env)

    def test_duplicate_phase_disallowed(self):
        r = {"id": 10, "created_at": "2026-11-29T01:00:00Z",
             "display_title": "Trajectory v0.3 screen",
             "event": "workflow_dispatch", "head_branch": "main"}
        self.assertTrue(ci.check_unique(r, [r], "screen"))
        with self.assertRaises(ValueError):
            ci.check_unique(r, [{**r, "id": 9}], "screen")
        self.assertTrue(ci.check_unique(r, [{**r, "id": 9,
                        "display_title": "Trajectory v0.3 prepare"}], "screen"))

    def test_missing_output_archived_as_not_run(self):
        p = self.root / "public"
        ci.export(self.root / "nonexistent", p, self.auth, "failure")
        r = ci.verify_public(p, self.ident)
        self.assertEqual(r["runner_outcome"], "failure")
        audit = ci.load(p / "ci-audit.json")
        self.assertEqual(audit["audit"], "NOT_STARTED")
        self.assertEqual(len(audit["rows"]), 6)
        self.assertTrue(all(x["status"] == "NOT_RUN" for x in audit["rows"]))
        self.assertEqual(audit["calls_started"], 0)
        (p / "ci-audit.json").write_text("{}")
        with self.assertRaises(ValueError):
            ci.verify_public(p, self.ident)

    def test_partial_trace_preserved_without_inventing_usage(self):
        src = self.root / "live"
        src.mkdir()
        m = ci.frozen()
        ci.save(src / "manifest.json", m)
        trace = m["slots"]["screen"][0]["slot"] + ".jsonl"
        (src / trace).write_text('{"index":0}\n')
        dest = self.root / "public"
        ci.export(src, dest, self.auth, "failure")
        self.assertEqual((dest / trace).read_bytes(), (src / trace).read_bytes())
        audit = ci.load(dest / "ci-audit.json")
        self.assertEqual(audit["audit"], "INCOMPLETE_OR_INVALID")
        self.assertIsNone(audit["calls_started"])

    def test_credential_and_unlisted_content_rejected(self):
        p = self.root / "raw"
        p.mkdir()
        (p / "summary.json").write_text("sk-proj-" + "x" * 40)
        with self.assertRaises(ValueError):
            ci.scan(p, {"summary.json"})
        (p / "summary.json").write_text("{}")
        (p / "unexpected.py").write_text("raise RuntimeError")
        with self.assertRaises(ValueError):
            ci.scan(p, {"summary.json"})

if __name__ == "__main__":
    unittest.main()

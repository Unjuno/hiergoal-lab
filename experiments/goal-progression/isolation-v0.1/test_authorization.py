"""Offline tests for the commit-bound, one-file CI execution gate."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import execute_authorization as auth


class AuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-q")
        (self.repo / "apparatus.txt").write_text("frozen source\n")
        self.commit()
        self.manifest = "b" * 64

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self):
        self.git("add", "--all")
        self.git("-c", "user.name=Offline Test", "-c", "user.email=offline@example.invalid",
                 "commit", "-q", "-m", "offline fixture")
        return self.git("rev-parse", "HEAD")

    def authorization(self, **changes):
        value = {"source_commit": self.git("rev-parse", "HEAD"),
                 "expected_manifest": self.manifest, "model": "gpt-6-luna",
                 "reasoning": "low", "max_requests": 28, "user_authorized": True,
                 "authorization_context": "Explicit user request, checked before execution.",
                 "date_jst": "2026-12-05"}
        value.update(changes)
        path = self.repo / auth.AUTH_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value) + "\n")

    def evaluate(self, **changes):
        args = {"event_name": "push", "ref": "refs/heads/main", "run_attempt": "1",
                "workflow_mode": "", "expected_manifest": "",
                "actual_manifest": self.manifest,
                "github_sha": self.git("rev-parse", "HEAD")}
        args.update(changes)
        return auth.evaluate(self.repo, **args)

    def test_source_push_does_not_authorize(self):
        (self.repo / "apparatus.txt").write_text("updated source\n")
        self.commit()
        self.assertEqual(self.evaluate()["authorized"], "false")

    def test_exact_addition_authorizes_only_initial_main_attempt(self):
        self.authorization()
        self.commit()
        self.assertEqual(self.evaluate(), {"authorized": "true", "expected_manifest": self.manifest})
        self.assertEqual(self.evaluate(run_attempt="2")["authorized"], "false")
        self.assertEqual(self.evaluate(ref="refs/heads/other")["authorized"], "false")

    def test_source_and_authorization_cannot_change_together(self):
        self.authorization()
        (self.repo / "apparatus.txt").write_text("unreviewed source\n")
        self.commit()
        with self.assertRaisesRegex(ValueError, "only changed file"):
            self.evaluate()

    def test_wrong_parent_cannot_authorize(self):
        self.authorization(source_commit="a" * 40)
        self.commit()
        with self.assertRaisesRegex(ValueError, "immediate parent"):
            self.evaluate()

    def test_changed_manifest_cannot_authorize(self):
        self.authorization(expected_manifest="c" * 64)
        self.commit()
        with self.assertRaisesRegex(ValueError, "manifest"):
            self.evaluate()

    def test_changed_request_limit_cannot_authorize(self):
        self.authorization(max_requests=29)
        self.commit()
        with self.assertRaisesRegex(ValueError, "approved experiment"):
            self.evaluate()

    def test_existing_authorization_cannot_be_reused(self):
        self.authorization()
        self.commit()
        self.authorization()
        self.commit()
        with self.assertRaisesRegex(ValueError, "newly added"):
            self.evaluate()

    def test_dispatch_requires_exact_manifest(self):
        self.assertEqual(self.evaluate(event_name="workflow_dispatch", workflow_mode="live",
                                       expected_manifest=self.manifest)["authorized"], "true")
        with self.assertRaisesRegex(ValueError, "Dispatch manifest"):
            self.evaluate(event_name="workflow_dispatch", workflow_mode="live",
                          expected_manifest="c" * 64)
        self.assertEqual(self.evaluate(event_name="workflow_dispatch", workflow_mode="prepare")["authorized"], "false")


if __name__ == "__main__":
    unittest.main()

"""Offline tests for paid-execution boundaries, with temporary Git repositories."""
import copy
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
        self.api = {"endpoint": auth.ENDPOINT, "model": auth.MODEL,
                    "reasoning": auth.REASONING, "physical_requests_max": 4640,
                    "concurrency": 4, "min_request_interval_seconds": 0.75,
                    "http_retries": 0, "fallback_models": [],
                    "max_output_tokens": 1200, "max_request_bytes": 32000,
                    "request_timeout_seconds": 90}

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
                 "expected_manifest": self.manifest, "model": auth.MODEL,
                 "reasoning": auth.REASONING, "max_requests": self.api["physical_requests_max"],
                 "user_authorized": True,
                 "authorization_context": "Explicit current user request, checked before execution.",
                 "date_jst": "2026-12-05"}
        value.update(changes)
        path = self.repo / auth.AUTH_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value) + "\n")
        return path

    def evaluate(self, **changes):
        args = {"event_name": "push", "ref": "refs/heads/main", "run_attempt": "1",
                "workflow_mode": "", "expected_manifest": "",
                "actual_manifest": self.manifest, "api": self.api,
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
        self.assertEqual(self.evaluate(event_name="pull_request")["authorized"], "false")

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
        self.authorization(max_requests=self.api["physical_requests_max"] + 1)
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

    def test_dispatch_requires_exact_manifest_and_initial_main_attempt(self):
        changes = {"event_name": "workflow_dispatch", "workflow_mode": "live",
                   "expected_manifest": self.manifest}
        self.assertEqual(self.evaluate(**changes)["authorized"], "true")
        self.assertEqual(self.evaluate(**changes, run_attempt="2")["authorized"], "false")
        self.assertEqual(self.evaluate(**changes, ref="refs/heads/other")["authorized"], "false")
        changes["expected_manifest"] = "c" * 64
        with self.assertRaisesRegex(ValueError, "Dispatch manifest"):
            self.evaluate(**changes)
        self.assertEqual(self.evaluate(event_name="workflow_dispatch", workflow_mode="prepare")["authorized"], "false")

    def test_checkout_must_match_triggering_commit(self):
        self.authorization()
        self.commit()
        with self.assertRaisesRegex(ValueError, "triggering commit"):
            self.evaluate(github_sha="a" * 40)

    def test_duplicate_or_extra_authorization_keys_cannot_authorize(self):
        path = self.authorization()
        raw = path.read_text()
        path.write_text(raw.rstrip()[:-1] + ', "user_authorized": true}\n')
        self.commit()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.evaluate()

    def test_protocol_cannot_expand_model_transport_or_request_bound(self):
        for key, value in (("model", "other"), ("reasoning", "high"),
                           ("endpoint", "https://other.invalid/responses"),
                           ("physical_requests_max", 4641), ("physical_requests_max", True),
                           ("physical_requests_max", 0), ("concurrency", 5),
                           ("min_request_interval_seconds", 0), ("min_request_interval_seconds", 0.74),
                           ("min_request_interval_seconds", True),
                           ("http_retries", 1), ("fallback_models", ["other"]),
                           ("max_output_tokens", 1201), ("max_request_bytes", 32001),
                           ("request_timeout_seconds", 91)):
            with self.subTest(key=key, value=value):
                api = copy.deepcopy(self.api)
                api[key] = value
                with self.assertRaisesRegex(ValueError, "Protocol API"):
                    self.evaluate(api=api)

    def test_authorization_requires_literal_user_permission(self):
        self.authorization(user_authorized=1)
        self.commit()
        with self.assertRaisesRegex(ValueError, "approved experiment"):
            self.evaluate()

    def test_actual_protocol_api_is_accepted(self):
        protocol = json.loads((auth.HERE / "protocol.json").read_text(encoding="utf-8"))
        self.assertEqual(auth.validate_api_config(protocol["api"]),
                         protocol["api"]["physical_requests_max"])


if __name__ == "__main__":
    unittest.main()

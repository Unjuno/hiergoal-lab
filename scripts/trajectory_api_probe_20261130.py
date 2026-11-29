# SPDX-License-Identifier: Apache-2.0
"""One authorized non-research API connectivity probe. Never rerun a trial."""
import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from hiergoal.study_api import _http_error_evidence, _safe_identifier, NoRedirect

REPO = "Unjuno/hiergoal-lab"
OWNER = "Unjuno"
BASE = "bde551c8806d5021c217b213fc3e08af41dd057b"
REQUEST = "experiments/trajectory/diagnostics/key-check-20261130.json"
MANIFEST = "experiments/trajectory/v0.3/LIVE_MANIFEST.json"
MANIFEST_ID = "59a6fa4a1826f74c1cd5bc03962d8748c5ed060af193b15b401c8b6a9de35db7"
CHANGES = {
    ("A", REQUEST), ("A", "scripts/trajectory_api_probe_20261130.py"),
    ("A", ".github/workflows/trajectory-api-probe.yml"),
}
AUTH = {"purpose": "non-research connectivity check after user confirmed key update",
        "user_request": "確認してください", "approved_max_requests": 1,
        "repository": REPO, "base_commit": BASE, "manifest_sha256": MANIFEST_ID}
URL = "https://api.openai.com/v1/responses"
MODEL = "gpt-6-luna"
BODY = {"model": MODEL, "reasoning": {"effort": "low"}, "store": False,
        "max_output_tokens": 1200, "text": {"format": {"type": "json_object"}},
        "instructions": "Return only the requested JSON object. This is a connectivity check, not a research trial.",
        "input": 'Return JSON {"ok":true}.'}

def require(condition):
    if not condition:
        raise ValueError("Probe admission rejected")

def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)

def git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True,
                          text=True, timeout=30).stdout.strip()

def authorize():
    env = os.environ
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    head = git("rev-parse", "HEAD")
    require(env["GITHUB_REPOSITORY"] == REPO and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_EVENT_NAME"] == "push" and env["GITHUB_RUN_ATTEMPT"] == "1"
            and env["GITHUB_ACTOR"] == OWNER and env["GITHUB_TRIGGERING_ACTOR"] == OWNER
            and event["repository"]["full_name"] == REPO and event["sender"]["login"] == OWNER
            and event["ref"] == "refs/heads/main" and event["before"] == BASE
            and event["after"] == head == env["GITHUB_SHA"]
            and not event.get("forced") and not event.get("deleted"))
    require(git("show", "-s", "--format=%P", head) == BASE)
    require({tuple(row.split("\t", 1)) for row in
             git("diff", "--name-status", "--no-renames", BASE, head).splitlines()} == CHANGES)
    require(not git("log", "-1", "--format=%H", BASE, "--", REQUEST))
    require(json.loads(Path(REQUEST).read_text()) == AUTH)
    manifest = json.loads(Path(MANIFEST).read_text())
    digest = manifest.pop("manifest_sha256")
    require(digest == MANIFEST_ID == hashlib.sha256(canonical(manifest).encode()).hexdigest())
    limits = manifest["limits"]
    require(limits["model"] == MODEL and limits["endpoint"] == URL
            and limits["reasoning"] == BODY["reasoning"]["effort"]
            and limits["max_output_tokens"] == BODY["max_output_tokens"]
            and limits["request_timeout_seconds"] == 90)
    for path, sha in manifest["source_sha256"].items():
        require(hashlib.sha256((Path(MANIFEST).parent / path).read_bytes()).hexdigest() == sha)

def probe(key, opener):
    result = {"kind": "CONNECTIVITY_ONLY_NOT_RESEARCH", "manifest_sha256": MANIFEST_ID,
              "model_requested": MODEL, "max_output_tokens": BODY["max_output_tokens"],
              "request_count": 0, "usage": None, "result": "UNCERTAIN"}
    if not key:
        result["result"] = "MISSING_KEY"
        return result
    req = urllib.request.Request(URL, data=canonical(BODY).encode(),
                                 headers={"Authorization": "Bearer " + key,
                                          "Content-Type": "application/json"}, method="POST")
    start = time.monotonic()
    result["request_count"] = 1
    try:
        with opener.open(req, timeout=90) as response:
            result["http_status"] = response.status
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Oversize response")
        obj = json.loads(raw)
        usage = obj.get("usage")
        if isinstance(usage, dict) and all(type(usage.get(k)) is int and usage[k] >= 0
                                          for k in ("input_tokens", "output_tokens")):
            result["usage"] = {k: usage[k] for k in ("input_tokens", "output_tokens")}
        model = _safe_identifier(obj.get("model"), secret=key)
        result["model_observed"] = model
        result["response_id"] = _safe_identifier(obj.get("id"), secret=key)
        status = obj.get("status")
        result["response_status"] = status if status in ("completed", "incomplete", "failed") else "other"
        parts = [c["text"] for i in obj.get("output", []) if i.get("type") == "message"
                 for c in i.get("content", []) if c.get("type") == "output_text"]
        try:
            valid = json.loads("".join(parts)) == {"ok": True}
        except (TypeError, ValueError):
            valid = False
        result["json_valid"] = valid
        if (result["http_status"] == 200 and status == "completed" and valid
                and result["usage"] and result["usage"]["input_tokens"] > 0
                and model and (model == MODEL or model.startswith(MODEL + "-"))
                and result["response_id"]):
            result["result"] = "PASS"
        else:
            result["result"] = "RESPONSE_NOT_VERIFIED"
    except urllib.error.HTTPError as exc:
        result["result"] = "HTTP_REJECTED"
        result["diagnostics"] = _http_error_evidence(exc, secret=key)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        result["result"] = "TRANSPORT_OR_ENVELOPE_ERROR"
        result["diagnostic_type"] = type(exc).__name__
    result["elapsed_seconds"] = max(0.0, time.monotonic() - start)
    return result

class ProbeTests(unittest.TestCase):
    class FakeResponse(io.BytesIO):
        status = 200

    def test_success(self):
        class Fake:
            def open(self, req, timeout):
                assert req.full_url == URL and timeout == 90
                assert json.loads(req.data) == BODY
                return ProbeTests.FakeResponse(canonical({
                    "model": MODEL, "id": "resp_fixture", "status": "completed",
                    "usage": {"input_tokens": 32, "output_tokens": 6},
                    "output": [{"type": "message", "content": [
                        {"type": "output_text", "text": '{"ok":true}'}]}]}).encode())
        r = probe("fixture-secret", Fake())
        self.assertEqual(r["result"], "PASS")
        self.assertEqual(r["request_count"], 1)
        self.assertNotIn("fixture-secret", canonical(r))

    def test_rejection_without_retry_or_secret(self):
        class Fake:
            count = 0
            def open(self, req, timeout):
                self.count += 1
                raise urllib.error.HTTPError(URL, 400, "fixture", {},
                    io.BytesIO(b'{"error":{"code":"invalid_parameter","param":"max_output_tokens","message":"fixture-secret"}}'))
        opener = Fake()
        r = probe("fixture-secret", opener)
        self.assertEqual(r["result"], "HTTP_REJECTED")
        self.assertEqual(r["diagnostics"]["error_code"], "invalid_parameter")
        self.assertEqual(r["diagnostics"]["http_status"], 400)
        self.assertEqual(opener.count, 1)
        self.assertIsNone(r["usage"])
        self.assertNotIn("fixture-secret", canonical(r))

    def test_no_key_no_call(self):
        class Fake:
            def open(self, *_args, **_kwargs):
                raise AssertionError("must not call")
        r = probe("", Fake())
        self.assertEqual(r["request_count"], 0)
        self.assertEqual(r["result"], "MISSING_KEY")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["test", "authorize", "probe"])
    args = p.parse_args()
    if args.mode == "test":
        with patch("socket.socket.connect", side_effect=AssertionError("no network")), \
             patch("socket.create_connection", side_effect=AssertionError("no network")):
            return 0 if unittest.TextTestRunner(verbosity=2).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(ProbeTests)).wasSuccessful() else 1
    authorize()
    if args.mode == "authorize":
        print("Authorized exactly one non-research diagnostic request.")
        return 0
    output = Path(os.environ["RUNNER_TEMP"]) / "trajectory-api-probe.json"
    # Exclusive lock even if the command is accidentally invoked twice.
    with output.open("x", encoding="utf-8") as f:
        f.write(canonical({"kind": "CONNECTIVITY_ONLY_NOT_RESEARCH",
                           "result": "STARTED_USAGE_UNKNOWN"}) + "\n")
        f.flush()
        os.fsync(f.fileno())
    result = probe(os.environ.get("OPENAI_API_KEY", "").strip(),
                   urllib.request.build_opener(NoRedirect()))
    result.update(run_id=os.environ["GITHUB_RUN_ID"], commit=os.environ["GITHUB_SHA"])
    # The recorded response excludes raw provider text and the credential.
    tmp = output.with_suffix(".tmp")
    tmp.write_text(canonical(result) + "\n", encoding="utf-8")
    tmp.replace(output)
    print(canonical(result))
    return 0 if result["result"] == "PASS" else 1

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("Probe stopped: " + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)

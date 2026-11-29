# SPDX-License-Identifier: Apache-2.0
"""Separately authorized transport-only restart of the frozen v0.3 pilot.

No modification to the experiment, original dispatch rules, or previous evidence.
The sole restart exception is bound to the original zero-response HTTP 400 stop.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from scripts import trajectory_ci_v03 as ci
from hiergoal.study_api import _http_error_evidence

WORKFLOW = ".github/workflows/trajectory-v03-resume.yml"
TITLE = "Trajectory v0.3 transport restart "
ARCHIVE = ci.ROOT / "experiments/trajectory/live-v0.3-resume"
OLD_ID = "46259287207"
OLD_COMMIT = "62b0a08ed66ff6b137d33987980ca48941876b88"
OLD_RECEIPT_BLOB = "502e7eb55a8036290bef76cb1facaa05633a9114"
PROBE_ID = "46323339329"
PROBE_COMMIT = "23871eb5353fdebe21de778f92c8706d561fed0d"
PROBE_BLOB = "ce325f7013c5d0a501f47d731f081dae3ee08a0d"
PROBE = ci.ROOT / "experiments/trajectory/diagnostics/key-check-20261130-result.json"
DIAG = "http-error.json"
DIAG_AUDIT = "diagnostic-audit.json"
LINEAGE = {"restart_policy": "transport-only-once-v1", "prior_run_id": OLD_ID,
           "prior_receipt_git_blob": OLD_RECEIPT_BLOB, "connectivity_run_id": PROBE_ID,
           "connectivity_result_git_blob": PROBE_BLOB}
require, load, save = ci.require, ci.load, ci.save
live = ci.live

def blob(path):
    b = Path(path).read_bytes()
    return hashlib.sha1(("blob " + str(len(b)) + "\0").encode() + b).hexdigest()

def identity(run_id, phase, commit):
    return {**ci.identity(run_id, phase, commit), "workflow": WORKFLOW}

def archive_path(run_id):
    require(re.fullmatch(r"[1-9][0-9]{0,19}", str(run_id)), "invalid run id")
    return ARCHIVE / ("run-" + str(run_id) + "-attempt-1")

def old_evidence():
    m = ci.frozen()
    old = ci.archive_path(OLD_ID)
    require(blob(old / "receipt.json") == OLD_RECEIPT_BLOB, "original receipt changed")
    receipt = ci.verify_public(old, ci.identity(OLD_ID, "screen", OLD_COMMIT))
    audit = live.audit_run(old, m, "screen")
    require(audit == load(old / "summary.json") == load(old / "ci-audit.json"),
            "original replay differs")
    require(receipt["runner_outcome"] == "failure"
            and load(old / "execution.json")["state"] == "STOPPED"
            and audit["audit"] == "PASS" and not audit["complete"]
            and audit["calls_started"] == 1 and audit["known_tokens"] == 0
            and not audit["complete_usage"] and not audit["observed_models"]
            and not audit["screen_eligible"], "original run is not eligible for restart")
    rows = audit["rows"]
    require(len(rows) == 6 and rows[0]["status"] == "UNCERTAIN"
            and rows[0]["reason"] == "transport" and rows[0]["ticks"] == 0
            and all(r["status"] == "NOT_RUN" for r in rows[1:]), "original outcomes exist")
    trace = [json.loads(x) for x in (old / (rows[0]["slot"] + ".jsonl")).read_text().splitlines()]
    require([r["kind"] for r in trace] == ["initial", "request", "transport_error", "result"]
            and trace[2]["code"] == "HTTP_400", "original was not a zero-response HTTP rejection")
    require(blob(PROBE) == PROBE_BLOB, "connectivity result changed")
    p = load(PROBE)
    require(p["kind"] == "CONNECTIVITY_ONLY_NOT_RESEARCH" and p["result"] == "PASS"
            and p["http_status"] == 200 and p["json_valid"] is True and p["request_count"] == 1
            and p["manifest_sha256"] == ci.MANIFEST and p["run_id"] == PROBE_ID
            and p["commit"] == PROBE_COMMIT and p["model_observed"] == m["limits"]["model"]
            and p["max_output_tokens"] == m["limits"]["max_output_tokens"],
            "connectivity check not verified")
    return m

def check_event(event, env):
    ident, sid = ci.check_event(event, env)
    return {**ident, "workflow": WORKFLOW}, sid

def check_run(run, expected):
    # Same admission rules as original, with an explicitly separate workflow/title.
    require(run["path"] == WORKFLOW and run["display_title"] == TITLE + expected["phase"],
            "restart workflow or mode mismatch")
    ci.check_run({**run, "path": ci.WORKFLOW,
                  "display_title": "Trajectory v0.3 " + expected["phase"]},
                 {**expected, "workflow": ci.WORKFLOW})

def unique(current, runs, phase):
    order = (current["created_at"], int(current["id"]))
    require(any(str(r["id"]) == str(current["id"]) for r in runs),
            "current dispatch not found")
    for r in runs:
        if (r["display_title"] == TITLE + phase and r["event"] == "workflow_dispatch"
                and r["head_branch"] == "main"
                and (r["created_at"], int(r["id"])) < order):
            raise ValueError("earlier restart phase exists; no further rerun")
    for receipt in ARCHIVE.glob("run-*-attempt-1/receipt.json"):
        require(load(receipt)["identity"]["phase"] != phase, "prior permanent restart exists")

def workflow_runs():
    rows = []
    for page in range(1, 21):
        r = ci.api("/actions/workflows/trajectory-v03-resume.yml/runs?branch=main"
                   "&event=workflow_dispatch&per_page=100&page=" + str(page))
        rows.extend(r["workflow_runs"])
        if len(r["workflow_runs"]) < 100:
            return rows
    raise ValueError("bounded run history incomplete")

def screen_evidence(sid, m, prior_commit=None):
    path = archive_path(sid)
    expected = identity(sid, "screen", prior_commit or load(path / "receipt.json")["identity"]["commit"])
    receipt = verify_public(path, expected)
    audit = live.audit_run(path, m, "screen")
    require(receipt["runner_outcome"] == "success" and
            audit == load(path / "summary.json") == load(path / "ci-audit.json")
            and audit["complete"] and audit["screen_eligible"],
            "screen stop rule; no evaluation authorized")
    return path, hashlib.sha256((path / "receipt.json").read_bytes()).hexdigest()

def authorize(output):
    m = old_evidence()
    auth, sid = check_event(load(os.environ["GITHUB_EVENT_PATH"]), os.environ)
    current = ci.api("/actions/runs/" + auth["run_id"])
    check_run(current, auth)
    unique(current, workflow_runs(), auth["phase"])
    prior = ci.api("/actions/runs/" + OLD_ID)
    ci.check_run(prior, ci.identity(OLD_ID, "screen", OLD_COMMIT))
    require(prior["status"] == "completed" and prior["conclusion"] == "failure",
            "original stop not confirmed")
    probe = ci.api("/actions/runs/" + PROBE_ID)
    require(probe["status"] == "completed" and probe["conclusion"] == "success"
            and probe["head_sha"] == PROBE_COMMIT and probe["run_attempt"] == 1
            and str(probe["id"]) == PROBE_ID
            and probe["path"] == ".github/workflows/trajectory-api-probe.yml",
            "connectivity workflow not confirmed")
    auth.update(LINEAGE, screen_run_id=sid)
    if auth["phase"] == "evaluation":
        screen = ci.api("/actions/runs/" + sid)
        check_run(screen, identity(sid, "screen", screen["head_sha"]))
        require(screen["status"] == "completed" and screen["conclusion"] == "success",
                "restart screen workflow not complete")
        _, sha = screen_evidence(sid, m, screen["head_sha"])
        auth["screen_receipt_sha256"] = sha
    save(output, auth)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write("phase=" + auth["phase"] + "\nscreen_run_id=" + sid + "\n")
    print("Authorized restart phase: " + auth["phase"])

class DiagnosticOpener:
    """Preserves the original response parser, request bytes, and failure type."""
    def __init__(self, opener, key, destination):
        self.opener, self.key, self.destination = opener, key, Path(destination)

    def open(self, request, timeout):
        require(request.full_url == live.LIMIT["endpoint"] and
                request.get_method() == "POST" and timeout == live.LIMIT["request_timeout_seconds"],
                "unexpected request transport")
        start = time.monotonic()
        try:
            return self.opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            # Bounded allowlisted fields only; no provider message/body/headers
            # other than identifiers and numeric values. The old runner still
            # sees the same HTTPError and stops without retry.
            status = error.code
            try:
                details = _http_error_evidence(error, secret=self.key)
            except Exception:
                details = {"http_status": status, "error_body_status": "diagnostic_unavailable"}
            value = {"request_sha256": hashlib.sha256(request.data).hexdigest(),
                     "elapsed_seconds": max(0.0, time.monotonic() - start),
                     "diagnostics": details}
            try:
                with self.destination.open("x", encoding="utf-8") as f:
                    f.write(live.canonical(value) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
            except OSError:
                # Preserve original transport classification. The export
                # audit explicitly marks a missing sidecar.
                pass
            raise

def run_frozen(phase, output, diagnostic, *, screen=None, opener=None):
    original = live.Responses
    created = False
    def factory(*, approved=False):
        nonlocal created
        require(approved and not created, "one original responder per phase")
        created = True
        key = os.environ.get("OPENAI_API_KEY", "").strip()
        require(bool(key), "missing credential")
        wrapped = DiagnosticOpener(opener if opener is not None else
                                   urllib.request.build_opener(live.NoRedirect()),
                                   key, diagnostic)
        return original(approved=approved, opener=wrapped)
    args = [phase, "--output", str(output), "--approve-paid-api"]
    if phase == "evaluation":
        require(screen is not None, "screen evidence required")
        args += ["--screen-evidence", str(screen)]
    # Only dependency injection; live.main, trial, body_for, budget enforcement,
    # semantic replay, and all manifest-fingerprinted sources are unchanged.
    with patch.object(live, "Responses", factory):
        return live.main(args)

def execute(output, diagnostic, authorization):
    m = old_evidence()
    ident, sid = check_event(load(os.environ["GITHUB_EVENT_PATH"]), os.environ)
    auth = load(authorization)
    require(all(auth.get(k) == v for k, v in {**ident, **LINEAGE, "screen_run_id": sid}.items()),
            "authorization mismatch")
    require(not Path(output).exists() and not Path(diagnostic).exists(), "refusing overwrite")
    screen = None
    if ident["phase"] == "evaluation":
        screen, sha = screen_evidence(sid, m)
        require(auth["screen_receipt_sha256"] == sha, "screen receipt changed")
    return run_frozen(ident["phase"], output, diagnostic, screen=screen)

def diagnostic_audit(path, audit):
    if audit.get("audit") != "PASS":
        return {"status": "UNCERTAIN", "reason": "trace audit incomplete"}
    failures = []
    for f in path.glob("*.jsonl"):
        rows = [json.loads(l) for l in f.read_text().splitlines()]
        for i, row in enumerate(rows):
            if row["kind"] == "transport_error" and re.fullmatch(r"HTTP_[1-5][0-9]{2}", row["code"]):
                require(i > 0 and rows[i-1]["kind"] == "request", "invalid transport sequence")
                failures.append((hashlib.sha256(live.canonical(rows[i-1]["body"]).encode()).hexdigest(),
                                 int(row["code"][5:])))
    if not failures:
        return {"status": "INVALID" if (path / DIAG).exists() else "NO_HTTP_ERROR"}
    if not (path / DIAG).exists():
        return {"status": "MISSING", "http_errors": len(failures)}
    try:
        d = load(path / DIAG)
        ok = (len(failures) == 1 and
              (d["request_sha256"], d["diagnostics"]["http_status"]) == failures[0])
    except (ValueError, TypeError, KeyError):
        ok = False
    return {"status": "PASS" if ok else "INVALID", "http_errors": len(failures)}

def names(phase):
    return ci.allowed_names(phase) | {DIAG, DIAG_AUDIT}

def verify_public(path, expected):
    receipt = load(path / "receipt.json")
    require(receipt["identity"] == expected, "restart receipt identity mismatch")
    files = ci.scan(path, names(expected["phase"]) | {"receipt.json"})
    files.pop("receipt.json")
    require(files == receipt["files"], "restart publication checksum mismatch")
    require({"authorization.json", "ci-host.json", "ci-audit.json", DIAG_AUDIT} <= files.keys(),
            "missing restart evidence")
    auth = load(path / "authorization.json")
    require(all(auth.get(k) == v for k, v in {**expected, **LINEAGE}.items())
            and auth["screen_run_id"] == receipt["screen_run_id"], "restart authorization mismatch")
    require(load(path / DIAG_AUDIT) == diagnostic_audit(path, load(path / "ci-audit.json")),
            "diagnostic linkage mismatch")
    return receipt

def export(source, destination, authorization, runner_outcome, diagnostic):
    auth = load(authorization)
    expected = identity(auth["run_id"], auth["phase"], auth["commit"])
    require(all(auth.get(k) == v for k, v in {**expected, **LINEAGE}.items()), "authorization mismatch")
    m = ci.frozen()
    destination.mkdir(parents=True, exist_ok=False)
    if source.exists():
        ci.scan(source, ci.allowed_names(auth["phase"]) -
                {"authorization.json", "ci-host.json", "ci-audit.json"})
        for p in source.iterdir():
            (destination / p.name).write_bytes(p.read_bytes())
        try:
            audit = live.audit_run(destination, m, auth["phase"])
            if (destination / "summary.json").exists():
                require(audit == load(destination / "summary.json"), "summary mismatch")
        except Exception as exc:
            audit = {"audit": "INCOMPLETE_OR_INVALID", "complete": False, "efficacy": "UNCERTAIN",
                     "diagnostic_type": type(exc).__name__, "assigned": len(m["slots"][auth["phase"]]),
                     "calls_started": None, "known_tokens": None, "complete_usage": False}
    else:
        audit = {"audit": "NOT_STARTED", "complete": False, "efficacy": "UNCERTAIN",
                 "assigned": len(m["slots"][auth["phase"]]), "calls_started": 0,
                 "known_tokens": 0, "complete_usage": True,
                 "rows": [{"slot": s["slot"], "status": "NOT_RUN"} for s in m["slots"][auth["phase"]]]}
    if diagnostic.exists():
        require(diagnostic.is_file() and not diagnostic.is_symlink(), "invalid diagnostic")
        b = diagnostic.read_bytes()
        require(len(b) <= 32768 and ci.SECRET.search(b) is None, "unsafe diagnostic")
        (destination / DIAG).write_bytes(b)
    da = diagnostic_audit(destination, audit)
    save(destination / DIAG_AUDIT, da)
    save(destination / "ci-audit.json", audit)
    save(destination / "ci-host.json", ci.host())
    save(destination / "authorization.json", auth)
    files = ci.scan(destination, names(auth["phase"]))
    save(destination / "receipt.json", {"identity": expected, "screen_run_id": auth["screen_run_id"],
                                        "runner_outcome": runner_outcome, "files": files})
    verify_public(destination, expected)
    require(runner_outcome != "success" or
            (audit.get("audit") == "PASS" and audit.get("complete") is True
             and da["status"] == "NO_HTTP_ERROR"), "successful runner lacks complete audit")
    print("Transport diagnostic audit: " + da["status"])

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("check-prior")
    a = sub.add_parser("authorize")
    a.add_argument("--output", type=Path, required=True)
    a = sub.add_parser("execute")
    a.add_argument("--output", type=Path, required=True)
    a.add_argument("--diagnostic", type=Path, required=True)
    a.add_argument("--authorization", type=Path, required=True)
    a = sub.add_parser("export")
    a.add_argument("--source", type=Path, required=True)
    a.add_argument("--destination", type=Path, required=True)
    a.add_argument("--diagnostic", type=Path, required=True)
    a.add_argument("--authorization", type=Path, required=True)
    a.add_argument("--runner-outcome", choices=("success", "failure", "cancelled", "skipped"), required=True)
    a = sub.add_parser("verify")
    a.add_argument("--path", type=Path, required=True)
    a.add_argument("--phase", choices=("screen", "evaluation"), required=True)
    a.add_argument("--run-id", required=True)
    a.add_argument("--commit", required=True)
    args = p.parse_args(argv)
    if args.command == "check-prior":
        old_evidence()
        print("Original zero-response stop and separate diagnostic verified; no inference.")
    elif args.command == "authorize":
        authorize(args.output)
    elif args.command == "execute":
        return execute(args.output, args.diagnostic, args.authorization)
    elif args.command == "export":
        export(args.source, args.destination, args.authorization, args.runner_outcome, args.diagnostic)
    else:
        verify_public(args.path, identity(args.run_id, args.phase, args.commit))
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("Trajectory restart stopped: " + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)

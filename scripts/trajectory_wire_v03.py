# SPDX-License-Identifier: Apache-2.0
"""JSON-mode input compatibility revision, separate from both stopped v0.3 runs.

Frozen logical experiment unchanged; actual wire bytes and prefix are audited.
No implicit retry, fallback, or modification of the previous evidence.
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
from scripts import trajectory_resume_v03 as previous
from hiergoal.study_api import _http_error_evidence

WORKFLOW = ".github/workflows/trajectory-v03-jsonfix.yml"
TITLE = "Trajectory v0.3 JSON input fix "
ARCHIVE = ci.ROOT / "experiments/trajectory/live-v0.3-jsonfix"
OLD_ID = "46259287207"
OLD_COMMIT = "62b0a08ed66ff6b137d33987980ca48941876b88"
OLD_RECEIPT_BLOB = "502e7eb55a8036290bef76cb1facaa05633a9114"
PROBE_ID = "46323339329"
PROBE_COMMIT = "23871eb5353fdebe21de778f92c8706d561fed0d"
PROBE_BLOB = "ce325f7013c5d0a501f47d731f081dae3ee08a0d"
PROBE = ci.ROOT / "experiments/trajectory/diagnostics/key-check-20261130-result.json"
DIAG = "http-error.json"
DIAG_AUDIT = "diagnostic-audit.json"
SECOND_ID = "46488918253"
SECOND_COMMIT = "d514fe7dbc810842917525658548ae725c72e854"
SECOND_RECEIPT_BLOB = "257dde5af6003c4cd29264bd6818e0eb7715de7e"
SECOND_DIAG_BLOB = "b35f7e1ff1d877aca66da602f3279c77553d3f29"
PREFIX = "Return a JSON object.\n"
WIRE_VERSION = "json-input-prefix-v1"
WIRE_LOG = "wire-requests.ndjson"
WIRE_AUDIT = "wire-audit.json"
LINEAGE = {**previous.LINEAGE, "restart_policy": "json-input-fix-once-v1",
           "second_stopped_run_id": SECOND_ID, "second_receipt_git_blob": SECOND_RECEIPT_BLOB,
           "second_diagnostic_git_blob": SECOND_DIAG_BLOB,
           "wire_version": WIRE_VERSION, "input_prefix": PREFIX}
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
    m = previous.old_evidence()
    old = ci.archive_path(OLD_ID)
    second = previous.archive_path(SECOND_ID)
    require(blob(second / "receipt.json") == SECOND_RECEIPT_BLOB
            and blob(second / DIAG) == SECOND_DIAG_BLOB, "second evidence changed")
    receipt = previous.verify_public(second, previous.identity(SECOND_ID, "screen", SECOND_COMMIT))
    audit = live.audit_run(second, m, "screen")
    require(receipt["runner_outcome"] == "failure"
            and load(second / "execution.json")["state"] == "STOPPED"
            and audit == load(second / "summary.json") == load(second / "ci-audit.json")
            and audit == live.audit_run(old, m, "screen")
            and not audit["complete"] and not audit["observed_models"]
            and audit["calls_started"] == 1 and not audit["complete_usage"],
            "previous model outcomes exist or replay differs")
    slot = audit["rows"][0]["slot"] + ".jsonl"
    require((second / slot).read_bytes() == (old / slot).read_bytes(),
            "stopped traces differ")
    diag = load(second / DIAG)["diagnostics"]
    require(diag["http_status"] == 400 and diag["error_type"] == "invalid_request_error"
            and diag["error_param"] == "input"
            and load(second / DIAG_AUDIT) == {"status": "PASS", "http_errors": 1},
            "input rejection not confirmed")
    body = json.loads((second / slot).read_text().splitlines()[1])["body"]
    require(body["text"] == {"format": {"type": "json_object"}}
            and "json" not in body["input"].lower()
            and "json" in body["instructions"].lower(),
            "documented JSON-mode prerequisite not reproduced")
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
        r = ci.api("/actions/workflows/trajectory-v03-jsonfix.yml/runs?branch=main"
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
    require(receipt["runner_outcome"] == "success" and load(path / WIRE_AUDIT)["status"] == "PASS" and
            audit == load(path / "summary.json") == load(path / "ci-audit.json")
            and audit["complete"] and audit["screen_eligible"],
            "screen stop rule; no evaluation authorized")
    return path, hashlib.sha256((path / "receipt.json").read_bytes()).hexdigest()


# Non-research corrected-wire probe; screen must use the same commit.
WIRE_PROBE_WORKFLOW = ".github/workflows/trajectory-v03-jsonfix-probe.yml"
WIRE_PROBE_TITLE = "Trajectory v0.3 corrected-wire probe"
WIRE_PROBE_STEP = "One corrected-wire API diagnostic"

def probe_runs():
    rows = []
    for page in range(1, 21):
        response = ci.api("/actions/workflows/trajectory-v03-jsonfix-probe.yml/runs?"
                          "branch=main&event=workflow_dispatch&per_page=100&page=" + str(page))
        rows.extend(response["workflow_runs"])
        if len(response["workflow_runs"]) < 100:
            return rows
    raise ValueError("bounded probe history incomplete")

def check_probe_identity(run, commit):
    require(run["path"] == WIRE_PROBE_WORKFLOW
            and run["display_title"] == WIRE_PROBE_TITLE
            and run["event"] == "workflow_dispatch" and run["head_branch"] == "main"
            and run["run_attempt"] == 1 and run["head_sha"] == commit
            and run["actor"]["login"] == ci.OWNER
            and run["triggering_actor"]["login"] == ci.OWNER
            and re.fullmatch(r"[1-9][0-9]{0,19}", str(run["id"])),
            "corrected-wire probe identity mismatch")

def check_probe_success(run, commit, jobs):
    check_probe_identity(run, commit)
    require(run["status"] == "completed" and run["conclusion"] == "success",
            "corrected-wire probe did not complete successfully")
    require(len(jobs) == 1 and jobs[0]["name"] == "probe"
            and jobs[0]["status"] == "completed" and jobs[0]["conclusion"] == "success",
            "corrected-wire probe job incomplete")
    for name in (WIRE_PROBE_STEP, "Retain sanitized probe evidence"):
        steps = [s for s in jobs[0]["steps"] if s["name"] == name]
        require(len(steps) == 1 and steps[0]["status"] == "completed"
                and steps[0]["conclusion"] == "success", "required probe step did not pass")
    return str(run["id"])

def verify_probe_run(run_id, commit):
    require(re.fullmatch(r"[1-9][0-9]{0,19}", str(run_id)), "invalid probe run id")
    run = ci.api("/actions/runs/" + str(run_id))
    require(str(run["id"]) == str(run_id), "probe run id mismatch")
    jobs = ci.api("/actions/runs/" + str(run_id) + "/jobs?per_page=100")
    require(jobs["total_count"] == len(jobs["jobs"]), "incomplete probe jobs")
    return check_probe_success(run, commit, jobs["jobs"])

def successful_probe(commit):
    rows = [r for r in probe_runs() if r.get("head_sha") == commit]
    require(len(rows) == 1, "run corrected-wire probe once at this exact commit before screen")
    return verify_probe_run(str(rows[0]["id"]), commit)

def check_probe_authorization(auth, expected):
    require(isinstance(auth.get("probe_run_id"), str)
            and re.fullmatch(r"[1-9][0-9]{0,19}", auth["probe_run_id"])
            and isinstance(auth.get("probe_commit"), str)
            and re.fullmatch(r"[a-f0-9]{40}", auth["probe_commit"]),
            "missing corrected-wire probe reference")
    if expected["phase"] == "screen":
        require(auth["probe_commit"] == expected["commit"], "probe commit differs from screen")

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
    second = ci.api("/actions/runs/" + SECOND_ID)
    previous.check_run(second, previous.identity(SECOND_ID, "screen", SECOND_COMMIT))
    require(second["status"] == "completed" and second["conclusion"] == "failure",
            "second stop not confirmed")
    probe = ci.api("/actions/runs/" + PROBE_ID)
    require(probe["status"] == "completed" and probe["conclusion"] == "success"
            and probe["head_sha"] == PROBE_COMMIT and probe["run_attempt"] == 1
            and str(probe["id"]) == PROBE_ID
            and probe["path"] == ".github/workflows/trajectory-api-probe.yml",
            "connectivity workflow not confirmed")
    auth.update(LINEAGE, screen_run_id=sid)
    if auth["phase"] == "screen":
        auth.update(probe_run_id=successful_probe(auth["commit"]), probe_commit=auth["commit"])
    if auth["phase"] == "evaluation":
        screen = ci.api("/actions/runs/" + sid)
        check_run(screen, identity(sid, "screen", screen["head_sha"]))
        require(screen["status"] == "completed" and screen["conclusion"] == "success",
                "restart screen workflow not complete")
        path, sha = screen_evidence(sid, m, screen["head_sha"])
        prior_auth = load(path / "authorization.json")
        auth.update(probe_run_id=verify_probe_run(prior_auth["probe_run_id"], prior_auth["probe_commit"]),
                    probe_commit=prior_auth["probe_commit"])
        auth["screen_receipt_sha256"] = sha
    check_probe_authorization(auth, auth)
    save(output, auth)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write("phase=" + auth["phase"] + "\nscreen_run_id=" + sid + "\n")
    print("Authorized restart phase: " + auth["phase"])

def wire_body(logical):
    require(logical.get("text") == {"format": {"type": "json_object"}}
            and isinstance(logical.get("input"), str), "unexpected logical input")
    require(isinstance(json.loads(logical["input"]), dict), "expected frozen JSON object")
    # Identical task/state/history and all other parameters; only the
    # redundant output-format instruction is added to the input string.
    return {**logical, "input": PREFIX + logical["input"]}

def wire_record(logical):
    before = live.canonical(logical).encode()
    after = live.canonical(wire_body(logical)).encode()
    allowed = len(after) <= live.LIMIT["max_request_bytes"]
    return {"wire_version": WIRE_VERSION,
            "logical_sha256": hashlib.sha256(before).hexdigest(),
            "wire_sha256": hashlib.sha256(after).hexdigest(),
            "logical_bytes": len(before), "wire_bytes": len(after),
            "disposition": "SEND_INTENT" if allowed else "BLOCKED_WIRE_SIZE"}

def wire_path(diagnostic):
    p = Path(diagnostic)
    return p.with_name(p.stem + "-wire.jsonl")

class DiagnosticOpener(previous.DiagnosticOpener):
    def open(self, request, timeout):
        logical = json.loads(request.data)
        require(request.data == live.canonical(logical).encode(), "noncanonical request")
        record = wire_record(logical)
        # Write ahead of the transport, never claim a provider received the
        # request solely from this record. Audit ties it to original traces.
        with wire_path(self.destination).open("a", encoding="utf-8") as f:
            f.write(live.canonical(record) + "\n")
            f.flush()
            os.fsync(f.fileno())
        require(record["disposition"] == "SEND_INTENT", "wire byte cap reached")
        data = live.canonical(wire_body(logical)).encode()
        fixed = urllib.request.Request(request.full_url, data=data,
                                        headers=dict(request.header_items()),
                                        method=request.get_method())
        return super().open(fixed, timeout)

def wire_audit(path, audit):
    if audit.get("audit") != "PASS":
        return {"status": "UNCERTAIN", "reason": "trace audit incomplete"}
    expected = []
    try:
        for slot in ci.frozen()["slots"][audit["split"]]:
            f = path / (slot["slot"] + ".jsonl")
            if not f.exists():
                continue
            rows = [json.loads(l) for l in f.read_text().splitlines()]
            for i, row in enumerate(rows):
                if row["kind"] == "request":
                    record = wire_record(row["body"])
                    if record["disposition"] != "SEND_INTENT":
                        require(rows[i + 1]["kind"] == "transport_error",
                                "blocked wire request had a response")
                    expected.append(record)
        found = [json.loads(l) for l in (path / WIRE_LOG).read_text().splitlines()] if (path / WIRE_LOG).exists() else []
        valid = found == expected and len(expected) == audit["calls_started"]
        return {"status": "PASS" if valid else "INVALID", "logical_requests": len(expected),
                "wire_intents": sum(r["disposition"] == "SEND_INTENT" for r in found),
                "wire_size_blocked": sum(r["disposition"] == "BLOCKED_WIRE_SIZE" for r in found)}
    except (ValueError, OSError, KeyError, TypeError, IndexError):
        return {"status": "INVALID", "reason": "wire record unreadable"}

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
    # Logical experiment unchanged. Actual wire input gets the recorded prefix;
    # both logical and physical byte bounds are enforced. No retries.
    with patch.object(live, "Responses", factory):
        return live.main(args)

def execute(output, diagnostic, authorization):
    m = old_evidence()
    ident, sid = check_event(load(os.environ["GITHUB_EVENT_PATH"]), os.environ)
    auth = load(authorization)
    require(all(auth.get(k) == v for k, v in {**ident, **LINEAGE, "screen_run_id": sid}.items()),
            "authorization mismatch")
    check_probe_authorization(auth, ident)
    require(not Path(output).exists() and not Path(diagnostic).exists()
            and not wire_path(diagnostic).exists(), "refusing overwrite")
    screen = None
    if ident["phase"] == "evaluation":
        screen, sha = screen_evidence(sid, m)
        require(auth["screen_receipt_sha256"] == sha, "screen receipt changed")
        prior_auth = load(screen / "authorization.json")
        require(all(auth[k] == prior_auth[k] for k in ("probe_run_id", "probe_commit")),
                "screen probe lineage changed")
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
                failures.append((wire_record(rows[i-1]["body"])["wire_sha256"],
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
    return ci.allowed_names(phase) | {DIAG, DIAG_AUDIT, WIRE_LOG, WIRE_AUDIT}

def verify_public(path, expected):
    receipt = load(path / "receipt.json")
    require(receipt["identity"] == expected, "restart receipt identity mismatch")
    files = ci.scan(path, names(expected["phase"]) | {"receipt.json"})
    files.pop("receipt.json")
    require(files == receipt["files"], "restart publication checksum mismatch")
    require({"authorization.json", "ci-host.json", "ci-audit.json", DIAG_AUDIT, WIRE_AUDIT} <= files.keys(),
            "missing restart evidence")
    auth = load(path / "authorization.json")
    require(all(auth.get(k) == v for k, v in {**expected, **LINEAGE}.items())
            and auth["screen_run_id"] == receipt["screen_run_id"], "restart authorization mismatch")
    check_probe_authorization(auth, expected)
    require(load(path / DIAG_AUDIT) == diagnostic_audit(path, load(path / "ci-audit.json")),
            "diagnostic linkage mismatch")
    require(load(path / WIRE_AUDIT) == wire_audit(path, load(path / "ci-audit.json")),
            "wire audit mismatch")
    return receipt

def export(source, destination, authorization, runner_outcome, diagnostic):
    auth = load(authorization)
    expected = identity(auth["run_id"], auth["phase"], auth["commit"])
    require(all(auth.get(k) == v for k, v in {**expected, **LINEAGE}.items()), "authorization mismatch")
    check_probe_authorization(auth, expected)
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
    wire = wire_path(diagnostic)
    if wire.exists():
        require(wire.is_file() and not wire.is_symlink(), "invalid wire record")
        b = wire.read_bytes()
        require(len(b) <= 8 * 1024 * 1024 and ci.SECRET.search(b) is None, "unsafe wire record")
        (destination / WIRE_LOG).write_bytes(b)
    wa = wire_audit(destination, audit)
    da = diagnostic_audit(destination, audit)
    save(destination / WIRE_AUDIT, wa)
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
             and da["status"] == "NO_HTTP_ERROR" and wa["status"] == "PASS"), "successful runner lacks complete audit")
    print("Transport diagnostic audit: " + da["status"] + "; wire audit: " + wa["status"])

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
        print("Both zero-response stops and documented JSON input defect verified; no inference.")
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

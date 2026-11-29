# SPDX-License-Identifier: Apache-2.0
"""CI admission and inert-evidence adapter. The v0.3 experiment is unchanged."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import re
import sys
import urllib.request
from pathlib import Path

REPO = "Unjuno/hiergoal-lab"
OWNER = "Unjuno"
WORKFLOW = ".github/workflows/trajectory-v03.yml"
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "experiments/trajectory/v0.3"
ARCHIVE = ROOT / "experiments/trajectory/live-v0.3"
MANIFEST = "59a6fa4a1826f74c1cd5bc03962d8748c5ed060af193b15b401c8b6a9de35db7"
sys.path.insert(0, str(SOURCE))
import live

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def save(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                    indent=2, allow_nan=False) + "\n", encoding="utf-8")

def require(condition, message):
    if not condition:
        raise ValueError(message)

def frozen():
    m = load(SOURCE / "LIVE_MANIFEST.json")
    live.verify_manifest(m)
    require(m["manifest_sha256"] == MANIFEST, "unexpected manifest")
    return m

def archive_path(run_id):
    require(re.fullmatch(r"[1-9][0-9]{0,19}", str(run_id)), "invalid run id")
    return ARCHIVE / ("run-" + str(run_id) + "-attempt-1")

def identity(run_id, phase, commit):
    require(phase in ("screen", "evaluation"), "unknown phase")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", str(run_id)), "invalid run id")
    require(re.fullmatch(r"[a-f0-9]{40}", commit), "invalid commit")
    return {"repository": REPO, "workflow": WORKFLOW, "run_id": str(run_id),
            "attempt": "1", "phase": phase, "commit": commit,
            "manifest_sha256": MANIFEST}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("GitHub redirect forbidden")

def api(path):
    token = os.environ.get("GH_TOKEN", "")
    require(bool(token), "missing read-only GitHub token")
    require(path.startswith("/actions/"), "invalid GitHub API path")
    req = urllib.request.Request("https://api.github.com/repos/" + REPO + path,
                                 headers={"Authorization": "Bearer " + token,
                                          "Accept": "application/vnd.github+json",
                                          "User-Agent": "hiergoal-trajectory-ci"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as fp:
        raw = fp.read(8_000_001)
    require(len(raw) <= 8_000_000, "oversize GitHub response")
    return json.loads(raw)

def check_run(run, expected):
    require(str(run["id"]) == expected["run_id"], "run id mismatch")
    require(run["path"] == WORKFLOW and run["head_branch"] == "main"
            and run["event"] == "workflow_dispatch"
            and run["run_attempt"] == 1, "run admission mismatch")
    require(run["actor"]["login"] == OWNER
            and run["triggering_actor"]["login"] == OWNER, "run actor mismatch")
    require(run["display_title"] == "Trajectory v0.3 " + expected["phase"],
            "run mode mismatch")
    require(run["head_sha"] == expected["commit"], "run commit mismatch")

def check_unique(current, runs, phase):
    # Never repeat a dispatched paid phase under this protocol, even if it
    # failed before inference. A new protocol requires separate review.
    order = (current["created_at"], int(current["id"]))
    title = "Trajectory v0.3 " + phase
    for r in runs:
        if (r["display_title"] == title and r["event"] == "workflow_dispatch"
                and r["head_branch"] == "main"
                and (r["created_at"], int(r["id"])) < order):
            raise ValueError("earlier phase dispatch exists; no reroll")
    return True

def workflow_runs():
    rows = []
    for page in range(1, 21):
        r = api("/actions/workflows/trajectory-v03.yml/runs?branch=main"
                "&event=workflow_dispatch&per_page=100&page=" + str(page))
        rows.extend(r["workflow_runs"])
        if len(r["workflow_runs"]) < 100:
            return rows
    raise ValueError("cannot establish unique phase from bounded run list")

def check_event(event, env):
    require(env["GITHUB_REPOSITORY"] == REPO and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"] == "1"
            and env["GITHUB_ACTOR"] == env["GITHUB_TRIGGERING_ACTOR"] == OWNER,
            "explicit owner dispatch on main, first attempt only")
    require(event["repository"]["full_name"] == REPO
            and event["sender"]["login"] == OWNER, "event identity mismatch")
    inputs = event["inputs"]
    phase = inputs["mode"]
    sid = inputs.get("screen_run_id", "")
    require(phase in ("screen", "evaluation"), "not a paid phase")
    require((phase == "screen" and sid == "") or
            (phase == "evaluation" and re.fullmatch(r"[1-9][0-9]{0,19}", sid)),
            "invalid screen evidence reference")
    return identity(env["GITHUB_RUN_ID"], phase, env["GITHUB_SHA"]), sid

def authorize(output):
    m = frozen()
    auth, sid = check_event(load(os.environ["GITHUB_EVENT_PATH"]), os.environ)
    current = api("/actions/runs/" + auth["run_id"])
    check_run(current, auth)
    check_unique(current, workflow_runs(), auth["phase"])
    # Local archive is another durable lock against repeating a phase if
    # an earlier Actions run is deleted.
    if ARCHIVE.exists():
        for receipt in ARCHIVE.glob("run-*-attempt-1/receipt.json"):
            require(load(receipt)["identity"]["phase"] != auth["phase"],
                    "prior permanent evidence exists for phase")
    auth["screen_run_id"] = sid
    if auth["phase"] == "evaluation":
        prior = api("/actions/runs/" + sid)
        expect = identity(sid, "screen", prior["head_sha"])
        check_run(prior, expect)
        require(prior["status"] == "completed" and prior["conclusion"] == "success",
                "screen workflow not successfully completed")
        path = archive_path(sid)
        receipt = verify_public(path, expect)
        require(receipt["runner_outcome"] == "success", "screen runner unsuccessful")
        audit = live.audit_run(path, m, "screen")
        require(audit == load(path / "summary.json")
                and audit == load(path / "ci-audit.json")
                and audit["complete"] and audit["screen_eligible"],
                "screen stop rule; no evaluation authorized")
        auth["screen_receipt_sha256"] = hashlib.sha256(
            (path / "receipt.json").read_bytes()).hexdigest()
    save(output, auth)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fp:
        fp.write("phase=" + auth["phase"] + "\nscreen_run_id=" + sid + "\n")

# Publication is inert: bounded allowlist, byte checksums and credential-pattern
# checks, no execution of model output. Actual key never reaches this process.
SECRET = re.compile(rb"(?i)(?:sk-(?:proj-|svcacct-|admin-)?[a-z0-9_-]{24,}|gh[pousr]_[a-z0-9]{25,}|github_pat_[a-z0-9_]{25,})")
FIXED_NAMES = {"manifest.json", "execution.json", "summary.json", "authorization.json",
               "ci-audit.json", "ci-host.json"}
def allowed_names(phase):
    return FIXED_NAMES | {s["slot"] + ".jsonl" for s in frozen()["slots"][phase]}

def scan(path, names):
    require(path.is_dir() and not path.is_symlink(), "invalid evidence directory")
    files = {}
    total = 0
    for p in sorted(path.iterdir()):
        require(p.name in names and p.is_file() and not p.is_symlink(),
                "unexpected evidence entry")
        b = p.read_bytes()
        require(len(b) <= 8 * 1024 * 1024, "evidence file too large")
        total += len(b)
        require(total <= 64 * 1024 * 1024, "evidence bundle too large")
        require(SECRET.search(b) is None, "credential-like evidence withheld")
        files[p.name] = {"size": len(b), "sha256": hashlib.sha256(b).hexdigest()}
    return files

def host():
    cpu = None
    mhz = []
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
            if line.startswith("cpu MHz"):
                mhz.append(float(line.split(":", 1)[1]))
    except (OSError, ValueError):
        pass
    return {"python": sys.version, "platform": platform.platform(), "cpu": cpu,
            "logical_cpus": os.cpu_count(), "observed_mhz": [min(mhz), max(mhz)] if mhz else None,
            "batch": 1, "provider_hardware": "unobserved"}

def export(source, destination, authorization, runner_outcome):
    auth = load(authorization)
    expected = identity(auth["run_id"], auth["phase"], auth["commit"])
    require(all(auth[k] == v for k, v in expected.items()), "authorization mismatch")
    m = frozen()
    names = allowed_names(auth["phase"])
    destination.mkdir(parents=True, exist_ok=False)
    if source.exists():
        raw_names = names - {"authorization.json", "ci-audit.json", "ci-host.json"}
        scan(source, raw_names)
        for p in source.iterdir():
            (destination / p.name).write_bytes(p.read_bytes())
        try:
            audit = live.audit_run(destination, m, auth["phase"])
            if (destination / "summary.json").exists():
                require(audit == load(destination / "summary.json"), "summary mismatch")
        except Exception as exc:
            # Preserve incomplete/invalid traces, never create completed trials.
            audit = {"audit": "INCOMPLETE_OR_INVALID", "complete": False,
                     "efficacy": "UNCERTAIN", "diagnostic_type": type(exc).__name__,
                     "assigned": len(m["slots"][auth["phase"]]), "calls_started": None,
                     "known_tokens": None, "complete_usage": False}
    else:
        # The runner creates its exclusive directory before the first request.
        audit = {"audit": "NOT_STARTED", "complete": False, "efficacy": "UNCERTAIN",
                 "assigned": len(m["slots"][auth["phase"]]), "calls_started": 0,
                 "known_tokens": 0, "rows": [{"slot": s["slot"], "status": "NOT_RUN"}
                                           for s in m["slots"][auth["phase"]]]}
    save(destination / "ci-audit.json", audit)
    save(destination / "ci-host.json", host())
    save(destination / "authorization.json", auth)
    files = scan(destination, names)
    receipt = {"identity": expected, "screen_run_id": auth["screen_run_id"],
               "runner_outcome": runner_outcome, "files": files}
    save(destination / "receipt.json", receipt)
    verify_public(destination, expected)
    # Incomplete but valid transport-stop traces are archived; a successful
    # runner with an incomplete/invalid audit is an apparatus error.
    require(runner_outcome != "success" or
            (audit.get("audit") == "PASS" and audit.get("complete") is True),
            "successful runner without complete audit")

def verify_public(path, expected):
    receipt = load(path / "receipt.json")
    require(receipt["identity"] == expected, "publication identity mismatch")
    files = scan(path, allowed_names(expected["phase"]) | {"receipt.json"})
    files.pop("receipt.json")
    require(files == receipt["files"], "publication checksum mismatch")
    require({"authorization.json", "ci-host.json", "ci-audit.json"} <= files.keys(),
            "missing CI evidence")
    auth = load(path / "authorization.json")
    require(all(auth[k] == v for k, v in expected.items())
            and auth["screen_run_id"] == receipt["screen_run_id"], "authorization identity mismatch")
    return receipt

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("authorize")
    a.add_argument("--output", type=Path, required=True)
    a = sub.add_parser("export")
    a.add_argument("--source", type=Path, required=True)
    a.add_argument("--destination", type=Path, required=True)
    a.add_argument("--authorization", type=Path, required=True)
    a.add_argument("--runner-outcome", choices=("success", "failure", "cancelled", "skipped"), required=True)
    a = sub.add_parser("verify")
    a.add_argument("--path", type=Path, required=True)
    a.add_argument("--phase", choices=("screen", "evaluation"), required=True)
    a.add_argument("--run-id", required=True)
    a.add_argument("--commit", required=True)
    args = p.parse_args(argv)
    if args.command == "authorize":
        authorize(args.output)
    elif args.command == "export":
        export(args.source, args.destination, args.authorization, args.runner_outcome)
    else:
        verify_public(args.path, identity(args.run_id, args.phase, args.commit))
    print("Trajectory CI " + args.command + " verified")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        # No traceback/response body or credential in logs.
        print("Trajectory CI stopped: " + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)

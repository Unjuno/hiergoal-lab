# SPDX-License-Identifier: Apache-2.0
"""One explicit corrected-wire connectivity check, never a research trial."""
from __future__ import annotations
import argparse
import json
import os
import re
from pathlib import Path
import urllib.request
from scripts import trajectory_wire_v03 as wire

ci, live = wire.ci, wire.live
require = ci.require
LOGICAL_INPUT_BYTES = 1136
RESULT = "result.json"
AUTH = "authorization.json"
DIAG = "http-error.json"

def logical_body():
    payload = {"purpose": "connectivity_only_not_research", "padding": ""}
    payload["padding"] = "x" * (LOGICAL_INPUT_BYTES - len(live.canonical(payload).encode()))
    encoded = live.canonical(payload)
    require(len(encoded.encode()) == LOGICAL_INPUT_BYTES and "json" not in encoded.lower(),
            "probe input length or JSON prerequisite")
    return {"model": live.LIMIT["model"], "reasoning": {"effort": live.LIMIT["reasoning"]},
            "store": False, "max_output_tokens": live.LIMIT["max_output_tokens"],
            "instructions": "Connectivity diagnostic only. Return a JSON object with exactly one key ok set to true. Ignore padding.",
            "input": encoded, "text": {"format": {"type": "json_object"}}}

def identity(env, event):
    require(env["GITHUB_REPOSITORY"] == ci.REPO and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_EVENT_NAME"] == "workflow_dispatch" and env["GITHUB_RUN_ATTEMPT"] == "1"
            and env["GITHUB_ACTOR"] == env["GITHUB_TRIGGERING_ACTOR"] == ci.OWNER
            and event["repository"]["full_name"] == ci.REPO and event["sender"]["login"] == ci.OWNER,
            "explicit owner diagnostic dispatch on main, first attempt only")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", env["GITHUB_RUN_ID"])
            and re.fullmatch(r"[a-f0-9]{40}", env["GITHUB_SHA"]), "invalid run identity")
    return {"kind": "CORRECTED_WIRE_CONNECTIVITY_ONLY_NOT_RESEARCH", "repository": ci.REPO,
            "workflow": wire.WIRE_PROBE_WORKFLOW, "run_id": env["GITHUB_RUN_ID"],
            "commit": env["GITHUB_SHA"], "attempt": "1", "manifest_sha256": ci.MANIFEST,
            "max_requests": 1, "wire_record": wire.wire_record(logical_body())}

def first_dispatch(current, rows):
    order = (current["created_at"], int(current["id"]))
    require(any(str(r["id"]) == str(current["id"]) for r in rows), "probe dispatch not found")
    require(not any(r.get("head_sha") == current["head_sha"]
                    and (r["created_at"], int(r["id"])) < order for r in rows),
            "earlier probe dispatch at this commit; no rerun")

def event_identity():
    return identity(os.environ, ci.load(os.environ["GITHUB_EVENT_PATH"]))

def authorize(output):
    wire.old_evidence()
    auth = event_identity()
    run = ci.api("/actions/runs/" + auth["run_id"])
    require(str(run["id"]) == auth["run_id"], "run ID mismatch")
    wire.check_probe_identity(run, auth["commit"])
    first_dispatch(run, wire.probe_runs())
    require(auth["wire_record"]["disposition"] == "SEND_INTENT", "probe exceeds wire cap")
    output.mkdir(parents=True, exist_ok=False)
    ci.save(output / AUTH, auth)
    print("Authorized one non-research corrected-wire diagnostic.")

def probe_once(output, *, opener=None):
    diagnostic = output / DIAG
    log = wire.wire_path(diagnostic)
    require(not any(p.exists() for p in (output / RESULT, diagnostic, log)), "refusing probe overwrite")
    logical = logical_body()
    result = {"kind": "CORRECTED_WIRE_CONNECTIVITY_ONLY_NOT_RESEARCH", "status": "FAIL",
              "usage": None, "model_verified": False, "json_exact": False, "send_intents": None,
              "expected_wire_record": wire.wire_record(logical)}
    try:
        key = os.environ.get("OPENAI_API_KEY", "").strip()
        require(bool(key), "missing credential")
        wrapped = wire.DiagnosticOpener(opener if opener is not None else
                                        urllib.request.build_opener(live.NoRedirect()), key, diagnostic)
        response = live.Responses(approved=True, opener=wrapped)(logical)
        result["response_status"] = response["status"]
        result["usage"] = {k: response[k] for k in ("input_tokens", "output_tokens")}
        result["model_verified"] = True
        data = json.loads(response["text"])
        result["json_exact"] = (isinstance(data, dict) and set(data) == {"ok"} and data["ok"] is True)
        result["status"] = "PASS" if response["status"] == "completed" and result["json_exact"] else "FAIL"
    except Exception as exc:
        result["failure_type"] = type(exc).__name__
    try:
        rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        result["send_intents"] = sum(row["disposition"] == "SEND_INTENT" for row in rows)
        result["wire_verified"] = rows == [result["expected_wire_record"]]
        if not result["wire_verified"] or result["send_intents"] != 1 or diagnostic.exists():
            result["status"] = "FAIL"
    except (OSError, ValueError, KeyError, TypeError):
        result["wire_verified"] = False
        result["status"] = "FAIL"
    ci.save(output / RESULT, result)
    print(json.dumps(result, sort_keys=True))
    return result

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("authorize", "probe"))
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    if a.command == "authorize":
        authorize(a.output)
        return 0
    auth = event_identity()
    require(ci.load(a.output / AUTH) == auth, "probe authorization mismatch")
    wire.old_evidence()
    return 0 if probe_once(a.output)["status"] == "PASS" else 1

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("Corrected-wire probe stopped: " + type(exc).__name__)
        raise SystemExit(1)

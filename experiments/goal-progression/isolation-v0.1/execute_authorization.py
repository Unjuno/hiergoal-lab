"""Validate a single explicit CI execution authorization without using the API.

A normal source push only prepares the apparatus. The paid push route requires
a separate commit that adds exactly one fixed authorization file on top of the
reviewed source commit, with the matching frozen manifest and request bound.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess

AUTH_PATH = "experiments/goal-progression/authorizations/isolation-v0.1-20261205.json"
AUTH_KEYS = {"source_commit", "expected_manifest", "model", "reasoning",
             "max_requests", "user_authorized", "authorization_context", "date_jst"}


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def evaluate(repo, *, event_name, ref, run_attempt, workflow_mode,
             expected_manifest, actual_manifest, github_sha=None):
    if re.fullmatch(r"[0-9a-f]{64}", actual_manifest) is None:
        raise ValueError("Invalid locally prepared manifest")
    denied = {"authorized": "false", "expected_manifest": ""}
    if ref != "refs/heads/main" or str(run_attempt) != "1":
        return denied
    if event_name == "workflow_dispatch":
        if workflow_mode != "live":
            return denied
        if expected_manifest != actual_manifest:
            raise ValueError("Dispatch manifest does not match the prepared apparatus")
        return {"authorized": "true", "expected_manifest": actual_manifest}
    if event_name != "push":
        return denied
    head = _git(repo, "rev-parse", "HEAD")
    if github_sha is not None and github_sha != head:
        raise ValueError("Checkout does not match the triggering commit")
    commits = _git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    if len(commits) != 2:
        return denied
    parent = commits[1]
    changed = _git(repo, "diff", "--name-only", "--no-renames", parent, head, "--").splitlines()
    if AUTH_PATH not in changed:
        return denied
    if changed != [AUTH_PATH]:
        raise ValueError("Execution authorization must be the only changed file")
    status = _git(repo, "diff", "--name-status", "--no-renames", parent, head, "--")
    if status != "A\t" + AUTH_PATH:
        raise ValueError("Execution authorization must be newly added, not reused")

    def unique_keys(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate authorization key")
            result[key] = value
        return result

    value = json.loads(_git(repo, "show", f"{head}:{AUTH_PATH}"), object_pairs_hook=unique_keys)
    if not isinstance(value, dict) or set(value) != AUTH_KEYS:
        raise ValueError("Unexpected authorization schema")
    if value["source_commit"] != parent:
        raise ValueError("Authorization source commit is not the immediate parent")
    if value["expected_manifest"] != actual_manifest:
        raise ValueError("Authorization manifest does not match the prepared apparatus")
    if (value["model"] != "gpt-6-luna" or value["reasoning"] != "low"
            or type(value["max_requests"]) is not int or value["max_requests"] != 28
            or value["user_authorized"] is not True or value["date_jst"] != "2026-12-05"
            or not isinstance(value["authorization_context"], str)
            or not 1 <= len(value["authorization_context"].strip()) <= 4000):
        raise ValueError("Authorization does not match the approved experiment")
    return {"authorized": "true", "expected_manifest": actual_manifest}


def main():
    # This import performs no network activity or credential lookup.
    import runner
    from compat import base, ROOT
    result = evaluate(ROOT, event_name=os.environ.get("GITHUB_EVENT_NAME", ""),
                      ref=os.environ.get("GITHUB_REF", ""),
                      run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT", ""),
                      workflow_mode=os.environ.get("WORKFLOW_MODE", ""),
                      expected_manifest=os.environ.get("EXPECTED_MANIFEST", ""),
                      actual_manifest=base.digest(runner.manifest()),
                      github_sha=os.environ.get("GITHUB_SHA"))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as stream:
            for key, value in result.items():
                stream.write(f"{key}={value}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

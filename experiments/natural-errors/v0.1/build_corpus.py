# SPDX-License-Identifier: Apache-2.0
"""Project all normal-condition actions into a portable, offline replay corpus.

This is a lossy public-artifact projection, not a replacement for the original
request/response journals. Original journals must first pass mine.py's audit.
No raw prompt, explanation, response text or private probe is published here.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from mine import RUNS, classify_patch, digest, file_hash, read


def build(artifact_root, inventory):
    if (inventory["schema"] != "hiergoal.natural-error-inventory.v0.1"
            or inventory["new_model_requests"] != 0
            or {r["run_id"] for r in inventory["runs"]} != set(RUNS)):
        raise ValueError("Unexpected audited inventory")
    specs, trials, sources = {}, [], []
    for run in inventory["runs"]:
        run_id = run["run_id"]
        if (run["original_replay_audit"] != "PASS" or not run["source_hashes_match"]
                or not run["zip_hash_match"]):
            raise ValueError("An original audit has not passed")
        directory = artifact_root / run_id / "method-study"
        if file_hash(artifact_root / f"{run_id}.zip") != RUNS[run_id]["zip_sha256"]:
            raise ValueError("Original artifact changed")
        manifest = read(directory / "manifest.json")
        if manifest["protocol_id"] != run["protocol_id"]:
            raise ValueError("Original protocol changed")
        definitions = {t["trial_id"]: t for t in manifest["trials"]}
        sources.append({key: run[key] for key in (
            "run_id", "profile", "artifact_id", "zip_sha256", "source_commit",
            "protocol_id", "model", "reasoning_effort", "limits", "host",
            "original_replay_audit", "trial_count")})
        for row in run["trials"]:
            if row["condition"] != "normal":
                continue
            trial_id = row["trial_id"]
            trace = directory / "trials" / trial_id / "trace.jsonl"
            if file_hash(trace) != row["trace_sha256"]:
                raise ValueError("Audited trace changed")
            events = [json.loads(line) for line in trace.read_text().splitlines()]
            first = events[0]
            spec = first["public_spec"]
            spec_id = digest(spec)
            if spec_id in specs and specs[spec_id] != spec:
                raise ValueError("Public specification hash collision")
            specs[spec_id] = spec
            trial = {**row, "task_id": definitions[trial_id]["task_id"],
                     "spec_sha256": spec_id, "initial_solution": first["solution"],
                     "initial_public_grades": first["public_grades"],
                     "trace_final_sha256": events[-1]["event_sha256"], "proposals": []}
            response, used_tokens = None, 0
            grades = first["public_grades"]
            for index, event in enumerate(events):
                kind = event["type"]
                if kind == "fault":
                    raise ValueError("An injected fault entered the primary corpus")
                if kind == "response":
                    response = event
                    used_tokens += event["record"]["input_tokens"] + event["record"]["output_tokens"]
                elif kind == "checkpoint":
                    grades = event["public_grades"]
                elif kind == "patch":
                    if response is None or response["role"] != "execute" or response["reused_shared_plan"]:
                        raise ValueError("Missing actual execution response")
                    after = events[index + 1]
                    if after["type"] != "checkpoint":
                        raise ValueError("Missing public result")
                    if {**event["before_solution"], **event["action"]["patch"]} != event["after_solution"]:
                        raise ValueError("Patch is not the recorded top-level replacement")
                    trial["proposals"].append({
                        "sequence": event["sequence"], "event_sha256": event["event_sha256"],
                        "patch": event["action"]["patch"],
                        "before_solution_sha256": digest(event["before_solution"]),
                        "after_solution_sha256": digest(event["after_solution"]),
                        "before_public_grades": grades, "after_public_grades": after["public_grades"],
                        "request_sha256": digest(response["request"]),
                        "response_id_sha256": digest(response["record"]["response_id"]),
                        "logical_call": response["logical_call"], "logical_tokens_used": used_tokens,
                        "classification": classify_patch(spec, event, grades, after["public_grades"]),
                    })
            if len(trial["proposals"]) != row["patches"]:
                raise ValueError("Missing proposal")
            trials.append(trial)
    return {
        "schema": "hiergoal.natural-proposal-corpus.v0.1",
        "analysis_type": "retrospective_public_projection",
        "new_model_requests": 0,
        "selection": "Every normal-condition trial and accepted execution patch in the three audited v2.5 runs, including zero-patch failures and no-trigger trials.",
        "projection_limit": "Raw response text and explanations are omitted. Event/request hashes are provenance pointers, not standalone proof of the omitted original journal. The original full audits are recorded separately.",
        "sources": sources, "public_specs": specs, "trials": trials,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-root", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    corpus = build(args.artifacts_root, read(args.inventory))
    raw = (json.dumps(corpus, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))
    print(json.dumps({"output": str(args.output), "sha256": file_hash(args.output),
                      "trials": len(corpus["trials"]),
                      "proposals": sum(len(t["proposals"]) for t in corpus["trials"]),
                      "bytes": args.output.stat().st_size, "new_model_requests": 0}))


if __name__ == "__main__":
    main()

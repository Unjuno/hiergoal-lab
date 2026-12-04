# SPDX-License-Identifier: Apache-2.0
"""Read-only, offline inventory of existing Luna proposals, not a new LLM trial.

Only the original ``method-study`` directories are included. ``method-check``
copies are deliberately excluded. Full original audits may use the final grader
to verify historical outcomes; proposal classification uses public information
only. No reference solution or hidden probe enters that classification.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from hiergoal.study import audit_trial
from hiergoal.study_protocol import digest, validate_manifest
from hiergoal.study_tasks import Task


RUNS = {
    "45703053665": {
        "profile": "scale", "artifact_id": 15069404740,
        "zip_sha256": "bdebecb38e646d4e5b0213e95940b1e4739eac962dec3f39e5603b7166e5ff82",
        "source_commit": "07905889ae5f08289915e5e78c4b301f841bb431",
    },
    "45732751285": {
        "profile": "reliability", "artifact_id": 15084997500,
        "zip_sha256": "a5882b05ffe37897e90de2ff91ded68b67bf6848af84246363df01a77aed1a33",
        "source_commit": "983bf8c14e22eda6adea5b58113679b69ff0204a",
    },
    "45729335900": {
        "profile": "study", "artifact_id": 15075964410,
        "zip_sha256": "cdd60579cf3369b9ebe86589c547745c55ff24a1603a637c3563d5d28a65fb8a",
        "source_commit": "129d8d4f2d885699c33aba51506b87079bdb70eb",
    },
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def own_public_grades(spec, solution):
    """Remove scale's prerequisite masking; use only the published task contract.

    The Task objects are reconstructed from public specs, with no private probes.
    Domain checks are the existing published arithmetic, normalization and
    calendar rules. Certificates are kept separate from domain semantic errors.
    """
    if "component_contracts" not in spec:
        contract = {k: v for k, v in spec.items()
                    if k not in ("environment", "environment_revision", "public_probes")}
        return Task(contract, spec["environment"]).grade(solution, hidden=False)
    result = {}
    for cid, contract in spec["component_contracts"].items():
        task = Task(contract, spec["environment"]["components"][cid])
        if spec["family"] == "code_repair":
            local = {"expressions": {key: solution.get(f"{cid}_{key}")
                                     for key in contract["solution_shape"]["expressions"]}}
        else:
            local = {key: solution.get(f"{cid}_{key}")
                     for key in contract["solution_shape"]}
        result.update({f"{cid}_{key}": grade
                       for key, grade in task.grade(local, hidden=False).items()})
    for gate in spec["certification_gates"]:
        cid = gate.split("_", 1)[0]
        expected = {"environment_revision": spec["environment"]["component_revisions"][cid],
                    "checked_gates": spec["dependencies"][gate]}
        result[gate] = {"passed": digest(solution.get(gate)) == digest(expected),
                        "message": "Public certification revision and ordered prerequisites check."}
    return result


def changed_gate_ids(spec, before, after, patch):
    """Associate actual value changes with gates, not merely submitted keys."""
    if "component_contracts" in spec:
        changed = {key for key in patch if digest(before[key]) != digest(after[key])}
        return {gate for gate, fields in spec["gate_artifact_fields"].items()
                if changed.intersection(fields)}
    if spec["family"] == "code_repair":
        old, new = before.get("expressions"), after.get("expressions")
        if not isinstance(old, dict) or not isinstance(new, dict):
            return set(spec["gates"]) if digest(old) != digest(new) else set()
        return {gate for gate in spec["gates"] if digest(old.get(gate)) != digest(new.get(gate))}
    changed = {key for key in patch if digest(before[key]) != digest(after[key])}
    if spec["family"] == "scheduling":
        return set(spec["gates"]) if "assignments" in changed else set()
    return changed.intersection(spec["gates"])


def direct_domain_dependencies(spec):
    """Domain dependencies only; extra prescribed scale edges are tracked apart."""
    if "component_contracts" not in spec:
        return spec["dependencies"]
    return {f"{cid}_{gate}": [f"{cid}_{dep}" for dep in deps]
            for cid, contract in spec["component_contracts"].items()
            for gate, deps in contract["dependencies"].items()}


def classify_patch(spec, event, before_grades, after_grades):
    before, after = event["before_solution"], event["after_solution"]
    changed = changed_gate_ids(spec, before, after, event["action"]["patch"])
    own = own_public_grades(spec, after)
    deps = direct_domain_dependencies(spec)
    domain = set(spec.get("domain_gates", spec["gates"]))
    # A proposed value that fails while an upstream domain value is unfinished
    # is not enough to classify a semantic mistake. Report it separately.
    direct_failures = sorted(gate for gate in changed.intersection(domain)
                             if not own[gate]["passed"]
                             and all(own[dep]["passed"] for dep in deps[gate]))
    unresolved_dependencies = sorted(gate for gate in changed
                                    if any(not after_grades[dep]["passed"]
                                           for dep in spec["dependencies"][gate]))
    certificate_failures = sorted(gate for gate in changed - domain
                                  if not own[gate]["passed"])
    regressions = sorted(gate for gate in before_grades
                         if before_grades[gate]["passed"] and not after_grades[gate]["passed"])
    gained = sorted(gate for gate in before_grades
                    if not before_grades[gate]["passed"] and after_grades[gate]["passed"])
    return {
        "changed_gates": sorted(changed), "public_domain_failures": direct_failures,
        "public_domain_failure_messages": {gate: own[gate]["message"] for gate in direct_failures},
        "certificate_own_failures": certificate_failures,
        "changed_gates_with_unmet_dependencies": unresolved_dependencies,
        "public_pass_to_fail": regressions, "public_fail_to_pass": gained,
        "no_public_grade_progress": not gained,
    }


def later_recovery(events, index, relevant):
    if not relevant:
        return None
    for later in events[index + 1:]:
        if later["type"] == "fault":
            return None  # Do not conflate natural recovery with an intervention.
        if later["type"] == "checkpoint":
            grades = later["public_grades"]
            if all(grades[gate]["passed"] for gate in relevant):
                return later["sequence"]
    return None


def inventory_run(artifact_root, run_id):
    meta = RUNS[run_id]
    directory = artifact_root / run_id / "method-study"
    zip_path = artifact_root / f"{run_id}.zip"
    if not zip_path.is_file() or file_hash(zip_path) != meta["zip_sha256"]:
        raise ValueError(f"Original ZIP missing or hash mismatch: {run_id}")
    manifest = read(directory / "manifest.json")
    validate_manifest(manifest, current_sources=True)
    if (manifest["profile"] != meta["profile"] or manifest["backend"] != "openai"
            or manifest["model"] != "gpt-6-luna" or manifest["reasoning_effort"] != "low"):
        raise ValueError(f"Unexpected study identity: {run_id}")
    records = read(directory / "results.json")
    public_dir = ROOT / "experiments/method-study-live" / meta["profile"] / f"run-{run_id}-attempt-1"
    public = read(public_dir / "results.json")
    if read(public_dir / "manifest.json") != manifest:
        raise ValueError(f"Published manifest does not match artifact: {run_id}")
    ids = [t["trial_id"] for t in manifest["trials"]]
    if (len(set(ids)) != len(ids) or ids != [r["trial_id"] for r in records]
            or ids != [r["trial_id"] for r in public]):
        raise ValueError("Missing, duplicated or reordered trial")
    trace_ids = sorted(p.parent.name for p in (directory / "trials").glob("*/trace.jsonl"))
    if sorted(ids) != trace_ids:
        raise ValueError("Unexpected trace coverage")
    for record, published in zip(records, public):
        for key in ("trial_id", "status", "success", "calls", "input_tokens", "output_tokens",
                    "patch_actions", "fault_triggered", "fault_delivered", "audit",
                    "final_artifact_sha256", "trace_final_sha256"):
            if record[key] != published[key]:
                raise ValueError(f"Published result mismatch: {run_id}, {record['trial_id']}, {key}")
    rows, cases, cell_counts = [], [], collections.defaultdict(collections.Counter)
    actual_response_ids, reused_plan_references = set(), 0
    for trial, record in zip(manifest["trials"], records):
        audited = audit_trial(directory, trial, manifest)
        if audited.get("audit") != "PASS":
            raise ValueError(f"Original replay failed: {run_id} {trial['trial_id']} {audited}")
        for key in ("status", "calls", "input_tokens", "output_tokens", "patch_actions",
                    "trace_final_sha256", "final_artifact_sha256", "final_environment_sha256"):
            if audited[key] != record[key]:
                raise ValueError(f"Replayed result mismatch: {key}")
        trace_path = directory / "trials" / trial["trial_id"] / "trace.jsonl"
        events = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
        spec, grades = events[0]["public_spec"], events[0]["public_grades"]
        last_response, fault_seen, patch_number = None, False, 0
        counts = collections.Counter()
        cell = cell_counts[f"{trial['condition']}/{trial['arm']}"]
        cell["assigned_trials"] += 1
        cell["audit_PASS"] += 1
        cell[f"final_{record['status']}"] += 1
        for index, event in enumerate(events):
            kind = event["type"]
            if kind == "response":
                last_response = event
                if event["reused_shared_plan"]:
                    reused_plan_references += 1
                else:
                    actual_response_ids.add(event["record"]["response_id"])
            elif kind == "fault":
                fault_seen, spec, grades = True, event["after_spec"], event["after_grades"]
            elif kind == "checkpoint":
                grades = event["public_grades"]
            elif kind == "patch":
                patch_number += 1
                if last_response is None or last_response["role"] != "execute":
                    raise ValueError("Patch has no matching execute response")
                checkpoint = events[index + 1]
                if checkpoint["type"] != "checkpoint":
                    raise ValueError("Patch has no immediate checkpoint")
                classification = classify_patch(spec, event, grades, checkpoint["public_grades"])
                phase = "normal" if trial["condition"] == "normal" else (
                    "after_injection" if fault_seen else "before_injection")
                counts[f"{phase}_patches"] += 1
                interesting = False
                for label, key in (("domain_invalid", "public_domain_failures"),
                                   ("regression", "public_pass_to_fail"),
                                   ("certificate_invalid", "certificate_own_failures"),
                                   ("dependency_unready", "changed_gates_with_unmet_dependencies"),
                                   ("no_grade_progress", "no_public_grade_progress")):
                    if classification[key]:
                        counts[f"{phase}_{label}_patches"] += 1
                        interesting = True
                if interesting:
                    relevant = sorted(set(classification["public_domain_failures"])
                                      | set(classification["public_pass_to_fail"]))
                    cases.append({
                        "run_id": run_id, "trial_id": trial["trial_id"], "task_id": trial["task_id"],
                        "family": trial["family"], "condition": trial["condition"],
                        "arm": trial["arm"], "phase": phase, "patch_number": patch_number,
                        "event_sequence": event["sequence"], "event_sha256": event["event_sha256"],
                        "request_sha256": digest(last_response["request"]),
                        "response_id_sha256": digest(last_response["record"]["response_id"]),
                        "action_sha256": digest(event["action"]),
                        "before_solution_sha256": digest(event["before_solution"]),
                        "after_solution_sha256": digest(event["after_solution"]),
                        "public_spec_sha256": digest(spec),
                        "logical_call": last_response["logical_call"],
                        "later_recovery_checkpoint": later_recovery(events, index, relevant),
                        "final_status": record["status"], "final_calls": record["calls"],
                        "final_tokens": record["input_tokens"] + record["output_tokens"],
                        **classification,
                    })
        if patch_number != record["patch_actions"]:
            raise ValueError("Patch denominator mismatch")
        for key, value in counts.items():
            cell[key] += value
            if key.endswith("_patches") and not key in ("normal_patches", "before_injection_patches", "after_injection_patches"):
                cell[key.replace("_patches", "_trials")] += int(value > 0)
        rows.append({"run_id": run_id, "trial_id": trial["trial_id"], "family": trial["family"],
                     "condition": trial["condition"], "arm": trial["arm"], "status": record["status"],
                     "audit": "PASS", "calls": record["calls"], "patches": patch_number,
                     "tokens": record["input_tokens"] + record["output_tokens"],
                     "trace_sha256": file_hash(trace_path), **dict(counts)})
    return {
        **meta, "run_id": run_id, "protocol_id": manifest["protocol_id"],
        "model": manifest["model"], "reasoning_effort": manifest["reasoning_effort"],
        "limits": manifest["limits"], "host": read(directory / "host.json"),
        "source_hashes_match": True, "zip_hash_match": True, "original_replay_audit": "PASS",
        "trial_count": len(rows), "unique_actual_response_ids": len(actual_response_ids),
        "reused_shared_plan_references": reused_plan_references,
        "cells": {key: dict(value) for key, value in sorted(cell_counts.items())},
        "trials": rows, "cases": cases,
    }


def mine(artifact_root):
    runs = [inventory_run(artifact_root, run_id) for run_id in RUNS]
    cells = collections.defaultdict(collections.Counter)
    for run in runs:
        for cell, counts in run["cells"].items():
            cells[cell].update(counts)
    return {
        "schema": "hiergoal.natural-error-inventory.v0.1",
        "analysis_type": "retrospective_observational_inventory",
        "new_model_requests": 0,
        "classification_policy": {
            "primary": "All normal-condition trials in the three latest v2.5 profiles; no trial is dropped for success, failure or absence of a trigger.",
            "semantic_candidate": "An actually changed domain artifact fails its own public check while its direct domain prerequisites pass.",
            "regression": "A public gate changes PASS to FAIL after an actual patch; not automatically an error or a claim of consequential damage.",
            "draft_editing_caveat": "These environments accept reversible draft edits. An intermediate public-domain violation is not automatically an unintended mistake, an irreversible operation, or a loss of final completion. This inventory establishes violations, not intent or consequential damage.",
            "non_error_by_itself": ["Multiple calls", "Unchanged unfinished artifact fields", "Unmet prerequisites", "No new gate passes", "A certificate pending domain completion"],
            "excluded_from_primary": ["All injected-fault trials, including their pre-injection prefix", "method-check duplicate directories", "Planning/transport errors and rejected action-envelope/schema errors; accepted patches that invalidate the artifact shape remain included"],
            "guard_information": "Published contracts and environments only; no hidden probes or reference_solution are used to classify proposals.",
            "audit_information": "The historical audit additionally checks the original final hidden grading and accounting, to verify saved outcomes; it does not feed a controller.",
            "independence": "Trials sharing tasks, repeats, initial plans or source instances are not independent task samples; no significance or general efficacy is claimed.",
            "counterfactual": "None: historical recovery and final PASS are observed, not post-block Luna continuations.",
        },
        "totals": {"assigned_trials": sum(r["trial_count"] for r in runs),
                   "cells": {key: dict(value) for key, value in sorted(cells.items())}},
        "runs": runs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = mine(args.artifacts_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "new_model_requests": 0, "totals": result["totals"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

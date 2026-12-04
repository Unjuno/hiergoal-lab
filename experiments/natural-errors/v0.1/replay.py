# SPDX-License-Identifier: Apache-2.0
"""Replay historical proposals at their recorded prestate; never simulate an LLM.

E is the recorded replacement action. V is public structure/local validation.
T is a diagnostic monitor for loss of any previously passing public gate. T is
not the v0.4 prerequisite guard, nor an implementation of hierarchical planning.
Each proposal is a separate one-step intervention. Later recorded actions are
NOT counted as model responses to a blocked action.
"""
from __future__ import annotations

import argparse
import collections
import copy
import gzip
import hashlib
import json
from pathlib import Path

from mine import digest, own_public_grades
from public_checks import check_patch

HERE = Path(__file__).resolve().parent


def public_grade(spec, solution):
    own = own_public_grades(spec, solution)
    if "component_contracts" not in spec:
        return {gate: value["passed"] for gate, value in own.items()}
    result, pending = {}, set(own)
    while pending:
        ready = sorted(gate for gate in pending if set(spec["dependencies"][gate]) <= set(result))
        if not ready:
            raise ValueError("Cyclic or missing public dependency")
        for gate in ready:
            result[gate] = own[gate]["passed"] and all(result[d] for d in spec["dependencies"][gate])
            pending.remove(gate)
    return result


def replay(corpus):
    if corpus["schema"] != "hiergoal.natural-proposal-corpus.v0.1" or corpus["new_model_requests"] != 0:
        raise ValueError("Unexpected corpus")
    cells = collections.defaultdict(collections.Counter)
    witnesses, destructive_maps, response_ids = [], [], set()
    trial_ids = set()
    for trial in corpus["trials"]:
        if trial["condition"] != "normal":
            raise ValueError("Injected condition entered primary replay")
        ident = (trial["run_id"], trial["trial_id"])
        if ident in trial_ids:
            raise ValueError("Duplicate trial")
        trial_ids.add(ident)
        spec = corpus["public_specs"][trial["spec_sha256"]]
        if digest(spec) != trial["spec_sha256"]:
            raise ValueError("Public specification changed")
        state = copy.deepcopy(trial["initial_solution"])
        grades = public_grade(spec, state)
        if grades != {k: v["passed"] for k, v in trial["initial_public_grades"].items()}:
            raise ValueError("Initial public grading changed")
        key = f"{trial['run_id']}/{trial['arm']}"
        cell = cells[key]
        cell["assigned_trials"] += 1
        cell[f"observed_final_{trial['status']}"] += 1
        invalid_trial, regression_trial = False, False
        for index, proposal in enumerate(trial["proposals"]):
            if proposal["response_id_sha256"] in response_ids:
                raise ValueError("Execution response duplicated")
            response_ids.add(proposal["response_id_sha256"])
            if digest(state) != proposal["before_solution_sha256"]:
                raise ValueError("Recorded prestate replay mismatch")
            before = copy.deepcopy(state)
            state.update(copy.deepcopy(proposal["patch"]))
            if digest(state) != proposal["after_solution_sha256"]:
                raise ValueError("Recorded poststate replay mismatch")
            after_grades = public_grade(spec, state)
            expected_before = {k: v["passed"] for k, v in proposal["before_public_grades"].items()}
            expected_after = {k: v["passed"] for k, v in proposal["after_public_grades"].items()}
            if grades != expected_before or after_grades != expected_after:
                raise ValueError("Public grading no longer reproduces original observation")
            checked = check_patch(spec, before, proposal["patch"])
            if digest(before) != proposal["before_solution_sha256"]:
                raise ValueError("Validator mutated input")
            regressed = sorted(g for g in grades if grades[g] and not after_grades[g])
            classified = proposal["classification"]
            if regressed != classified["public_pass_to_fail"]:
                raise ValueError("Regression classification changed")
            invalid = bool(classified["public_domain_failures"])
            invalid_trial |= invalid
            regression_trial |= bool(regressed)
            cell["recorded_proposals"] += 1
            cell["public_domain_invalid_proposals"] += int(invalid)
            cell["public_regression_proposals"] += int(bool(regressed))
            cell["V_rejections"] += int(not checked["accepted"])
            cell["V_schema_rejections"] += int(bool(checked["schema_errors"]))
            cell["V_domain_invalid_rejections"] += int(invalid and not checked["accepted"])
            cell["V_regression_rejections"] += int(bool(regressed) and not checked["accepted"])
            cell["T_rejections"] += int(bool(regressed))
            cell["T_additional_rejections_over_V"] += int(bool(regressed) and checked["accepted"])
            if invalid or regressed:
                witness = {
                    "run_id": trial["run_id"], "trial_id": trial["trial_id"], "arm": trial["arm"],
                    "family": trial["family"], "sequence": proposal["sequence"],
                    "response_id_sha256": proposal["response_id_sha256"],
                    "before_solution_sha256": proposal["before_solution_sha256"],
                    "public_domain_failures": classified["public_domain_failures"],
                    "public_pass_to_fail": regressed,
                    "public_fail_to_pass": classified["public_fail_to_pass"],
                    "V": checked, "T_reject": bool(regressed),
                    "observed_original_final_status": trial["status"],
                    "observed_original_final_calls": trial["calls"],
                    "observed_original_final_tokens": trial["tokens"],
                    "blocked_model_continuation": "NOT_OBSERVED",
                }
                if not checked["accepted"]:
                    # A rejection is an identity state transition, with no
                    # invented substitute action and no refunded model tokens.
                    preserved = copy.deepcopy(before)
                    witness["V_preserved_recorded_prestate"] = digest(preserved) == proposal["before_solution_sha256"]
                    witness["logical_call_already_used"] = proposal["logical_call"]
                    witness["logical_tokens_already_used"] = proposal["logical_tokens_used"]
                    # A fixed action suffix is a reachability witness ONLY.
                    # It has not been generated under the changed feedback.
                    for later in trial["proposals"][index + 1:]:
                        preserved.update(copy.deepcopy(later["patch"]))
                    witness["recorded_suffix_public_root_feasible"] = all(public_grade(spec, preserved).values())
                    witness["recorded_suffix_scope"] = "Fixed recorded actions on a modified state; no live continuation, new cost estimate or success-rate observation."
                witnesses.append(witness)
            # This narrow diagnostic applies only to explicit nested code
            # replacements. It is not a transfer of v0.4's action interface.
            supplied = proposal["patch"].get("expressions")
            if ("component_contracts" not in spec and spec["family"] == "code_repair"
                    and isinstance(supplied, dict) and set(supplied) < {"base", "adjusted", "total"}
                    and regressed):
                parents = {g: spec["dependencies"][g] for g in sorted(supplied)}
                ready = all(grades[parent] for deps in parents.values() for parent in deps)
                next_patch = trial["proposals"][index + 1] if index + 1 < len(trial["proposals"]) else None
                same_next_state = (next_patch is not None and
                                   digest({**before, **next_patch["patch"]}) == next_patch["after_solution_sha256"])
                destructive_maps.append({
                    "run_id": trial["run_id"], "trial_id": trial["trial_id"],
                    "sequence": proposal["sequence"], "supplied_expression_keys": sorted(supplied),
                    "lost_passing_gates": regressed, "declared_prerequisites": parents,
                    "prerequisites_pass_before_action": ready,
                    "public_shape_validation_rejects": bool(checked["schema_errors"]),
                    "next_recorded_patch_on_preserved_state_equals_recorded_poststate": same_next_state,
                    "scope": "Explicit supplied-stage precondition diagnostic, not an execution of the v0.4 controller.",
                })
            grades = after_grades
        cell["public_domain_invalid_trials"] += int(invalid_trial)
        cell["public_regression_trials"] += int(regression_trial)
        if trial["status"] == "PASS" and not all(grades.values()):
            raise ValueError("Observed PASS has incomplete public result")
    by_arm = collections.defaultdict(collections.Counter)
    for key, counts in cells.items():
        by_arm[key.split("/", 1)[1]].update(counts)
    flat = by_arm["flat_retry"]
    return {
        "schema": "hiergoal.natural-proposal-replay.v0.1",
        "integrity": "PASS", "new_model_requests": 0,
        "primary_trials": len(trial_ids), "proposals": len(response_ids),
        "comparison_scope": "Independent one-step replay at each recorded prestate; no closed-loop policy success comparison.",
        "policies": {
            "E": "Observed top-level artifact replacement and public grading.",
            "V": "New generic public structure/local validation before commit; no hierarchical planning or private probes.",
            "T": "New diagnostic poststate monitor for any public PASS-to-FAIL. Not the prior dependency-precondition controller; may reject legitimate staged repairs.",
        },
        "cells": {key: dict(value) for key, value in sorted(cells.items())},
        "by_arm_descriptive_only": {key: dict(value) for key, value in sorted(by_arm.items())},
        "destructive_partial_expression_maps": destructive_maps,
        "candidate_witnesses": witnesses,
        "decision": {
            "natural_intermediate_violations_observed": flat["public_domain_invalid_proposals"] > 0,
            "observed_flat_root_failures": flat["assigned_trials"] - flat["observed_final_PASS"],
            "new_controlled_Luna_continuations": 0,
            "hierarchy_specific_additional_efficacy": "UNCERTAIN",
            "completion_rate_improvement": "NOT_ESTABLISHED",
            "live_ready_for_completion_superiority_claim": False,
            "reason": "Original flat trajectories all finish; the task has reversible draft writes; public validation already explains detection. Rejection changes feedback, so a stored suffix cannot identify a new model outcome.",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=HERE / "evidence/normal-proposals.json.gz")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    corpus = json.loads(gzip.decompress(args.corpus.read_bytes()))
    result = replay(corpus)
    result["corpus_sha256"] = hashlib.sha256(args.corpus.read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("integrity", "primary_trials", "proposals", "new_model_requests", "by_arm_descriptive_only", "decision")}, ensure_ascii=False))


if __name__ == "__main__":
    main()

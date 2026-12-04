"""Reproduce bounded descriptive failure review of the actual factorial run.

No API calls, retries, outcome repair, or new model trajectories. Full-information
completion counts and constructive extensions are explicitly offline diagnostics
of saved states; they never change the original finite-budget FAIL outcomes.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_runner(repo):
    folder = repo / "experiments/goal-progression/factorial-v0.1"
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location("_factorial_failure_source", folder / "runner.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def offline_extension(source, case, original, plan, arm, target):
    """One constructive extension preserving all current allocations.

    A full-information completion supplies the target choices only here. This is
    not a model response, shortest path, or proof that an extra call would succeed.
    Existing logical-call exhaustion is intentionally not erased.
    """
    module = source.adapter(case["domain"], arm)
    state = copy.deepcopy(original)
    calls, batches, current = 1, [], []
    snapshot = module.boundary_snapshot(case, state)
    while not module.grade(case, state) and state["tick"] < case["ticks"]:
        permitted = set(module.physics.scope(case, state, plan, "H" if module.gate else "P"))
        options = []
        for job in case["jobs"]:
            if state["assignments"].get(job) == target[job]:
                continue
            if not all(p in state["assignments"] for p in case["deps"][job]):
                continue
            action = f"assign:{job}:{target[job]}" if job in state["known"] else f"survey:{job}"
            if action in permitted:
                options.append(action)
        if not options:
            return {"verified_root": False, "reason": "chosen_witness_blocked", "not_an_unreachability_proof": True}
        action = options[0]
        if module.batch_boundary(case, state, action, snapshot) or len(current) == 12:
            if not current:
                raise AssertionError("Offline witness failed to advance")
            batches.append(current)
            current, calls = [], calls + 1
            snapshot = module.boundary_snapshot(case, state)
        event = module.step(case, state, plan, arm, action)
        if event["status"] != "executed":
            raise AssertionError((case["id"], action, event))
        current.append(action)
        if event.get("notice") and not module.grade(case, state):
            batches.append(current)
            current, calls = [], calls + 1
            snapshot = module.boundary_snapshot(case, state)
    if current:
        batches.append(current)
    units, cost = source.allocation.BASE.sums(case, state, state["assignments"])
    return {"origin": "OFFLINE_FULL_INFORMATION_WITNESS_ONLY", "verified_root": module.grade(case, state),
            "additional_physical_ticks": state["tick"] - original["tick"],
            "additional_action_response_batches": len(batches), "batches": batches,
            "final_ticks": state["tick"], "final_assignments": state["assignments"],
            "final_used_capacity": units, "final_used_cost": cost,
            "within_remaining_physical_ticks": state["tick"] <= case["ticks"],
            "within_original_remaining_logical_calls": False,
            "claim_limit": "A nonminimal constructive extension under the same physical scope; no extra LLM response was observed. Original FAIL is unchanged."}


def analyze(repo, journal_path, summary_path, manifest_path):
    source = load_runner(repo)
    manifest = json.loads(manifest_path.read_text())
    if source.manifest() != manifest:
        raise ValueError("Analysis source differs from the frozen actual manifest")
    events = [json.loads(s) for s in journal_path.read_text().splitlines()]
    summary = json.loads(summary_path.read_text())
    if events[-1].get("result") != summary:
        raise ValueError("Terminal journal and summary differ")
    cases = {c["id"]: c for c in manifest["cases"]}
    requests, responses, transitions, endings, plans = {}, {}, {}, {}, []
    current_number = None
    for line, event in enumerate(events, 1):
        kind = event["kind"]
        if kind == "request":
            current_number = event["number"]
            requests[current_number] = {"line": line, "event": event,
                "public": json.loads(event["body"]["input"].split("Task JSON:\n", 1)[1])}
        elif kind == "response":
            responses[event["number"]] = {"line": line, "event": event}
        elif kind == "transition":
            transitions.setdefault(event["label"], []).append({"line": line, "request_number": current_number, "event": event})
        elif kind == "case_end":
            endings[event["row"]["label"]] = {"line": line, "event": event}
        elif kind == "shared_plan":
            plans.append({"line": line, "label": event["label"], "plan": event["plan"],
                          "status": event["row"]["status"], "reason": event["row"]["reason"]})
    solution_cache = {}
    reviewed = []
    for row in summary["rows"]:
        case, label = cases[row["case"]], row["label"]
        records = [(n, value) for n, value in responses.items() if value["event"]["label"] == label]
        actions = []
        for number, rec in records:
            value, mode = source.base.base.parse_reply(rec["event"]["record"]["text"])
            actions.append({"request_number": number, "response_line": rec["line"],
                "response_id": rec["event"]["record"]["response_id"], "parse_mode": mode,
                "original_text": rec["event"]["record"]["text"], "parsed": value})
        actual_transitions = transitions.get(label, [])
        first = actual_transitions[0]["event"]["public_state"] if actual_transitions else None
        end = endings.get(label)
        state = end["event"]["state"] if end else None
        notices, rejections, redundant, repairs, batches = [], [], [], [], []
        for transition in actual_transitions:
            ev = transition["event"]
            batches.append({"request_number": transition["request_number"], "line": transition["line"],
                            "executed_or_rejected_actions": [a["action"] for a in ev["events"]],
                            "discarded_suffix": ev["discarded_suffix"], "batch_stop": ev["batch_stop"]})
            for action in ev["events"]:
                ref = {"request_number": transition["request_number"], "line": transition["line"], "event": action}
                if action.get("notice"):
                    notices.append(ref)
                if action["status"] != "executed":
                    rejections.append(ref)
                if action.get("redundant"):
                    redundant.append(ref)
                if action.get("invalidated_assignments"):
                    repairs.append(ref)
        entry = {"label": label, "case": row["case"], "domain": row["domain"], "arm": row["arm"],
            "recorded_status": row["status"], "recorded_reason": row["reason"],
            "logical_calls": row["calls"], "logical_tokens": row["tokens"], "physical_ticks": row["ticks"],
            "logical_calls_remaining": max(0, 10 - row["calls"]),
            "observed_tokens_remaining_to_stop": 30_000 - row["tokens"],
            "physical_ticks_remaining": 30 - row["ticks"],
            "format_errors": row["format_errors"], "scope_rejections": row["scope_rejections"],
            "physical_rejections": row["physical_rejections"], "redundant_actions": row["redundant_actions"],
            "stage_transitions": row["stage_transitions"], "stage_reopenings": row["stage_reopenings"],
            "invalidated_assignments": row["invalidated_assignments"],
            "initial_plan": row.get("initial_plan"), "first_response": actions[0] if actions else None,
            "assignments_after_first_action_response": first.get("assignments") if first else None,
            "first_public_input": requests[records[0][0]]["public"] if records else None,
            "all_original_action_responses": actions, "actual_batches": batches,
            "public_notices": notices, "rejection_events": rejections, "redundant_events": redundant,
            "assignment_changing_repairs": repairs, "case_end_line": end["line"] if end else None}
        if row["domain"] == "allocation" and state is not None:
            initial_key = (case["id"], False)
            if initial_key not in solution_cache:
                solution_cache[initial_key] = list(source.allocation.BASE.feasible_assignments(case, False))
            initial_parent_choices = {j: first["assignments"][j] for j in ("J1", "J2")
                                      if first and j in first["assignments"]}
            entry["posthoc_initial_parent_choices"] = {
                "choices_after_first_actual_action_response": initial_parent_choices,
                "before_any_notice_complete_assignments_preserving_only_these_parents": sum(
                    all(a[j] == p for j, p in initial_parent_choices.items())
                    for a in solution_cache[initial_key]) if len(initial_parent_choices) == 2 else None,
                "origin": "OFFLINE_FULL_INFORMATION_ONLY",
                "future_withdrawal_applied": False,
                "claim_limit": "Uses initially hidden conditional offers; not information supplied to the model, a success probability, or a judgment that the initial public-information decision was irrational.",
            }
            key = (case["id"], state["notice_seen"])
            if key not in solution_cache:
                solution_cache[key] = list(source.allocation.BASE.feasible_assignments(case, state["notice_seen"]))
            solutions = solution_cache[key]
            preserving = [a for a in solutions if all(a[j] == p for j, p in state["assignments"].items())]
            units, cost = source.allocation.BASE.sums(case, state, state["assignments"])
            missing = sorted(set(case["jobs"]) - set(state["assignments"]))
            entry["final_root_conditions"] = {
                "assignments": state["assignments"], "missing_jobs": missing, "known_jobs": sorted(state["known"]),
                "used_capacity": units, "capacity": case["capacity"], "used_cost": cost, "price_cap": case["price_cap"],
                "known_offers_for_missing_jobs": {job: state["known"].get(job) for job in missing},
                "active_stage": source.allocation.active_stage(state, row.get("final_plan")),
                "frozen_world_grade": source.allocation.grade(case, state),
            }
            entry["posthoc_full_information_diagnostic"] = {
                "origin": "OFFLINE_ONLY", "all_complete_assignments_after_current_notice": len(solutions),
                "complete_assignments_preserving_all_current_allocations": len(preserving),
                "a_prior_allocation_must_change_if_finishing": not preserving,
                "not_a_success_probability": True,
                "not_global_unreachability_with_repairs": True,
                "not_evidence_about_past_decisions_using_unseen_future_information": True,
            }
            if row["status"] == "FAIL" and preserving:
                entry["posthoc_full_information_diagnostic"]["constructive_extension"] = offline_extension(
                    source, case, state, row.get("final_plan"), row["arm"], preserving[0])
        elif state is not None:
            entry["final_root_conditions"] = {"assignments": state["assignments"],
                "backend_available": state["backend_available"], "test_report": state["test_report"],
                "known_jobs": sorted(state["known"]), "frozen_world_grade": source.artifact.grade(case, state),
                "built_output": state["built_output"]}
        reviewed.append(entry)
    first_prompt_pairs = []
    bylabel = {row["label"]: row for row in reviewed}
    for case in cases.values():
        for display in ("full", "scoped"):
            pairs = [bylabel[f"{case['id']}/{case['condition']}/{display}_{gate}"] for gate in ("off", "on")]
            nums = [p["first_response"]["request_number"] for p in pairs]
            equal = requests[nums[0]]["event"]["body"] == requests[nums[1]]["event"]["body"]
            first_prompt_pairs.append({"case": case["id"], "display": display, "requests_off_on": nums,
                                       "entire_request_body_equal": equal})
    failed = [row for row in reviewed if row["recorded_status"] == "FAIL"]
    return {"analysis_kind": "POSTHOC_DESCRIPTIVE_FAILURE_AND_FIRST_RESPONSE_REVIEW", "api_requests": 0,
        "original_outcomes_modified": False, "source_run_origin": summary["origin"],
        "script_sha256": sha(Path(__file__)), "journal_sha256": sha(journal_path),
        "summary_sha256": sha(summary_path), "manifest_sha256": source.digest(manifest),
        "source_manifest_matches": True,
        "bookkeeping": {"assigned_rows": len(reviewed), "PASS": sum(r["recorded_status"] == "PASS" for r in reviewed),
            "FAIL": len(failed), "api_requests_in_actual_run": summary["api_requests_started"],
            "observed_tokens_in_actual_run": summary["observed_tokens"], "all_initial_plans_valid": all(p["status"] == "PASS" for p in plans),
            "all_failures_at_logical_call_limit": all(r["recorded_reason"] == "logical_call_limit" and r["logical_calls"] == 10 for r in failed),
            "failed_token_range": [min(r["logical_tokens"] for r in failed), max(r["logical_tokens"] for r in failed)],
            "failed_tick_range": [min(r["physical_ticks"] for r in failed), max(r["physical_ticks"] for r in failed)],
            "actual_scope_rejections": sum(r["scope_rejections"] for r in reviewed)},
        "shared_plans": plans, "first_gate_pair_request_equality": first_prompt_pairs,
        "rows": reviewed,
        "interpretation_ja": [
            '8件のFAILは全て10論理要求で停止した。token上限や物理tick上限には到達していない。失敗の直前状態と、そこへ至る選択・調査・手戻り・バッチ構成を分けて示す。',
            '割当安定ケースは全5方式が初回にJ1:A/J2:Cを選んだ。後半の容量不足と修復経路が分岐した。最終的に1仕事だけ未割当でも、現在の割当を保って完成可能とは限らない。',
            '安定ケースの最初の親割当A/Cを固定した完成割当は、全情報の事後列挙では0件だった。完遂には少なくともJ1かJ2の変更が必要だった。ただし後続の条件付き情報は最初の判断時には未観測であり、初期判断の不合理性をこのoracle情報から判定しない。',
            '割当変更ケースでは段階別表示の両方式が8要求で成功し、全操作表示の両方式とFは10要求で失敗した。ただし初期割当も後続の選択・冗長操作・バッチが異なり、表示による一般的改善や単一原因を確定しない。',
            '同一表示内のゲートON/OFFは初回要求が全フィールドで一致する。独立した生成結果は変動しており、単発の費用差をゲートの因果効果と同一視しない。',
            '全3共通計画は今回の明示済み構文条件を通過した。ただし課題も変わったため、旧重複失敗が説明文の修正だけで防止できるという反実仮想は測定していない。',
            'オフライン完成数は現在の割当を固定した条件付きの数であり、成功確率でも、修復を許したときの全体的な到達不能性でもない。追加witnessは実モデル応答ではなく、元FAILを救済しない。'
        ]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--journal", required=True, type=Path)
    parser.add_argument("--summary", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = analyze(args.repo, args.journal, args.summary, args.manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["bookkeeping"], ensure_ascii=False))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""No-network end-to-end apparatus exercise. Every response is explicitly OFFLINE_MOCK."""
import argparse
import importlib.util
import io
import json
import os
from pathlib import Path
import threading
import urllib.error
import zipfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fatal-first", action="store_true")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("selfgoal_test_module", Path(__file__).with_name("runner.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    prep = json.loads((args.prepared / "preparation.json").read_text())
    cases = json.loads((args.prepared / "cases.json").read_text())
    lookup, routes = {}, {}
    for c in cases:
        user = json.loads(m.goal_request(c)["input"][1]["content"])
        lookup[m.canonical([user["possible_profile_costs"], user["capacities"]])] = c
        routes[c["id"]] = m.base.oracle_assignment(c)
    lock, response_counter = threading.Lock(), [0]

    class FakeResponse:
        def __init__(self, body):
            self.body = body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self, *args):
            user = json.loads(self.body["input"][1]["content"])
            c = lookup[m.canonical([user["possible_profile_costs"], user.get("capacities", user.get("public_capacity"))])]
            index = c["index"]
            goal = m.base.names(c["optimal_selected_mask"])
            bad_mask = next((mask for mask in range(1, 32) if mask.bit_count() <= 2 and c["value_counts"][mask] < 32), None)
            bad_goal = m.base.names(bad_mask) if bad_mask is not None else None
            status = "completed"
            if "phase" in user:
                if user["phase"] == "initial":
                    if index % 61 == 0:
                        status, text = "incomplete", ""
                    elif index % 4 == 0:
                        text = json.dumps({"inspect": list(reversed(goal))})
                    elif index % 4 == 1:
                        text = '{"inspect":[]}'
                    elif index % 4 == 2:
                        text = "deliberate OFFLINE_MOCK invalid JSON"
                    else:
                        text = json.dumps({"inspect": bad_goal}) if bad_goal else "OFFLINE_MOCK invalid"
                elif user["review_signal"]["kind"] == "independent_reconsideration":
                    text = json.dumps({"inspect": goal})
                elif index % 8 == 3:
                    text = '{"inspect":[]}'
                elif index % 8 == 7:
                    text = json.dumps({"inspect": bad_goal}) if bad_goal else "OFFLINE_MOCK invalid"
                else:
                    text = json.dumps({"inspect": goal})
            else:
                if index % 47 == 0:
                    action = "inspect:J1"  # Deliberate resource failure exercises FAIL endings.
                else:
                    advice = user.get("suggested_intermediate_goal", {}).get("jobs", [])
                    missing = [j for j in advice if j not in user["observed_profile_indices"]]
                    if missing and index % 11 != 0:
                        action = "inspect:" + missing[0]
                    else:
                        job = next(j for j in m.base.JOBS if j not in user["allocated_jobs"])
                        route = routes[c["id"]][m.base.JOBS.index(job)]
                        action = "allocate:" + job + ":" + m.base.POOLS[route]
                text = json.dumps({"action": action})
            with lock:
                response_counter[0] += 1
                number = response_counter[0]
            result = {"id": "OFFLINE_MOCK_SELFGOAL_" + str(number), "model": m.MODEL,
                      "service_tier": "default", "status": status,
                      "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
                      "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}
            if status != "completed":
                result["incomplete_details"] = {"reason": "max_output_tokens"}
            return json.dumps(result).encode()

    def offline_urlopen(request, timeout):
        if args.fatal_first:
            raise urllib.error.HTTPError("https://api.openai.com/v1/responses", 401, "OFFLINE_MOCK", {},
                                         io.BytesIO(b'{"error":{"code":"OFFLINE_MOCK_NO_NETWORK"}}'))
        return FakeResponse(json.loads(request.data))

    # This replacement is installed before Client construction and cannot transmit a request.
    m.urllib.request.urlopen = offline_urlopen
    os.environ["OPENAI_API_KEY"] = "OFFLINE_MOCK_NEVER_TRANSMITTED"
    try:
        m.live(args.output, prep["manifest_sha256"], prep["cases_sha256"], prep["candidate_ledger_sha256"],
               prep["slots_sha256"], args.prepared)
    except SystemExit as exc:
        if not args.fatal_first or str(exc) != "bounded run stopped; evidence retained":
            raise
    summary = json.loads((args.output / "summary.json").read_text())
    audit = json.loads((args.output / "audit.json").read_text())
    assert audit["replay"] == "PASS"
    if args.fatal_first:
        assert summary["actual_attempts"] == 1 and summary["valid_responses"] == 0
        assert summary["statuses"] == {"NOT_RUN": m.CASE_N * len(m.ARMS)}
        assert summary["planning"]["statuses"] == {"NOT_RUN": m.CASE_N - 1, "UNCERTAIN": 1}
        assert summary["confirmatory"]["decision"] == "UNCERTAIN"
        assert summary["budget"]["unknown_charge_count"] == 1
    else:
        assert summary["actual_attempts"] == summary["valid_responses"]
        assert summary["planning_freeze"]["ready_for_execution"]
        assert summary["statuses"]["PASS"] + summary["statuses"]["FAIL"] == m.CASE_N * len(m.ARMS)
        assert summary["planning"]["by_phase"]["initial"]["responses"] == m.CASE_N
        assert summary["planning"]["control_responses"] > 0
        assert summary["results"]["all"]["B"]["waived_trials"] > 0
        assert audit["identical_initial_A_B_pairs"] == m.CASE_N
        assert summary["results"]["all"]["F"]["standalone_policy_usage"] == summary["results"]["all"]["F"]["executor_usage"]
    archive = args.output.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for path in sorted(args.output.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(args.output))
    print("OFFLINE_MOCK_APPARATUS_PASS " + json.dumps({"archive": str(archive), "requests": summary["actual_attempts"], "fatal_first": args.fatal_first}))


if __name__ == "__main__":
    main()

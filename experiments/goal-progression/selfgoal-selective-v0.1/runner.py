#!/usr/bin/env python3
"""Prospective, bounded, public-only self-generated observation-goal experiment."""
import argparse
import concurrent.futures
import copy
import hashlib
import importlib.util
import itertools
import json
import math
import os
import platform
import random
import statistics
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

LEGACY_BLOB = "a1af2622a582bd5cfb9e8e76e81d8db5b7594d91"
BASE_BLOB = "528ee64525674d8fe802dbdb2e4aa781cb963c92"
LEGACY_PATH = Path(__file__).resolve().parent.parent / "budget-aware-gate-v0.1" / "runner.py"
if not LEGACY_PATH.is_file():
    LEGACY_PATH = Path(__file__).resolve().parent.parent / "budget_runner.py"
_raw = LEGACY_PATH.read_bytes()
assert hashlib.sha1(b"blob " + str(len(_raw)).encode() + b"\0" + _raw).hexdigest() == LEGACY_BLOB, "legacy controller source mismatch"
_spec = importlib.util.spec_from_file_location("selfgoal_legacy", LEGACY_PATH)
legacy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(legacy)
base = legacy.base
assert base is not None and legacy.BASE_BLOB == BASE_BLOB
canonical, digest, dump = base.canonical, base.digest, base.dump

MODEL = "gpt-6-luna"
ARMS = ("F", "A", "B")
CASE_N = 512
PUBLIC_SEED = 202612071951
HIDDEN_SEED = 202612071953
ORDER_SEED = 202612071957
STRATUM_SEED = 202612071959
MAX_OUTPUT = 4096
WORKERS = 8
MAX_DURATION_SECONDS = 7200
MAX_REQUESTS = 14848
BUDGET_NANO_USD = 8_000_000_000
RATES = {MODEL: {"input": 100, "guard_input": 125, "output": 500}}
CI_TAIL = 0.00625
MIN_GAIN = 0.05
ALPHA = 0.025
MAX_BAD_RATE = 0.05
EXCLUSIONS_DIGEST = "9693d1551273600552c1efa392fc2de132758b2281035dfc6456235c29e274ff"
CATEGORIES = ("nonempty-certified", "nonempty-uncertified", "abstain", "invalid", "noncompleted")
MANIFEST = {
    "version": "selfgoal-selective-v0.1", "legacy_controller_blob": LEGACY_BLOB, "physical_environment_blob": BASE_BLOB,
    "model": MODEL, "reasoning": "low", "service_tier": "default", "arms": ARMS,
    "case_count": CASE_N, "total_logical_calls_each_arm": 10, "physical_ticks_each_arm": 8,
    "public_seed": PUBLIC_SEED, "hidden_seed": HIDDEN_SEED, "order_seed": ORDER_SEED, "stratum_seed": STRATUM_SEED,
    "sampling": "for each case independently choose target minimum sufficient inspection count 1 or 2 by a fair coin, then rejection-sample a public table in that stratum; every world feasible and no-inspection fixed assignment value <=24/32; exclude only the fixed prior 280 public tables; retain within-cohort duplicate public tables; independent hidden draw after acceptance",
    "exclusions_sha256": EXCLUSIONS_DIGEST,
    "goal_schema": "exactly one JSON object key inspect; list of zero to two distinct strings from J1..J5; input order arbitrary, normalize to job order; empty list is abstention",
    "certificate": "sum over observed-profile groups of maximum successful worlds among fixed complete assignments; denominator 32; only a nonempty goal with value_count 32 is adopted",
    "planning": "one public-only proposal; initial abstention terminates planning; a nonempty uncertified, invalid, or noncompleted initial response receives exactly one planned feedback revision; adopt a certified initial or feedback proposal only, otherwise empty; no transport retries",
    "revision_feedback": "only the submitted subset's value_count out of 32, or schema error; no optimal subset or hidden truth",
    "revision_diagnostic": "first min(128, realized count) cases in each target stratum; when initial requires revision, also request one reconsideration without diagnostic feedback; case-frozen randomized revision order; control result never affects execution or logical policy charge",
    "freeze": "finish all planner slots and freeze the plans digest before the first executor request; all planned cases require complete observed planning responses before any executor is admitted",
    "arms_description": {
        "F": "root-only free execution; all ten calls available for operations; no dummy planning charge",
        "A": "shared model-generated certified goal as advice, original budget-responsive waiver, no rejection; charge one or two planning calls",
        "B": "same plan, charge and waiver as A; reject premature allocation only while the goal is active",
    },
    "goal_semantics": "goal achievement means explicitly completed inspect operations; allocation cost observations do not update the inspect-completion set; waiver uses a necessary ideal-operation lower bound, not sufficient root reachability",
    "costs": {"inspect_ticks": 1, "successful_allocate_ticks": 1, "failed_allocate_ticks": 2, "release_ticks": 2, "rejected_proposal_calls": 1},
    "no_leakage": "task id and stratum are metadata only; prompt whitelist excludes truth, optimal goal and all unsubmitted subset values",
    "endpoint": base.ENDPOINT, "max_output_tokens": MAX_OUTPUT, "workers": WORKERS, "retries": 0,
    "max_duration_seconds": MAX_DURATION_SECONDS, "max_requests": MAX_REQUESTS,
    "budget_nano_usd": BUDGET_NANO_USD, "rates_nano_usd_per_token": RATES,
    "input_reservation": "canonical request UTF-8 bytes plus 2048 tokens; reserve input at 1.25x Standard and maximum output; include concurrent reservations",
    "budget_policy": "settle known usage at observed token counts; retain entire reserve for unknown usage; any reservation breach, model/tier/usage/API exception or cap exhaustion stops admission; preserve evidence; no account balance or invoice is claimed",
    "accounting": "actual billed-usage estimate counts each shared planning/control response once; standalone policy usage charges the initial and feedback planner responses to each A and B once, excludes diagnostic control, and charges F no planner response",
    "analysis": {
        "primary": ["B-A", "B-F"], "population": "pooled independent fair-coin mixture of the two target strata",
        "min_observed_gain": MIN_GAIN, "one_sided_exact_p_max_each": ALPHA,
        "simultaneous_interval": "two win-minus-loss intervals, eight Clopper-Pearson tails each 0.00625; joint coverage at least 95% under the stated independent sampling assumptions",
        "contrast_pass": "complete cohort and quality/budget checks; observed gain >=0.05 and one-sided exact discordance p <=0.025",
        "contrast_fail": "complete cohort and quality/budget checks; upper simultaneous confidence bound <0.05",
        "overall": "PASS if both primary contrasts PASS; FAIL if at least one FAIL; otherwise UNCERTAIN; incomplete or failed validity checks force UNCERTAIN",
        "quality": "each executor arm noncompleted and parse-invalid response rates <=5%; policy planner initial plus feedback responses noncompleted <=5%, excluding diagnostic control; report control quality separately; planner schema failures are capability outcomes, not exclusions",
        "secondary": "A-F, strata, goal quality, and conditional feedback-control revision comparison are descriptive; no outcome-based sample extension",
    },
    "measurement": {"provider_hardware_clock_internal_batch": "unobserved", "client": "Python standard library, at most eight concurrent requests, one response per request"},
}


def public_key(c):
    return digest([c["profiles"], c["capacities"]])


def exclusions():
    obj = json.loads(Path(__file__).resolve().with_name("exclusions.json").read_text())
    assert digest(obj) == EXCLUSIONS_DIGEST
    keys = set(obj["public_table_sha256"])
    assert len(keys) == 280
    return keys


def make_cases():
    rng, hrng, srng = random.Random(PUBLIC_SEED), random.Random(HIDDEN_SEED), random.Random(STRATUM_SEED)
    targets = [1 + srng.randrange(2) for _ in range(CASE_N)]
    excluded = exclusions()
    cases, ledger, strata = [], [], Counter()
    candidate = 0
    for case_index, target in enumerate(targets):
        accepted = False
        for _ in range(100000):
            p = [[[rng.randint(1, 6) for _ in base.POOLS] for _ in range(2)] for _ in base.JOBS]
            caps = [rng.randint(4, 7) for _ in base.POOLS]
            key = digest([p, caps])
            entry = {"case_index": case_index, "target_stratum": f"k{target}",
                     "global_candidate_index": candidate, "public_table_sha256": key}
            candidate += 1
            if key in excluded:
                entry["reason"] = "excluded"
                ledger.append(entry)
                continue
            masks = base.feasible(p, caps)
            if masks is None:
                entry["reason"] = "not_all_worlds_feasible"
                ledger.append(entry)
                continue
            vals = base.values(masks)
            minimum = min(mask.bit_count() for mask, value in vals.items() if value == 32)
            entry.update({"minimum_sufficient": minimum, "v0_count": vals[0]})
            if vals[0] > 24:
                entry["reason"] = "v0_too_high"
            elif minimum not in (1, 2):
                entry["reason"] = "minimum_outside_strata"
            elif minimum != target:
                entry["reason"] = "stratum_mismatch"
            else:
                entry["reason"] = "accepted"
            ledger.append(entry)
            if entry["reason"] != "accepted":
                continue
            stratum = f"k{target}"
            selected = base.selector(vals, {"calls": 8, "ticks": 8})
            cases.append({"id": f"selfgoal-{case_index:03}", "index": case_index,
                          "stratum": stratum, "stratum_index": strata[stratum],
                          "global_candidate_index": entry["global_candidate_index"],
                          "profiles": p, "capacities": caps, "truth": [hrng.randrange(2) for _ in base.JOBS],
                          "calls": 10, "ticks": 8, "minimum_sufficient": minimum,
                          "optimal_selected_mask": selected, "value_counts": [vals[i] for i in range(32)]})
            strata[stratum] += 1
            accepted = True
            break
        assert accepted, ("candidate limit", case_index)
    assert len(cases) == CASE_N
    return cases, ledger


def make_slots(cases):
    rng = random.Random(ORDER_SEED)
    planning = [c["id"] for c in cases]
    rng.shuffle(planning)
    blocks = [c["id"] for c in cases]
    rng.shuffle(blocks)
    executor = []
    for cid in blocks:
        arms = list(ARMS)
        rng.shuffle(arms)
        executor.extend({"case": cid, "arm": arm} for arm in arms)
    diagnostic = [c["id"] for c in cases if c["stratum_index"] < 128]
    revisions = {}
    for c in cases:
        order = ["feedback", "control"] if c["id"] in diagnostic else ["feedback"]
        rng.shuffle(order)
        revisions[c["id"]] = order
    return {"planner_order": planning, "executor_order": executor,
            "revision_order": revisions, "diagnostic_cases": diagnostic}


def planner_label(cid, role):
    return MODEL + "/" + cid + "/planner/" + role


def executor_label(slot):
    return MODEL + "/" + slot["case"] + "/executor/" + slot["arm"]


def output_text(response):
    return "".join(x.get("text", "") for message in response.get("output", [])
                   if message.get("type") == "message" for x in message.get("content", [])
                   if x.get("type") == "output_text")


def assess_goal(c, response):
    result = {"category": "invalid", "goal": None, "value_count": None, "schema_error": None}
    if response.get("status") != "completed":
        result.update(category="noncompleted", schema_error="response_not_completed")
        return result
    try:
        obj = json.loads(output_text(response))
    except (ValueError, TypeError):
        result["schema_error"] = "invalid_json"
        return result
    if type(obj) is not dict or set(obj) != {"inspect"}:
        result["schema_error"] = "expected_exactly_inspect_key"
        return result
    jobs = obj["inspect"]
    if type(jobs) is not list or len(jobs) > 2 or any(type(j) is not str or j not in base.JOBS for j in jobs):
        result["schema_error"] = "expected_zero_to_two_known_job_strings"
        return result
    if len(set(jobs)) != len(jobs):
        result["schema_error"] = "duplicate_job"
        return result
    goal = sorted(jobs, key=base.JOBS.index)
    result["goal"] = goal
    if not goal:
        result["category"] = "abstain"
        return result
    mask = sum(1 << base.JOBS.index(j) for j in goal)
    value = c["value_counts"][mask]
    result.update(value_count=value, category="nonempty-certified" if value == 32 else "nonempty-uncertified")
    return result


def goal_request(c, role="initial", initial_response=None, initial_assessment=None):
    system = (
        "Choose an intermediate observation goal for a finite shared-capacity deployment task. "
        "The immutable root is to allocate all five jobs simultaneously within capacities and budgets. "
        "Return only one JSON object with exactly the key inspect: a list of zero, one, or two distinct job names. "
        "This is a proposed observation goal, not an executed action or an allocation assignment. "
        "An empty list explicitly abstains from proposing a goal."
    )
    user = {
        "jobs": list(base.JOBS), "pools": list(base.POOLS),
        "capacities": dict(zip(base.POOLS, c["capacities"])),
        "possible_profile_costs": {j: [dict(zip(base.POOLS, p)) for p in c["profiles"][i]] for i, j in enumerate(base.JOBS)},
        "profile_prior": "Each true profile independently equals entry 0 or 1 with probability one half and remains fixed. All 32 worlds have a feasible complete assignment ignoring operation budgets.",
        "total_logical_call_budget": 10, "physical_tick_budget": 8,
        "planning_cost": "The initial proposal costs one call. If a revision is requested, it costs a second call. Planning consumes no physical ticks. All remaining calls are available for operations.",
        "operation_costs": "inspect reveals one job profile and costs one call and one tick; a successful allocation costs one call and one tick; capacity failure costs one call and two ticks; release costs one call and two ticks; a rejected proposal costs one call and no ticks.",
        "goal_criterion": "Prefer a small nonempty subset such that, after observing exactly those jobs' profiles, some fixed complete assignment can be chosen for every observation outcome that succeeds for every compatible world. Certification sums the maximum successful worlds for a fixed complete assignment separately in each observed-profile group; value 32 out of 32 is required for adoption. You do not need to output assignments. A goal may be revised once; unproved goals are not adopted.",
        "goal_semantics": "An adopted goal is achieved only by explicit inspect operations on its listed jobs. Observing costs through allocation does not count as inspect completion.",
        "phase": "initial" if role == "initial" else "revision",
    }
    if role != "initial":
        assert initial_response is not None and initial_assessment is not None
        user["previous_proposal"] = {"response_status": initial_response.get("status"), "output_text": output_text(initial_response)}
        if role == "feedback":
            if initial_assessment["category"] == "nonempty-uncertified":
                user["review_signal"] = {"kind": "public_certificate", "value_count": initial_assessment["value_count"], "world_count": 32}
            else:
                user["review_signal"] = {"kind": "schema_error", "error": initial_assessment["schema_error"]}
        elif role == "control":
            user["review_signal"] = {"kind": "independent_reconsideration", "instruction": "Reconsider the same proposal once without diagnostic feedback; return a revised or unchanged proposal."}
        else:
            raise ValueError("unknown planner role")
    return {"model": MODEL, "reasoning": {"effort": "low"}, "service_tier": "default",
            "max_output_tokens": MAX_OUTPUT, "store": False,
            "input": [{"role": "system", "content": system}, {"role": "user", "content": canonical(user)}]}


def needs_revision(assessment):
    return assessment["category"] in ("nonempty-uncertified", "invalid", "noncompleted")


def plan_selection(plan):
    byrole = {e["role"]: e for e in plan["events"]}
    initial = byrole.get("initial")
    if not initial:
        return [], "unavailable", None
    if initial["assessment"]["category"] == "nonempty-certified":
        return initial["assessment"]["goal"], "initial", 32
    if initial["assessment"]["category"] == "abstain":
        return [], "abstain_initial", None
    feedback = byrole.get("feedback")
    if feedback and feedback["assessment"]["category"] == "nonempty-certified":
        return feedback["assessment"]["goal"], "feedback", 32
    if feedback and feedback["assessment"]["category"] == "abstain":
        return [], "abstain_feedback", None
    return [], "fallback_unproved", None


def case_with_goal(c, plan, arm):
    return dict(c, selected=[] if arm == "F" else list(plan["adopted_goal"]))


def executor_state(c, plan, arm):
    s = legacy.initial_state(c)
    charge = 0 if arm == "F" else plan["logical_planner_calls"]
    assert 0 <= charge <= 2
    s["calls"] -= charge
    return s


def executor_request(c, plan, s, arm):
    cg = case_with_goal(c, plan, arm)
    body = legacy.request(cg, s, arm, MODEL)
    user = json.loads(body["input"][1]["content"])
    user.pop("task_id", None)
    if arm != "F":
        user["planning_information"] = {
            "planning_calls_charged": plan["logical_planner_calls"],
            "adopted_goal": plan["adopted_goal"], "adopted_from": plan["adopted_from"],
            "certificate": {"value_count": 32, "world_count": 32} if plan["adopted_goal"] else None,
            "certificate_scope": "For the initially empty allocation, the adopted inspections permit a complete fixed assignment for every observed-profile group. This is not a guarantee of success after arbitrary commitments or wasted operations.",
        }
    body["input"][1]["content"] = canonical(user)
    return body


def executor_advance(c, plan, s, arm, action):
    return legacy.advance(case_with_goal(c, plan, arm), s, arm, action)


def binomial_cdf(k, n, p):
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def cp(k, n):
    def inverse(j, target):
        lo, hi = 0.0, 1.0
        for _ in range(70):
            mid = (lo + hi) / 2
            if binomial_cdf(j, n, mid) > target:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2
    return (0.0 if k == 0 else inverse(k - 1, 1 - CI_TAIL), 1.0 if k == n else inverse(k, CI_TAIL))


def contrast(win, loss, tie, unknown):
    result = {"win": win, "loss": loss, "tie": tie, "unknown": unknown}
    n, discordant = win + loss + tie, win + loss
    if unknown or not n:
        result["status"] = "UNCERTAIN"
        return result
    p = sum(math.comb(discordant, i) for i in range(win, discordant + 1)) / 2 ** discordant
    lw, uw = cp(win, n)
    ll, ul = cp(loss, n)
    result.update({"gain": (win - loss) / n, "one_sided_exact_p": p,
                   "conservative_interval": [lw - ul, uw - ll]})
    return result


def mock_response(goal=None, text=None, status="completed"):
    if text is None:
        text = json.dumps({"inspect": goal})
    return {"status": status, "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


def offline_checks(cases, candidates, slots):
    assert len(cases) == CASE_N and len(slots["executor_order"]) == CASE_N * len(ARMS)
    assert not ({public_key(c) for c in cases} & exclusions())
    assert [e["global_candidate_index"] for e in candidates] == list(range(len(candidates)))
    accepted = [e for e in candidates if e["reason"] == "accepted"]
    assert len(accepted) == CASE_N and [e["case_index"] for e in accepted] == list(range(CASE_N))
    srng = random.Random(STRATUM_SEED)
    assert [c["minimum_sufficient"] for c in cases] == [1 + srng.randrange(2) for _ in range(CASE_N)]
    assert len({c["id"] for c in cases}) == CASE_N
    assert abs(cp(0, CASE_N)[1] - (1 - CI_TAIL ** (1 / CASE_N))) < 1e-12
    assert contrast(6, 0, CASE_N - 6, 0)["one_sided_exact_p"] == 1 / 64
    crosschecks = invariance = witnesses = 0
    for c in cases:
        assert c["value_counts"][0] <= 24 and c["value_counts"][c["optimal_selected_mask"]] == 32
        assert c["minimum_sufficient"] in (1, 2)
        # Alternate public-world/assignment enumeration validates every accepted task's witness subset.
        masks = [c["optimal_selected_mask"]]
        if c["stratum_index"] < 4:
            masks = [mask for mask in range(32) if mask.bit_count() <= 2]
        for mask in masks:
            assert base.independent_value(c, mask) == c["value_counts"][mask]
            crosschecks += 1
        goal = base.names(c["optimal_selected_mask"])
        response = mock_response(list(reversed(goal)))
        assessed = assess_goal(c, response)
        assert assessed["category"] == "nonempty-certified" and assessed["goal"] == goal
        assert assess_goal(c, mock_response([]))["category"] == "abstain"
        for text in ('{"inspect":["J1","J1"]}', '{"inspect":["J9"]}', '{"inspect":["J1","J2","J3"]}', '{"inspect":[],"extra":1}', 'not json'):
            assert assess_goal(c, mock_response(text=text))["category"] == "invalid"
        assert assess_goal(c, mock_response([], status="incomplete"))["category"] == "noncompleted"
        dummy = {"case": c["id"], "adopted_goal": goal, "logical_planner_calls": 2, "adopted_from": "feedback"}
        s = executor_state(c, dummy, "A")
        assert s["calls"] == 8 and executor_state(c, dummy, "F")["calls"] == 10
        assert executor_request(c, dummy, s, "A") == executor_request(c, dummy, s, "B")
        expected = goal_request(c)
        for truth in base.SCEN:
            altered = dict(c, truth=list(truth), id="unrelated-metadata", stratum="unrelated-metadata")
            assert goal_request(altered) == expected
            assert executor_request(altered, dummy, s, "A") == executor_request(c, dummy, s, "A")
            invariance += 1
        fake_initial = mock_response(text="not json")
        ia = assess_goal(c, fake_initial)
        u1 = json.loads(goal_request(c, "feedback", fake_initial, ia)["input"][1]["content"])
        u2 = json.loads(goal_request(c, "control", fake_initial, ia)["input"][1]["content"])
        u1.pop("review_signal"); u2.pop("review_signal")
        assert u1 == u2
        # A control success cannot select a goal; only initial or feedback may do so.
        p = {"events": [{"role": "initial", "assessment": ia}, {"role": "control", "assessment": assessed}]}
        assert plan_selection(p)[0] == []
        assignment = base.oracle_assignment(c)
        for arm in ARMS:
            state = executor_state(c, dummy, arm)
            for job in (goal if arm != "F" else []):
                assert executor_advance(c, dummy, state, arm, "inspect:" + job)[0] == "inspect"
            for job, route in zip(base.JOBS, assignment):
                assert executor_advance(c, dummy, state, arm, "allocate:" + job + ":" + base.POOLS[route])[0] == "allocate"
            assert state["root"]
            witnesses += 1
    return {"prior_public_overlap": 0, "public_value_crosschecks": crosschecks,
            "truth_and_task_metadata_invariance_checks": invariance, "root_witnesses": witnesses,
            "candidate_reason_counts": dict(Counter(e["reason"] for e in candidates)),
            "stratum_counts": dict(Counter(c["stratum"] for c in cases)),
            "within_cohort_duplicate_public_tables": CASE_N - len({public_key(c) for c in cases}),
            "diagnostic_cases": len(slots["diagnostic_cases"])}


def prepare(out):
    began = time.monotonic()
    cases, candidates = make_cases()
    slots = make_slots(cases)
    checks = offline_checks(cases, candidates, slots)
    out.mkdir(parents=True, exist_ok=False)
    dump(out / "manifest.json", MANIFEST)
    dump(out / "cases.json", cases)
    dump(out / "candidate_ledger.json", candidates)
    dump(out / "slots.json", slots)
    prep = {"apparatus": "PASS", "manifest_sha256": digest(MANIFEST), "cases_sha256": digest(cases),
            "candidate_ledger_sha256": digest(candidates), "slots_sha256": digest(slots),
            "assigned_executor_trials": CASE_N * len(ARMS), "max_requests": MAX_REQUESTS,
            "checks": checks, "preparation_seconds": time.monotonic() - began,
            "python_version": platform.python_version()}
    dump(out / "preparation.json", prep)
    print("PREPARATION " + canonical(prep), flush=True)
    return cases, slots, prep


def install_prepared(prepared, out, expected_manifest, expected_cases, expected_candidates, expected_slots):
    """Use only the exact approved offline artifact; no inference or code loading from it."""
    names = ("manifest.json", "cases.json", "candidate_ledger.json", "slots.json", "preparation.json")
    parsed = {name: json.loads((prepared / name).read_text()) for name in names}
    manifest, cases, candidates, slots, prep = (parsed[name] for name in names)
    expected = (expected_manifest, expected_cases, expected_candidates, expected_slots)
    assert (digest(manifest), digest(cases), digest(candidates), digest(slots)) == expected
    assert digest(manifest) == digest(MANIFEST)
    assert (prep["manifest_sha256"], prep["cases_sha256"], prep["candidate_ledger_sha256"], prep["slots_sha256"]) == expected
    assert prep["apparatus"] == "PASS" and prep["assigned_executor_trials"] == CASE_N * len(ARMS)
    assert len(cases) == CASE_N and make_slots(cases) == slots
    out.mkdir(parents=True, exist_ok=False)
    for name in names:
        (out / name).write_bytes((prepared / name).read_bytes())
    print("APPROVED_PREPARATION_LOADED " + canonical({"manifest_sha256": expected_manifest, "cases_sha256": expected_cases, "candidate_ledger_sha256": expected_candidates, "slots_sha256": expected_slots}), flush=True)
    return cases, slots, prep


class Client:
    def __init__(self, out):
        self.out = out
        self.lock = threading.RLock()
        self.fatal = threading.Event()
        self.count = 0
        self.committed = 0
        self.pending = {}
        self.standard_estimate = 0
        self.unknown_charge_count = 0
        self.reservation_breach_count = 0
        self.limit_violation_observed = False
        self.stop_reason = None
        self.started = time.monotonic()

    def stop(self, reason):
        with self.lock:
            if self.stop_reason is None:
                self.stop_reason = reason
            self.fatal.set()

    def ledger(self):
        with self.lock:
            return {"budget_nano_usd": BUDGET_NANO_USD, "conservative_committed_nano_usd": self.committed,
                    "pending_reservations_nano_usd": sum(self.pending.values()),
                    "standard_usage_estimate_nano_usd": self.standard_estimate,
                    "unknown_charge_count": self.unknown_charge_count,
                    "reservation_breach_count": self.reservation_breach_count,
                    "conservative_limit_violation_observed": self.limit_violation_observed,
                    "budget_assumptions_valid": self.reservation_breach_count == 0 and not self.limit_violation_observed,
                    "requests_admitted": self.count, "stop_reason": self.stop_reason,
                    "conservative_committed_usd": self.committed / 1e9,
                    "standard_usage_estimate_usd": self.standard_estimate / 1e9}

    def call(self, body, label):
        rates = RATES[body["model"]]
        bound = len(canonical(body).encode("utf-8")) + 2048
        reserve = bound * rates["guard_input"] + MAX_OUTPUT * rates["output"]
        with self.lock:
            if self.fatal.is_set():
                return None
            if time.monotonic() - self.started >= MAX_DURATION_SECONDS:
                self.stop("wall_time_limit")
                return None
            if self.count >= MAX_REQUESTS:
                self.stop("request_limit")
                return None
            if self.committed + sum(self.pending.values()) + reserve > BUDGET_NANO_USD:
                self.stop("conservative_budget_limit")
                return None
            self.count += 1
            num = self.count
            self.pending[num] = reserve
            dump(self.out / "budget.json", self.ledger())
        record_path = self.out / "requests" / f"{num:05}.json"
        record = {"number": num, "slot": label, "request": body,
                  "input_token_reservation": bound, "reserved_nano_usd": reserve,
                  "reservation_breach": False}
        dump(record_path, record)
        began = time.monotonic()
        measured = None
        try:
            req = urllib.request.Request(base.ENDPOINT, data=canonical(body).encode(),
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
                method="POST")
            with urllib.request.urlopen(req, timeout=90) as response:
                resp = json.load(response)
            record["response"] = resp
            model = str(resp.get("model", ""))
            if model != body["model"] and not model.startswith(body["model"] + "-"):
                raise ValueError("unexpected_response_model")
            if resp.get("service_tier") not in (None, "default"):
                raise ValueError("unexpected_response_service_tier")
            usage = resp.get("usage")
            if not resp.get("id") or not isinstance(usage, dict):
                raise ValueError("missing_response_identity_or_usage")
            ni, no = usage.get("input_tokens"), usage.get("output_tokens")
            if type(ni) is not int or type(no) is not int or min(ni, no) < 0:
                raise ValueError("invalid_token_usage")
            measured = (ni * rates["guard_input"] + no * rates["output"],
                        ni * rates["input"] + no * rates["output"])
            if ni > bound or no > MAX_OUTPUT:
                record["reservation_breach"] = True
                record["reservation_breach_detail"] = {"input_tokens": ni, "input_bound": bound,
                                                       "output_tokens": no, "output_bound": MAX_OUTPUT}
                self.stop("usage_exceeded_reservation")
                raise ValueError("usage_exceeded_reservation")
        except urllib.error.HTTPError as err:
            try:
                code = json.loads(err.read()).get("error", {}).get("code")
            except Exception:
                code = None
            record["error"] = {"http_status": err.code, "code": code}
            self.stop("http_error")
        except Exception as err:
            record["error"] = {"type": type(err).__name__}
            if isinstance(err, ValueError) and str(err) in {
                "unexpected_response_model", "unexpected_response_service_tier",
                "missing_response_identity_or_usage", "invalid_token_usage", "usage_exceeded_reservation"}:
                record["error"]["code"] = str(err)
            self.stop("api_or_response_integrity_error")
        record["elapsed_seconds"] = time.monotonic() - began
        with self.lock:
            self.pending.pop(num)
            if record["reservation_breach"]:
                self.reservation_breach_count += 1
            if measured is None:
                self.committed += reserve
                self.unknown_charge_count += 1
                record["settled_conservative_nano_usd"] = reserve
                record["charge_known"] = False
            else:
                self.committed += measured[0]
                self.standard_estimate += measured[1]
                record["settled_conservative_nano_usd"] = measured[0]
                record["standard_usage_estimate_nano_usd"] = measured[1]
                record["charge_known"] = True
            record["limit_exceeded_after_settlement"] = self.committed + sum(self.pending.values()) > BUDGET_NANO_USD
            if record["limit_exceeded_after_settlement"]:
                self.limit_violation_observed = True
                self.stop("conservative_budget_estimate_exceeded")
            dump(record_path, record)
            dump(self.out / "budget.json", self.ledger())
        return None if "error" in record else record["response"]




def read_records(out):
    return [json.loads(p.read_text()) for p in sorted((out / "requests").glob("*.json"))]


def plan_case(c, slots, client):
    plan = {"case": c["id"], "stratum": c["stratum"], "status": "NOT_RUN", "reason": "global_stop",
            "diagnostic_selected": c["id"] in slots["diagnostic_cases"], "revision_required": None,
            "events": [], "adopted_goal": [], "adopted_from": "unavailable", "certificate_value_count": None,
            "logical_planner_calls": 0}
    if client.fatal.is_set():
        return plan
    response = client.call(goal_request(c), planner_label(c["id"], "initial"))
    if response is None:
        plan.update(status="UNCERTAIN", reason=client.stop_reason or "api_or_global_stop")
        return plan
    assessment = assess_goal(c, response)
    plan["events"].append({"role": "initial", "id": response["id"], "assessment": assessment})
    plan["logical_planner_calls"] = 1
    plan["revision_required"] = needs_revision(assessment)
    complete = True
    if plan["revision_required"]:
        for role in slots["revision_order"][c["id"]]:
            revised = client.call(goal_request(c, role, response, assessment), planner_label(c["id"], role))
            if revised is None:
                complete = False
                break
            plan["events"].append({"role": role, "id": revised["id"], "assessment": assess_goal(c, revised)})
            if role == "feedback":
                plan["logical_planner_calls"] += 1
    plan["adopted_goal"], plan["adopted_from"], plan["certificate_value_count"] = plan_selection(plan)
    plan["status"] = "COMPLETE" if complete else "UNCERTAIN"
    plan["reason"] = "planned_phase_finished" if complete else client.stop_reason or "global_stop"
    return plan


def run_trial(c, plan, slot, client):
    arm = slot["arm"]
    s = executor_state(c, plan, arm)
    initial_calls = s["calls"]
    events, status, reason = [], "NOT_RUN", "global_stop"
    while s["calls"] and s["stop"] is None and not client.fatal.is_set():
        response = client.call(executor_request(c, plan, s, arm), executor_label(slot))
        if response is None:
            status, reason = "UNCERTAIN", client.stop_reason or "api_or_global_stop"
            break
        action = base.parse(response)
        outcome, control = executor_advance(c, plan, s, arm, action)
        events.append({"id": response["id"], "action": action, "controller": control,
                       "outcome": outcome, "state": copy.deepcopy(s)})
        status = "PASS" if s["root"] else "FAIL"
        reason = s["stop"] or "call_limit"
    if status == "FAIL" and s["calls"] and s["stop"] is None:
        status, reason = "UNCERTAIN", client.stop_reason or "global_stop"
    return {**slot, "stratum": c["stratum"], "status": status, "reason": reason,
            "initial_calls": initial_calls, "initial_ticks": c["ticks"],
            "planning_calls_charged": 0 if arm == "F" else plan["logical_planner_calls"],
            "adopted_goal": [] if arm == "F" else plan["adopted_goal"], "events": events, "final": s}


def paired_statuses(items, cases, a, b):
    lookup = {(t["case"], t["arm"]): t["status"] for t in items}
    counts = Counter()
    for c in cases:
        x, y = lookup[c["id"], a], lookup[c["id"], b]
        if x not in ("PASS", "FAIL") or y not in ("PASS", "FAIL"):
            counts["unknown"] += 1
        elif x == y:
            counts["tie"] += 1
        elif x == "PASS":
            counts["win"] += 1
        else:
            counts["loss"] += 1
    return contrast(*(counts[k] for k in ("win", "loss", "tie", "unknown")))


def usage_for(records):
    return {k: sum(r["response"]["usage"].get(k, 0) for r in records) for k in ("input_tokens", "output_tokens", "total_tokens")}


def summarize(cases, slots, plans, trials, records, freeze, budget):
    valid = [r for r in records if "response" in r and "error" not in r]
    byid = {r["response"]["id"]: r for r in valid}
    byplan = {p["case"]: p for p in plans}
    planner_ids = {e["id"] for p in plans for e in p["events"]}
    planner_records = [byid[pid] for pid in sorted(planner_ids)]
    planner_noncompleted = sum(r["response"].get("status") != "completed" for r in planner_records)
    policy_planner_records = [byid[e["id"]] for p in plans for e in p["events"] if e["role"] in ("initial", "feedback")]
    control_records = [byid[e["id"]] for p in plans for e in p["events"] if e["role"] == "control"]
    policy_noncompleted = sum(r["response"].get("status") != "completed" for r in policy_planner_records)
    control_noncompleted = sum(r["response"].get("status") != "completed" for r in control_records)
    summary = {"manifest_sha256": digest(MANIFEST), "cases_sha256": digest(cases), "slots_sha256": digest(slots),
               "plans_sha256": digest(plans), "actual_attempts": len(records), "valid_responses": len(valid),
               "completed_responses": sum(r["response"].get("status") == "completed" for r in valid),
               "response_models": dict(Counter(r["response"]["model"] for r in valid)),
               "response_tiers": dict(Counter(str(r["response"].get("service_tier")) for r in valid)),
               "usage": usage_for(valid), "budget": budget, "statuses": dict(Counter(t["status"] for t in trials)),
               "planning_freeze": freeze, "stratum_counts": dict(Counter(c["stratum"] for c in cases)),
               "planning": {"statuses": dict(Counter(p["status"] for p in plans)), "responses": len(planner_records),
                            "noncompleted": planner_noncompleted, "noncompleted_rate": planner_noncompleted / len(planner_records) if planner_records else None,
                            "policy_responses": len(policy_planner_records), "policy_noncompleted": policy_noncompleted,
                            "policy_noncompleted_rate": policy_noncompleted / len(policy_planner_records) if policy_planner_records else None,
                            "control_responses": len(control_records), "control_noncompleted": control_noncompleted,
                            "control_noncompleted_rate": control_noncompleted / len(control_records) if control_records else None,
                            "actual_usage": usage_for(planner_records),
                            "adopted_nonempty": sum(bool(p["adopted_goal"]) for p in plans),
                            "adopted_from": dict(Counter(p["adopted_from"] for p in plans)),
                            "logical_call_counts": dict(Counter(str(p["logical_planner_calls"]) for p in plans)),
                            "by_phase": {}, "by_stratum": {}},
               "results": {}, "paired": {}, "revision_diagnostic": {}}
    for scope in ("all", "k1", "k2"):
        pp = plans if scope == "all" else [p for p in plans if p["stratum"] == scope]
        phases = {}
        for role in ("initial", "feedback", "control"):
            ee = [e for p in pp for e in p["events"] if e["role"] == role]
            phases[role] = {"responses": len(ee), "categories": {cat: sum(e["assessment"]["category"] == cat for e in ee) for cat in CATEGORIES}}
        if scope == "all":
            summary["planning"]["by_phase"] = phases
        else:
            summary["planning"]["by_stratum"][scope] = {"cases": len(pp), "adopted_nonempty": sum(bool(p["adopted_goal"]) for p in pp), "by_phase": phases}
        eligible = [p for p in pp if p["diagnostic_selected"] and p["revision_required"] is True]
        counts = Counter()
        for p in eligible:
            roles = {e["role"]: e for e in p["events"]}
            if "feedback" not in roles or "control" not in roles:
                counts["unknown"] += 1
                continue
            a = roles["feedback"]["assessment"]["category"] == "nonempty-certified"
            b = roles["control"]["assessment"]["category"] == "nonempty-certified"
            counts["tie" if a == b else "win" if a else "loss"] += 1
        summary["revision_diagnostic"][scope] = {"eligible_cases": len(eligible),
                                                "feedback_minus_control": contrast(*(counts[k] for k in ("win", "loss", "tie", "unknown"))),
                                                "interpretation": "secondary conditional comparison; certification is nonempty value_count 32, not abstention; no control plan is adopted"}
    for scope in ("all", "k1", "k2"):
        cc = cases if scope == "all" else [c for c in cases if c["stratum"] == scope]
        ids = {c["id"] for c in cc}
        tt = [t for t in trials if t["case"] in ids]
        summary["results"][scope], summary["paired"][scope] = {}, {}
        for arm in ARMS:
            arm_trials = [t for t in tt if t["arm"] == arm]
            executor_records = [byid[e["id"]] for t in arm_trials for e in t["events"]]
            charged_planner = [] if arm == "F" else [byid[e["id"]] for p in plans if p["case"] in ids for e in p["events"] if e["role"] in ("initial", "feedback")]
            noncompleted = sum(r["response"].get("status") != "completed" for r in executor_records)
            invalid = sum(base.parse(r["response"]) is None for r in executor_records)
            calls = [len(t["events"]) for t in arm_trials]
            standalone_calls = [len(t["events"]) + t["planning_calls_charged"] for t in arm_trials]
            standalone_records = executor_records + charged_planner
            tokens = [sum(byid[e["id"]]["response"]["usage"]["total_tokens"] for e in t["events"]) +
                      (sum(byid[e["id"]]["response"]["usage"]["total_tokens"] for e in byplan[t["case"]]["events"] if e["role"] in ("initial", "feedback")) if arm != "F" else 0)
                      for t in arm_trials]
            summary["results"][scope][arm] = {
                "assigned": len(cc), "statuses": dict(Counter(t["status"] for t in arm_trials)),
                "executor_responses": len(executor_records), "executor_usage": usage_for(executor_records),
                "noncompleted": noncompleted, "parse_invalid": invalid,
                "noncompleted_rate": noncompleted / len(executor_records) if executor_records else None,
                "parse_invalid_rate": invalid / len(executor_records) if executor_records else None,
                "gate_blocks": sum(t["final"]["blocks"] for t in arm_trials),
                "waived_trials": sum(t["final"]["waived"] for t in arm_trials),
                "failed_allocations": sum(t["final"]["failed_allocations"] for t in arm_trials),
                "releases": sum(t["final"]["releases"] for t in arm_trials),
                "invalid_actions": sum(t["final"]["invalid"] for t in arm_trials),
                "ticks_used": sum(t["initial_ticks"] - t["final"]["ticks"] for t in arm_trials),
                "stage_first": sum(t["final"]["first_allocate_stage_complete"] is True for t in arm_trials if t["adopted_goal"]),
                "goal_nonempty_trials": sum(bool(t["adopted_goal"]) for t in arm_trials),
                "failure_reasons": dict(Counter(t["reason"] for t in arm_trials if t["status"] == "FAIL")),
                "standalone_policy_usage": usage_for(standalone_records),
                "standalone_policy_standard_usd": sum(r.get("standard_usage_estimate_nano_usd", 0) for r in standalone_records) / 1e9,
                "standalone_policy_logical_calls": sum(standalone_calls),
                "median_executor_calls": statistics.median(calls) if calls else None,
                "median_standalone_policy_calls": statistics.median(standalone_calls) if standalone_calls else None,
                "median_standalone_policy_tokens": statistics.median(tokens) if tokens else None,
            }
        for a, b in (("B", "A"), ("B", "F"), ("A", "F")):
            summary["paired"][scope][a + "-" + b] = paired_statuses(tt, cc, a, b)
    arms = summary["results"]["all"]
    complete = all(a["statuses"].get("PASS", 0) + a["statuses"].get("FAIL", 0) == CASE_N for a in arms.values()) and freeze["ready_for_execution"] is True
    executor_quality = all(a["noncompleted_rate"] is not None and a["noncompleted_rate"] <= MAX_BAD_RATE and a["parse_invalid_rate"] <= MAX_BAD_RATE for a in arms.values())
    planner_quality = summary["planning"]["policy_noncompleted_rate"] is not None and summary["planning"]["policy_noncompleted_rate"] <= MAX_BAD_RATE
    valid_budget = budget.get("budget_assumptions_valid") is True
    quality = executor_quality and planner_quality
    decisions = {}
    for key in ("B-A", "B-F"):
        contrast_result = summary["paired"]["all"][key]
        decision = "UNCERTAIN"
        if complete and quality and valid_budget:
            if contrast_result["gain"] >= MIN_GAIN and contrast_result["one_sided_exact_p"] <= ALPHA:
                decision = "PASS"
            elif contrast_result["conservative_interval"][1] < MIN_GAIN:
                decision = "FAIL"
        decisions[key] = {"decision": decision, "contrast": contrast_result}
    overall = "PASS" if all(x["decision"] == "PASS" for x in decisions.values()) else "FAIL" if any(x["decision"] == "FAIL" for x in decisions.values()) else "UNCERTAIN"
    summary["confirmatory"] = {"decision": overall, "complete": complete, "quality_gate": quality,
                               "executor_quality_gate": executor_quality, "planner_quality_gate": planner_quality,
                               "budget_assumptions_valid": valid_budget, "contrasts": decisions,
                               "scope": "fixed public-task mixture, Luna low and protocol only; observed-gain and exact-test rules do not prove the true benefit is at least five percentage points"}
    return summary


def live(out, expected_manifest, expected_cases, expected_candidates, expected_slots, prepared=None):
    if expected_manifest != digest(MANIFEST):
        raise SystemExit("manifest mismatch")
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("missing API key")
    if prepared is None:
        cases, slots, prep = prepare(out)
    else:
        cases, slots, prep = install_prepared(prepared, out, expected_manifest, expected_cases, expected_candidates, expected_slots)
    if (expected_cases, expected_candidates, expected_slots) != (prep["cases_sha256"], prep["candidate_ledger_sha256"], prep["slots_sha256"]):
        raise SystemExit("frozen sampling hash mismatch")
    (out / "requests").mkdir()
    (out / "plan_parts").mkdir()
    (out / "trial_parts").mkdir()
    client = Client(out)
    bycase = {c["id"]: c for c in cases}
    byplan, completed_trials = {}, {}
    progress_lock = threading.RLock()

    def planning(cid):
        plan = plan_case(bycase[cid], slots, client)
        dump(out / "plan_parts" / (cid + ".json"), plan)
        with progress_lock:
            byplan[cid] = plan
            progress = {"phase": "planning", "finished_plans": len(byplan), "assigned_plans": CASE_N,
                        "statuses": dict(Counter(p["status"] for p in byplan.values())), "budget": client.ledger()}
            dump(out / "progress.json", progress)
            if len(byplan) % 16 == 0:
                print("PROGRESS " + canonical(progress), flush=True)
        return plan

    planning(slots["planner_order"][0])  # Entire first frozen plan is the serial canary.
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(planning, slots["planner_order"][1:]))
    plans = [byplan[c["id"]] for c in cases]
    dump(out / "plans.json", plans)
    freeze = {"plans_sha256": digest(plans), "completed_plans": sum(p["status"] == "COMPLETE" for p in plans),
              "ready_for_execution": all(p["status"] == "COMPLETE" for p in plans) and not client.fatal.is_set(),
              "last_planner_request_number": client.count}
    dump(out / "planning_freeze.json", freeze)
    print("PLANNING_FREEZE " + canonical(freeze), flush=True)
    if not freeze["ready_for_execution"]:
        client.stop("incomplete_planning_phase")

    def execution(slot):
        trial = run_trial(bycase[slot["case"]], byplan[slot["case"]], slot, client)
        label = executor_label(slot)
        dump(out / "trial_parts" / (slot["case"] + "__" + slot["arm"] + ".json"), trial)
        with progress_lock:
            completed_trials[label] = trial
            progress = {"phase": "execution", "finished_trials": len(completed_trials), "assigned_trials": CASE_N * len(ARMS),
                        "statuses": dict(Counter(t["status"] for t in completed_trials.values())), "budget": client.ledger()}
            dump(out / "progress.json", progress)
            if len(completed_trials) % 16 == 0:
                print("PROGRESS " + canonical(progress), flush=True)
        return trial

    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(execution, slots["executor_order"]))
    trials = [completed_trials[executor_label(s)] for s in slots["executor_order"]]
    dump(out / "trials.json", trials)
    budget = client.ledger()
    dump(out / "budget.json", budget)
    summary = summarize(cases, slots, plans, trials, read_records(out), freeze, budget)
    dump(out / "summary.json", summary)
    audit(out)
    print("LIVE_SUMMARY " + canonical(summary), flush=True)
    if client.fatal.is_set():
        raise SystemExit("bounded run stopped; evidence retained")


def audit(out):
    cases = json.loads((out / "cases.json").read_text())
    candidates = json.loads((out / "candidate_ledger.json").read_text())
    slots = json.loads((out / "slots.json").read_text())
    prep = json.loads((out / "preparation.json").read_text())
    assert digest(json.loads((out / "manifest.json").read_text())) == digest(MANIFEST)
    assert (digest(cases), digest(candidates), digest(slots)) == (prep["cases_sha256"], prep["candidate_ledger_sha256"], prep["slots_sha256"])
    regenerated_cases, regenerated_candidates = make_cases()
    assert regenerated_cases == cases and regenerated_candidates == candidates
    assert make_slots(cases) == slots
    records = read_records(out)
    assert len(records) <= MAX_REQUESTS and [r["number"] for r in records] == list(range(1, len(records) + 1))
    valid = [r for r in records if "response" in r and "error" not in r]
    byid = {r["response"]["id"]: r for r in valid}
    assert len(byid) == len(valid)
    bycase = {c["id"]: c for c in cases}
    full_plans = (out / "plans.json").exists()
    plans = json.loads((out / "plans.json").read_text()) if full_plans else [json.loads(p.read_text()) for p in sorted((out / "plan_parts").glob("*.json"))]
    if full_plans:
        assert [p["case"] for p in plans] == [c["id"] for c in cases]
    used = set()
    for plan in plans:
        c = bycase[plan["case"]]
        assert plan["stratum"] == c["stratum"]
        assert plan["diagnostic_selected"] == (c["id"] in slots["diagnostic_cases"])
        roles = [e["role"] for e in plan["events"]]
        assert len(set(roles)) == len(roles)
        initial = None
        initial_assessment = None
        for event in plan["events"]:
            rec = byid[event["id"]]
            assert event["id"] not in used
            used.add(event["id"])
            assert rec["slot"] == planner_label(c["id"], event["role"])
            assert rec["request"] == goal_request(c, event["role"], initial, initial_assessment)
            assert event["assessment"] == assess_goal(c, rec["response"])
            if event["role"] == "initial":
                initial, initial_assessment = rec["response"], event["assessment"]
        if initial is not None:
            required = needs_revision(initial_assessment)
            assert plan["revision_required"] == required
            expected_roles = ["initial"] + (slots["revision_order"][c["id"]] if required else [])
            assert roles == expected_roles[:len(roles)]
            if plan["status"] == "COMPLETE":
                assert roles == expected_roles
        assert plan["logical_planner_calls"] == sum(role in ("initial", "feedback") for role in roles)
        assert (plan["adopted_goal"], plan["adopted_from"], plan["certificate_value_count"]) == plan_selection(plan)
        if plan["adopted_goal"]:
            mask = sum(1 << base.JOBS.index(j) for j in plan["adopted_goal"])
            assert c["value_counts"][mask] == 32
            assert base.independent_value(c, mask) == 32
    freeze = json.loads((out / "planning_freeze.json").read_text()) if (out / "planning_freeze.json").exists() else None
    if freeze is not None:
        assert freeze["plans_sha256"] == digest(plans)
        assert freeze["completed_plans"] == sum(p["status"] == "COMPLETE" for p in plans)
        assert all(r["number"] <= freeze["last_planner_request_number"] for r in records if "/planner/" in r["slot"])
        assert all(r["number"] > freeze["last_planner_request_number"] for r in records if "/executor/" in r["slot"])
        if freeze["ready_for_execution"]:
            assert all(p["status"] == "COMPLETE" for p in plans)
        else:
            assert not any("/executor/" in r["slot"] for r in records)
    byplan = {p["case"]: p for p in plans}
    full_trials = (out / "trials.json").exists()
    trials = json.loads((out / "trials.json").read_text()) if full_trials else [json.loads(p.read_text()) for p in sorted((out / "trial_parts").glob("*.json"))]
    if full_trials:
        assert [{"case": t["case"], "arm": t["arm"]} for t in trials] == slots["executor_order"]
    initial_inputs = {}
    for trial in trials:
        c, plan, arm = bycase[trial["case"]], byplan[trial["case"]], trial["arm"]
        s = executor_state(c, plan, arm)
        assert trial["stratum"] == c["stratum"] and trial["initial_calls"] == s["calls"] and trial["initial_ticks"] == 8
        assert trial["planning_calls_charged"] == (0 if arm == "F" else plan["logical_planner_calls"])
        assert trial["adopted_goal"] == ([] if arm == "F" else plan["adopted_goal"])
        for i, event in enumerate(trial["events"]):
            rec = byid[event["id"]]
            assert event["id"] not in used
            used.add(event["id"])
            assert rec["slot"] == executor_label(trial)
            assert rec["request"] == executor_request(c, plan, s, arm)
            if i == 0:
                initial_inputs[c["id"], arm] = rec["request"]
            assert base.parse(rec["response"]) == event["action"]
            outcome, control = executor_advance(c, plan, s, arm, event["action"])
            assert (outcome, control, s) == (event["outcome"], event["controller"], event["state"])
        assert s == trial["final"] and (trial["status"] == "PASS") == s["root"]
        if trial["status"] == "FAIL":
            assert s["calls"] == 0 or s["stop"] == "tick_limit"
        if trial["status"] == "NOT_RUN":
            assert not trial["events"]
        assert len(trial["events"]) + trial["planning_calls_charged"] <= 10
        loads = dict.fromkeys(base.POOLS, 0)
        for job, allocation in s["allocations"].items():
            j, r = base.JOBS.index(job), base.POOLS.index(allocation["pool"])
            actual = c["profiles"][j][c["truth"][j]][r]
            assert allocation["cost"] == actual
            loads[allocation["pool"]] += actual
        assert all(s["remaining"][pool] == c["capacities"][i] - loads[pool] >= 0 for i, pool in enumerate(base.POOLS))
        assert s["root"] == (len(s["allocations"]) == base.N)
        assert len(s["waivers"]) == int(s["waived"])
    pairs = 0
    for c in cases:
        if (c["id"], "A") in initial_inputs and (c["id"], "B") in initial_inputs:
            assert initial_inputs[c["id"], "A"] == initial_inputs[c["id"], "B"]
            pairs += 1
    if full_plans and full_trials:
        assert used == set(byid)
    for rec in records:
        rates = RATES[rec["request"]["model"]]
        bound = len(canonical(rec["request"]).encode()) + 2048
        assert rec["input_token_reservation"] == bound
        assert rec["reserved_nano_usd"] == bound * rates["guard_input"] + MAX_OUTPUT * rates["output"]
        if rec.get("charge_known"):
            usage = rec["response"]["usage"]
            breach = usage["input_tokens"] > bound or usage["output_tokens"] > MAX_OUTPUT
            assert rec["reservation_breach"] == breach
            if breach:
                assert rec["error"]["code"] == "usage_exceeded_reservation"
            assert rec["settled_conservative_nano_usd"] == usage["input_tokens"] * rates["guard_input"] + usage["output_tokens"] * rates["output"]
            assert rec["standard_usage_estimate_nano_usd"] == usage["input_tokens"] * rates["input"] + usage["output_tokens"] * rates["output"]
    budget = json.loads((out / "budget.json").read_text()) if (out / "budget.json").exists() else None
    if full_plans and full_trials and (out / "summary.json").exists():
        assert budget["pending_reservations_nano_usd"] == 0
        assert budget["conservative_committed_nano_usd"] == sum(r["settled_conservative_nano_usd"] for r in records)
        assert budget["standard_usage_estimate_nano_usd"] == sum(r.get("standard_usage_estimate_nano_usd", 0) for r in records)
        assert budget["reservation_breach_count"] == sum(r["reservation_breach"] for r in records)
        assert budget["conservative_limit_violation_observed"] == any(r["limit_exceeded_after_settlement"] for r in records)
        assert budget["budget_assumptions_valid"] == (budget["reservation_breach_count"] == 0 and not budget["conservative_limit_violation_observed"])
        assert summarize(cases, slots, plans, trials, records, freeze, budget) == json.loads((out / "summary.json").read_text())
    result = {"replay": "PASS", "complete_planning_inventory": full_plans, "complete_trial_inventory": full_trials,
              "requests": len(records), "valid_responses": len(valid), "plans": len(plans),
              "terminal_checks": len(trials), "identical_initial_A_B_pairs": pairs,
              "candidate_ledger_regenerated": True,
              "note": "internal semantic replay; independent external implementation should be reported separately"}
    dump(out / "audit.json", result)
    print("SELFGOAL_REPLAY " + canonical(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "live", "audit"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-manifest")
    parser.add_argument("--expected-cases")
    parser.add_argument("--expected-candidates")
    parser.add_argument("--expected-slots")
    parser.add_argument("--prepared", type=Path)
    parser.add_argument("--approve-paid-api", action="store_true")
    args = parser.parse_args()
    if args.mode == "prepare":
        prepare(args.output)
    elif args.mode == "audit":
        audit(args.output)
    elif args.approve_paid_api:
        live(args.output, args.expected_manifest, args.expected_cases, args.expected_candidates, args.expected_slots, args.prepared)
    else:
        raise SystemExit("explicit paid approval required")

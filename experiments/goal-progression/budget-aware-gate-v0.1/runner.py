#!/usr/bin/env python3
"""Frozen prospective budget-aware goal-control comparison; standard-library only."""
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

BASE_BLOB = "528ee64525674d8fe802dbdb2e4aa781cb963c92"
BASE_PATH = Path(__file__).resolve().parent.parent / "coupled-cap-replication-v0.1" / "runner.py"
if not BASE_PATH.is_file():
    BASE_PATH = Path(__file__).resolve().with_name("prior_runner.py")
_raw = BASE_PATH.read_bytes()
assert hashlib.sha1(b"blob " + str(len(_raw)).encode() + b"\0" + _raw).hexdigest() == BASE_BLOB, "immutable base blob mismatch"
_spec = importlib.util.spec_from_file_location("hiergoal_budget_base", BASE_PATH)
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

canonical, digest, dump = base.canonical, base.digest, base.dump
ARMS = ("S", "D", "A", "B")
MODELS = ("gpt-6-luna", "gpt-6-sol")
COUNTS = {"tight": 128, "zero_slack": 64}
SECONDARY_PER_REGIME = 16
PUBLIC_SEED = 202612071601
HIDDEN_SEED = 202612071603
ORDER_SEED = 202612071607
MAX_OUTPUT = 4096
WORKERS = 8
MAX_DURATION_SECONDS = 7200
EXCLUSIONS_DIGEST = "e732e89b07a00b818b8822f588ab0c393bff09e81f701215b6d6783acf963dd0"
MAX_REQUESTS = 6848  # Conservative count: zero-slack tasks have at most seven calls.
BUDGET_NANO_USD = 12_500_000_000
# One token at $1 per million is 1000 nano-USD. Input guard includes 1.25x cache-write rate.
RATES = {"gpt-6-luna": {"input": 100, "guard_input": 125, "output": 500},
         "gpt-6-sol": {"input": 2000, "guard_input": 2500, "output": 10000}}
CI_TAIL = 0.0125
MIN_GAIN = 0.05
MAX_BAD_RATE = 0.05
MANIFEST = {
    "version": "budget-aware-gate-v0.1", "base_blob": BASE_BLOB,
    "arms": ARMS, "models_in_order": MODELS, "reasoning": "low", "service_tier": "default",
    "max_output_tokens": MAX_OUTPUT, "workers": WORKERS, "retries": 0,
    "public_seed": PUBLIC_SEED, "hidden_seed": HIDDEN_SEED, "order_seed": ORDER_SEED,
    "exclusions_sha256": EXCLUSIONS_DIGEST,
    "counts_luna": COUNTS, "counts_sol": {k: SECONDARY_PER_REGIME for k in COUNTS},
    "secondary_selection": "first 16 accepted public cases within each regime, fixed before execution; same cases, different model",
    "regimes": {"tight": "8 calls and 8 ticks", "zero_slack": "5 + selected inspection count calls and ticks"},
    "public_sampling": "unique binary-profile five-job three-pool tables; every public world feasible; fixed no-inspection value <=24/32; minimum sufficient inspection subset has size 1 or 2; exact original selector tie-break",
    "hidden_prior": "independent uniform binary profiles; drawn only after public acceptance",
    "controller": {
        "S": "fixed selected-inspection advice only",
        "D": "same fixed advice plus reject premature allocate proposals",
        "A": "budget-responsive advice, no rejections",
        "B": "same budget-responsive advice plus rejection while stage remains active",
        "relax_trigger": "only a valid allocate proposal for an unallocated job with unmet selected inspections; waive permanently if remaining_calls - 1 < unallocated_count + unmet_selected_count OR remaining_ticks < that sum",
        "relax_effect": "append identical public budget feedback in A/B, execute this proposed action, remove stage advice and gate on subsequent requests",
        "scope": "necessary ideal-operation lower bound; not a sufficient root-reachability certificate; no hidden truth access",
    },
    "endpoint": base.ENDPOINT, "max_requests": MAX_REQUESTS,
    "max_duration_seconds": MAX_DURATION_SECONDS,
    "budget_nano_usd": BUDGET_NANO_USD, "rates_nano_usd_per_token": RATES,
    "input_reservation": "UTF-8 byte count of canonical request plus 2048 tokens; observed usage must fit bound",
    "budget_policy": "reserve input guard plus maximum output before admitting request; include concurrent reservations; errors and unknown usage retain entire reservation; standard estimates are not account invoices",
    "budget_assumptions": "reservation bounds are checked against returned integer usage; a breach is charged at its observed usage, explicitly flagged and stops the run; any reservation or conservative-cap breach forces the scientific decision to UNCERTAIN",
    "analysis": {
        "primary": "gpt-6-luna/tight/B-D", "min_observed_gain": MIN_GAIN,
        "one_sided_exact_p_max": 0.05,
        "pass_interpretation": "evidence of a positive paired difference plus observed gain >=5 percentage points; not a 95% lower bound of five points on the population effect",
        "interval": "individual conservative 95% interval: four Clopper-Pearson marginal tails at 0.0125, win proportion minus loss proportion",
        "pass": "all primary slots terminal, quality gate, observed gain >=0.05 and one-sided exact discordance p <=0.05",
        "fail": "all primary slots terminal, quality gate, primary interval upper bound <0.05",
        "otherwise": "UNCERTAIN",
        "quality_gate": "within primary stratum, each arm noncompleted and parse-invalid response proportions each <=0.05",
        "secondary": "B-A, A-S, D-S, B-S; all zero-slack and Sol contrasts descriptive; intervals individually 95%, not a simultaneous family",
        "stop": "fixed slots; no outcome-based extension, retries or replacements; global API/budget/wall-time stop retains UNCERTAIN and NOT_RUN",
        "unit": "paired independently generated public task and hidden draw; no pooling models or regimes",
    },
    "measurement_conditions": {"provider_hardware_clock_batch": "unobserved", "client": "GitHub Ubuntu runner, Python standard library, at most eight concurrent requests; one request per API operation"},
}


def public_key(c):
    return digest([c["profiles"], c["capacities"]])


def make_cases():
    rng, hrng = random.Random(PUBLIC_SEED), random.Random(HIDDEN_SEED)
    cases, seen = [], set()
    for candidate in range(50000):
        p = [[[rng.randint(1, 6) for _ in base.POOLS] for _ in range(2)] for _ in base.JOBS]
        caps = [rng.randint(4, 7) for _ in base.POOLS]
        key = digest([p, caps])
        if key in seen:
            continue
        seen.add(key)
        masks = base.feasible(p, caps)
        if masks is None:
            continue
        vals = base.values(masks)
        minimum = min(s.bit_count() for s, value in vals.items() if value == base.W)
        if vals[0] > 24 or minimum not in (1, 2):
            continue
        selected = base.selector(vals, {"calls": 8, "ticks": 8})
        assert vals[selected] == base.W
        regime = "tight" if len(cases) < COUNTS["tight"] else "zero_slack"
        index = len(cases) if regime == "tight" else len(cases) - COUNTS["tight"]
        budget = 8 if regime == "tight" else base.N + selected.bit_count()
        assert base.selector(vals, {"calls": budget, "ticks": budget}) == selected
        cases.append({"id": f"budget-{regime}-{index:03}", "regime": regime, "index": index,
                      "candidate": candidate, "profiles": p, "capacities": caps,
                      "truth": [hrng.randrange(2) for _ in base.JOBS],
                      "calls": budget, "ticks": budget, "selected": base.names(selected),
                      "selected_mask": selected, "v0_count": vals[0],
                      "vselected_count": vals[selected], "vall_count": vals[31],
                      "value_counts": [vals[i] for i in range(32)]})
        if len(cases) == sum(COUNTS.values()):
            break
    assert len(cases) == sum(COUNTS.values()), len(cases)
    return cases


def make_slots(cases):
    rng, slots = random.Random(ORDER_SEED), []
    for model in MODELS:
        blocks = [c for c in cases if model == MODELS[0] or c["index"] < SECONDARY_PER_REGIME]
        rng.shuffle(blocks)
        for c in blocks:
            arms = list(ARMS)
            rng.shuffle(arms)
            slots.extend({"case": c["id"], "model": model, "arm": arm} for arm in arms)
    return slots


def slot_label(slot):
    return slot["model"] + "/" + slot["case"] + "/" + slot["arm"]


def initial_state(c):
    s = base.state(c)
    s.update({"waived": False, "waivers": []})
    return s


def controller_decision(c, s, arm, action):
    """This function reads no hidden profile. Lower bound is necessary, not sufficient."""
    missing = [j for j in c["selected"] if j not in s["known"]]
    unallocated = base.N - len(s["allocations"])
    valid_allocate = False
    if action in base.ACTIONS:
        parts = action.split(":")
        valid_allocate = parts[0] == "allocate" and parts[1] not in s["allocations"]
    eligible = arm in ("A", "B") and not s["waived"] and valid_allocate and bool(missing)
    lower_bound = unallocated + len(missing)
    waive = bool(eligible and (s["calls"] - 1 < lower_bound or s["ticks"] < lower_bound))
    return {"eligible": bool(eligible), "waive": waive, "unallocated_count": unallocated,
            "unmet_selected": missing, "ideal_operation_lower_bound": lower_bound,
            "calls_after_rejection": s["calls"] - 1, "remaining_ticks": s["ticks"]}


def request(c, s, arm, model):
    advice = [] if arm in ("A", "B") and s["waived"] else c["selected"]
    body = base.request(c, s, advice)
    body.update({"model": model, "service_tier": "default", "max_output_tokens": MAX_OUTPUT})
    return body


def advance(c, s, arm, action):
    control = controller_decision(c, s, arm, action)
    if control["waive"]:
        s["waived"] = True
        s["waivers"].append(copy.deepcopy(control))
        s["history"].append(
            "Budget adaptation: the selected inspection intermediate target is permanently waived. "
            f"Rejecting this proposal leaves {control['calls_after_rejection']} calls and {s['ticks']} ticks, "
            f"while even ideal remaining inspections plus allocations require {control['ideal_operation_lower_bound']} operations. "
            "This proposal is allowed. Pursue the immutable root with the remaining resources; inspection is optional. "
            "This lower bound does not guarantee a feasible allocation or root success."
        )
    gate = c["selected"] if arm == "D" or (arm == "B" and not s["waived"]) else []
    outcome = base.advance(c, s, c["selected"], gate, action)
    return outcome, control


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
    return (0.0 if k == 0 else inverse(k - 1, 1 - CI_TAIL),
            1.0 if k == n else inverse(k, CI_TAIL))


def contrast(w, loss, tie, unknown):
    out = {"win": w, "loss": loss, "tie": tie, "unknown": unknown}
    n = w + loss + tie
    if unknown or not n:
        out["status"] = "UNCERTAIN"
        return out
    d = w + loss
    p = sum(math.comb(d, i) for i in range(w, d + 1)) / 2 ** d
    lw, uw = cp(w, n)
    ll, ul = cp(loss, n)
    out.update({"gain": (w - loss) / n, "one_sided_exact_p": p,
                "individual_conservative_95_interval": [lw - ul, uw - ll]})
    return out


def offline_checks(cases, slots):
    exclusions = json.loads(Path(__file__).resolve().with_name("exclusions.json").read_text())
    assert digest(exclusions) == EXCLUSIONS_DIGEST, "public exclusions hash mismatch"
    excluded = set(exclusions["public_table_sha256"])
    assert len(excluded) == 88
    assert not ({public_key(c) for c in cases} & excluded)
    old = base.make_cases()
    assert {public_key(c) for c in old} <= excluded
    assert not ({public_key(c) for c in cases} & {public_key(c) for c in old})
    assert len({public_key(c) for c in cases}) == len(cases)
    assert len(slots) == 896
    assert len({slot_label(s) for s in slots}) == len(slots)
    assert sum(c["calls"] for slot in slots for c in cases if c["id"] == slot["case"]) <= MAX_REQUESTS
    assert contrast(6, 0, 122, 0)["one_sided_exact_p"] == 1 / 64
    assert abs(cp(0, 128)[1] - (1 - CI_TAIL ** (1 / 128))) < 1e-12
    crosschecks = initial_equal = invariants = witnesses = 0
    for c in cases:
        if c["index"] < 8:
            for mask in (0, c["selected_mask"], 31):
                assert base.independent_value(c, mask) == c["value_counts"][mask]
                crosschecks += 1
        bodies = [request(c, initial_state(c), arm, MODELS[0]) for arm in ARMS]
        assert all(body == bodies[0] for body in bodies)
        initial_equal += 1
        for arm in ARMS:
            s = initial_state(c)
            assignment = base.oracle_assignment(c)
            for job in c["selected"]:
                outcome, _ = advance(c, s, arm, "inspect:" + job)
                assert outcome == "inspect"
            for job, route in zip(base.JOBS, assignment):
                outcome, _ = advance(c, s, arm, "allocate:" + job + ":" + base.POOLS[route])
                assert outcome == "allocate"
            assert s["root"] and not s["waived"]
            witnesses += 1
        # Public-only controller and prompt are invariant when replacing inaccessible truth.
        s = initial_state(c)
        s["calls"] = base.N + len(c["selected"])
        expected = controller_decision(c, s, "B", "allocate:J1:A")
        assert expected["waive"]
        for truth in base.SCEN:
            altered = dict(c, truth=list(truth))
            assert controller_decision(altered, s, "B", "allocate:J1:A") == expected
            assert request(altered, s, "B", MODELS[0]) == request(c, s, "B", MODELS[0])
            invariants += 1
        if c["regime"] == "zero_slack":
            # Exhaust all inspection-prefix subsets and all possible immediate actions.
            # Other extraneous actions can only decrease available slack.
            selected = c["selected"]
            for mask in range(1 << len(selected)):
                start = initial_state(c)
                for i, job in enumerate(selected):
                    if mask >> i & 1:
                        advance(c, start, "A", "inspect:" + job)
                for action in sorted(base.ACTIONS):
                    sa, sb = copy.deepcopy(start), copy.deepcopy(start)
                    oa, ca = advance(c, sa, "A", action)
                    ob, cb = advance(c, sb, "B", action)
                    assert (oa, ca, sa) == (ob, cb, sb)
                    assert sb["blocks"] == 0
    return {"prior_64_public_overlap": 0, "all_prior_88_public_overlap": 0,
            "public_value_crosschecks": crosschecks,
            "initial_four_arm_equalities": initial_equal, "hidden_truth_invariance_checks": invariants,
            "root_witnesses": witnesses, "zero_slack_initial_prefix_kernels": "PASS"}


def prepare(out):
    started = time.monotonic()
    cases = make_cases()
    slots = make_slots(cases)
    checks = offline_checks(cases, slots)
    out.mkdir(parents=True, exist_ok=False)
    dump(out / "manifest.json", MANIFEST)
    dump(out / "cases.json", cases)
    dump(out / "slots.json", slots)
    lookup = {c["id"]: c for c in cases}
    prep = {"apparatus": "PASS", "manifest_sha256": digest(MANIFEST),
            "cases_sha256": digest(cases), "slots_sha256": digest(slots),
            "assigned": len(slots), "max_requests": MAX_REQUESTS,
            "exact_request_cap": sum(lookup[s["case"]]["calls"] for s in slots),
            "checks": checks, "preparation_seconds": time.monotonic() - started,
            "python_version": platform.python_version()}
    dump(out / "preparation.json", prep)
    print("PREPARATION " + canonical(prep), flush=True)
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


def records(out):
    return [json.loads(p.read_text()) for p in sorted((out / "requests").glob("*.json"))]


def summarize(cases, slots, trials, recs, budget):
    good = [r for r in recs if "response" in r and "error" not in r]
    byid = {r["response"]["id"]: r for r in good}
    summary = {"actual_attempts": len(recs), "valid_responses": len(good),
               "completed_responses": sum(r["response"].get("status") == "completed" for r in good),
               "statuses": dict(Counter(t["status"] for t in trials)),
               "usage": {k: sum(r["response"]["usage"].get(k, 0) for r in good) for k in ("input_tokens", "output_tokens", "total_tokens")},
               "response_models": dict(Counter(r["response"]["model"] for r in good)),
               "response_tiers": dict(Counter(str(r["response"].get("service_tier")) for r in good)),
               "manifest_sha256": digest(MANIFEST), "cases_sha256": digest(cases), "slots_sha256": digest(slots),
               "budget": budget, "results": {}, "paired": {}}
    case_lookup = {c["id"]: c for c in cases}
    for model in MODELS:
        summary["results"][model], summary["paired"][model] = {}, {}
        for regime in COUNTS:
            cohort = [t for t in trials if t["model"] == model and t["regime"] == regime]
            expected = COUNTS[regime] if model == MODELS[0] else SECONDARY_PER_REGIME
            arms = summary["results"][model][regime] = {}
            for arm in ARMS:
                tt = [t for t in cohort if t["arm"] == arm]
                rr = [byid[e["id"]]["response"] for t in tt for e in t["events"]]
                tokens = [sum(byid[e["id"]]["response"]["usage"]["total_tokens"] for e in t["events"]) for t in tt]
                calls = [len(t["events"]) for t in tt]
                noncompleted = sum(r.get("status") != "completed" for r in rr)
                invalid = sum(base.parse(r) is None for r in rr)
                arms[arm] = {"assigned": expected, "statuses": dict(Counter(t["status"] for t in tt)),
                             "responses": len(rr), "calls": sum(calls), "tokens": sum(tokens),
                             "noncompleted": noncompleted, "parse_invalid": invalid,
                             "noncompleted_rate": noncompleted / len(rr) if rr else None,
                             "parse_invalid_rate": invalid / len(rr) if rr else None,
                             "gate_blocks": sum(t["final"]["blocks"] for t in tt),
                             "waived_trials": sum(t["final"]["waived"] for t in tt),
                             "failed_allocations": sum(t["final"]["failed_allocations"] for t in tt),
                             "releases": sum(t["final"]["releases"] for t in tt),
                             "invalid_actions": sum(t["final"]["invalid"] for t in tt),
                             "stage_first": sum(t["final"]["first_allocate_stage_complete"] is True for t in tt),
                             "ticks_used": sum(case_lookup[t["case"]]["ticks"] - t["final"]["ticks"] for t in tt),
                             "median_trial_tokens": statistics.median(tokens) if tokens else None,
                             "median_trial_calls": statistics.median(calls) if calls else None,
                             "failure_reasons": dict(Counter(t["reason"] for t in tt if t["status"] == "FAIL"))}
            lookup = {(t["case"], t["arm"]): t["status"] for t in cohort}
            case_ids = sorted({t["case"] for t in cohort})
            paired = summary["paired"][model][regime] = {}
            for a, b in (("B", "D"), ("B", "A"), ("A", "S"), ("D", "S"), ("B", "S")):
                w = loss = tie = unknown = 0
                for cid in case_ids:
                    x, y = lookup[cid, a], lookup[cid, b]
                    if x not in ("PASS", "FAIL") or y not in ("PASS", "FAIL"):
                        unknown += 1
                    elif x == y:
                        tie += 1
                    elif x == "PASS":
                        w += 1
                    else:
                        loss += 1
                paired[a + "-" + b] = contrast(w, loss, tie, unknown)
    primary_arms = summary["results"][MODELS[0]]["tight"]
    primary = summary["paired"][MODELS[0]]["tight"]["B-D"]
    complete = all(a["statuses"].get("PASS", 0) + a["statuses"].get("FAIL", 0) == COUNTS["tight"] for a in primary_arms.values())
    quality = all(a["noncompleted_rate"] is not None and a["noncompleted_rate"] <= MAX_BAD_RATE and a["parse_invalid_rate"] <= MAX_BAD_RATE for a in primary_arms.values())
    result = "UNCERTAIN"
    budget_valid = budget.get("budget_assumptions_valid") is True
    if complete and quality and budget_valid:
        if primary["gain"] >= MIN_GAIN and primary["one_sided_exact_p"] <= 0.05:
            result = "PASS"
        elif primary["individual_conservative_95_interval"][1] < MIN_GAIN:
            result = "FAIL"
    summary["confirmatory"] = {"decision": result, "primary": "gpt-6-luna/tight/B-D", "complete": complete,
                               "quality_gate": quality, "budget_assumptions_valid": budget_valid,
                               "min_gain": MIN_GAIN, "contrast": primary,
                               "scope": "this generator and fixed model only; FAIL rejects the practical five-point target, not all benefits"}
    return summary


def run_trial(c, slot, client):
    s, events = initial_state(c), []
    status, reason = "NOT_RUN", "global_stop"
    while s["calls"] and s["stop"] is None and not client.fatal.is_set():
        resp = client.call(request(c, s, slot["arm"], slot["model"]), slot_label(slot))
        if resp is None:
            status, reason = "UNCERTAIN", client.stop_reason or "api_or_global_stop"
            break
        action = base.parse(resp)
        outcome, control = advance(c, s, slot["arm"], action)
        events.append({"id": resp["id"], "action": action, "controller": control,
                       "outcome": outcome, "state": copy.deepcopy(s)})
        status = "PASS" if s["root"] else "FAIL"
        reason = s["stop"] or "call_limit"
    if status == "FAIL" and s["calls"] and s["stop"] is None:
        status, reason = "UNCERTAIN", client.stop_reason or "global_stop"
    return {**slot, "regime": c["regime"], "status": status, "reason": reason,
            "initial_ticks": c["ticks"], "events": events, "final": s}


def live(out, expected_manifest, expected_cases, expected_slots):
    if expected_manifest != digest(MANIFEST):
        raise SystemExit("manifest mismatch")
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("missing API key")
    cases, slots, prep = prepare(out)
    if expected_cases != prep["cases_sha256"] or expected_slots != prep["slots_sha256"]:
        raise SystemExit("case or slot hash mismatch")
    (out / "requests").mkdir()
    (out / "trial_parts").mkdir()
    client = Client(out)
    bycase = {c["id"]: c for c in cases}
    completed, progress_lock = {}, threading.RLock()

    def execute(slot):
        trial = run_trial(bycase[slot["case"]], slot, client)
        label = slot_label(slot)
        dump(out / "trial_parts" / (label.replace("/", "__") + ".json"), trial)
        with progress_lock:
            completed[label] = trial
            progress = {"finished_slots": len(completed), "assigned_slots": len(slots),
                        "statuses": dict(Counter(t["status"] for t in completed.values())),
                        "finished_blocks": sum(all(slot_label({"model": model, "case": cid, "arm": a}) in completed for a in ARMS)
                            for model, cid in {(t["model"], t["case"]) for t in completed.values()}),
                        "budget": client.ledger()}
            dump(out / "progress.json", progress)
            if len(completed) % 16 == 0:
                print("PROGRESS " + canonical(progress), flush=True)
        return trial

    # First entire frozen trial is a serial canary; no extra request.
    execute(slots[0])
    luna_slots = [s for s in slots[1:] if s["model"] == MODELS[0]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as executor:
        list(executor.map(execute, luna_slots))
    luna_complete = all(t["status"] in ("PASS", "FAIL") for t in completed.values())
    if not luna_complete:
        client.stop("incomplete_luna_cohort")
    # Model transfer is fixed and unconditional on outcomes, but requires completed Luna execution.
    sol_slots = [s for s in slots if s["model"] == MODELS[1]]
    if sol_slots:
        execute(sol_slots[0])
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as executor:
            list(executor.map(execute, sol_slots[1:]))
    trials = [completed[slot_label(s)] for s in slots]
    dump(out / "trials.json", trials)
    budget = client.ledger()
    dump(out / "budget.json", budget)
    summary = summarize(cases, slots, trials, records(out), budget)
    dump(out / "summary.json", summary)
    audit(out)
    print("LIVE_SUMMARY " + canonical(summary), flush=True)
    if client.fatal.is_set():
        raise SystemExit("bounded run stopped; evidence retained")


def audit(out):
    cases = json.loads((out / "cases.json").read_text())
    slots = json.loads((out / "slots.json").read_text())
    prep = json.loads((out / "preparation.json").read_text())
    assert digest(json.loads((out / "manifest.json").read_text())) == digest(MANIFEST)
    assert digest(cases) == prep["cases_sha256"] and digest(slots) == prep["slots_sha256"]
    assert make_slots(cases) == slots
    recs = records(out)
    assert len(recs) <= MAX_REQUESTS and [r["number"] for r in recs] == list(range(1, len(recs) + 1))
    bycase = {c["id"]: c for c in cases}
    full = (out / "trials.json").exists()
    if full:
        trials = json.loads((out / "trials.json").read_text())
        assert [slot_label(t) for t in trials] == [slot_label(s) for s in slots]
    else:
        trials = [json.loads(p.read_text()) for p in sorted((out / "trial_parts").glob("*.json"))]
        assert len({slot_label(t) for t in trials}) == len(trials)
    good = [r for r in recs if "response" in r and "error" not in r]
    ids = {r["response"]["id"]: r for r in good}
    assert len(ids) == len(good)
    used, initial = set(), {}
    for trial in trials:
        c, arm, model = bycase[trial["case"]], trial["arm"], trial["model"]
        assert trial["regime"] == c["regime"]
        s = initial_state(c)
        for i, event in enumerate(trial["events"]):
            rec = ids[event["id"]]
            assert event["id"] not in used
            used.add(event["id"])
            assert rec["slot"] == slot_label(trial)
            assert rec["request"] == request(c, s, arm, model)
            if i == 0:
                initial[model, c["id"], arm] = rec["request"]
            assert base.parse(rec["response"]) == event["action"]
            outcome, control = advance(c, s, arm, event["action"])
            assert (outcome, control, s) == (event["outcome"], event["controller"], event["state"])
        assert s == trial["final"]
        assert (trial["status"] == "PASS") == s["root"]
        if trial["status"] == "FAIL":
            assert s["calls"] == 0 or s["stop"] == "tick_limit"
        if trial["status"] == "NOT_RUN":
            assert not trial["events"]
        loads = dict.fromkeys(base.POOLS, 0)
        for job, allocation in s["allocations"].items():
            j, r = base.JOBS.index(job), base.POOLS.index(allocation["pool"])
            amount = c["profiles"][j][c["truth"][j]][r]
            assert allocation["cost"] == amount
            loads[allocation["pool"]] += amount
        assert all(s["remaining"][pool] == c["capacities"][i] - loads[pool] >= 0 for i, pool in enumerate(base.POOLS))
        assert s["root"] == (len(s["allocations"]) == base.N)
        assert len(s["waivers"]) == int(s["waived"])
        if c["regime"] == "zero_slack" and arm == "B":
            assert s["blocks"] == 0
    if full:
        assert used == set(ids)
    equalities = 0
    for model, case in {(model, case) for model, case, arm in initial}:
        present = [initial[model, case, arm] for arm in ARMS if (model, case, arm) in initial]
        assert all(x == present[0] for x in present)
        if len(present) == len(ARMS):
            equalities += 1
    for rec in recs:
        rates = RATES[rec["request"]["model"]]
        bound = len(canonical(rec["request"]).encode()) + 2048
        reserve = bound * rates["guard_input"] + MAX_OUTPUT * rates["output"]
        assert rec["input_token_reservation"] == bound and rec["reserved_nano_usd"] == reserve
        if rec.get("charge_known"):
            usage = rec["response"]["usage"]
            breach = usage["input_tokens"] > bound or usage["output_tokens"] > MAX_OUTPUT
            assert rec["reservation_breach"] == breach
            if breach:
                assert rec["error"]["code"] == "usage_exceeded_reservation"
            assert rec["settled_conservative_nano_usd"] == usage["input_tokens"] * rates["guard_input"] + usage["output_tokens"] * rates["output"]
            assert rec["standard_usage_estimate_nano_usd"] == usage["input_tokens"] * rates["input"] + usage["output_tokens"] * rates["output"]
    budget = json.loads((out / "budget.json").read_text()) if (out / "budget.json").exists() else None
    if full:
        assert budget["pending_reservations_nano_usd"] == 0
        assert budget["conservative_committed_nano_usd"] == sum(r["settled_conservative_nano_usd"] for r in recs)
        assert budget["reservation_breach_count"] == sum(r["reservation_breach"] for r in recs)
        assert budget["conservative_limit_violation_observed"] == any(r["limit_exceeded_after_settlement"] for r in recs)
        assert budget["budget_assumptions_valid"] == (budget["reservation_breach_count"] == 0 and not budget["conservative_limit_violation_observed"])
        if budget["conservative_committed_nano_usd"] > BUDGET_NANO_USD:
            assert budget["conservative_limit_violation_observed"] and not budget["budget_assumptions_valid"]
        assert budget["standard_usage_estimate_nano_usd"] == sum(r.get("standard_usage_estimate_nano_usd", 0) for r in recs)
        assert summarize(cases, slots, trials, recs, budget) == json.loads((out / "summary.json").read_text())
    result = {"replay": "PASS", "complete_inventory": full, "requests": len(recs),
              "valid_responses": len(good), "terminal_checks": len(trials),
              "identical_initial_four_arm_sets": equalities,
              "note": "internal consistency replay, not third-party or model-performance certification"}
    dump(out / "audit.json", result)
    print("BUDGET_REPLAY " + canonical(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "live", "audit"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-manifest")
    parser.add_argument("--expected-cases")
    parser.add_argument("--expected-slots")
    parser.add_argument("--approve-paid-api", action="store_true")
    args = parser.parse_args()
    if args.mode == "prepare":
        prepare(args.output)
    elif args.mode == "audit":
        audit(args.output)
    elif args.approve_paid_api:
        live(args.output, args.expected_manifest, args.expected_cases, args.expected_slots)
    else:
        raise SystemExit("explicit paid approval required")

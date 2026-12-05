"""Prospective paired binary analysis for the fixed replication.

No dependencies, credentials, API calls, or sampling during analysis.

Statistical model: independent draws of an allocation task (including its IID
stable/change assignment), its shared plan, and its model responses. Outcomes
within a task are paired. Inference is conditional on this generator, prompt,
model and execution policy; it is not inference over all real-world tasks.

Exact conservative paired risk-difference interval:
Let n be independent task blocks, w scoped-only successes, l comparator-only
successes, m=w+l. All are dimensionless integer counts. Let q=P(discordance),
theta=P(scoped-only | discordance), both dimensionless probabilities in [0,1].
The dimensionless risk difference is delta=q*(2*theta-1), in [-1,1].
Then m is Binomial(n,q), and conditional on m, w is Binomial(m,theta).
For a per-comparison error alpha, build Clopper-Pearson intervals for q and
theta each with error alpha/2. Each interval misses its parameter with
probability at most alpha/2; the conditional bound for theta also holds after
averaging over m. By the union bound both parameters lie in the rectangle
with probability at least 1-alpha. Taking the minimum and maximum of the
four corner values q*(2*theta-1) therefore covers delta with that probability.
No independence between the two interval events is assumed. For m=0 use
theta in [0,1]. With per-comparison alpha=.025, the two preassigned intervals
jointly cover their risk differences with probability at least .95, again by
the union bound even though both comparisons share the scoped outcome.

PASS means both exact one-sided McNemar tests reject equality at .025 and
both observed differences are >=.15. This supports positive effects with
observed practical size; it does NOT prove true effects >=.15. A separate
lower-bound flag states whether that stronger threshold is supported.
FAIL means at least one conservative upper bound is below .15. Otherwise
the practical conclusion is UNCERTAIN. Nonsignificance is never equivalence.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import math
from statistics import median

ARMS = ("F", "full_off", "scoped_off")
COMPARISONS = (("scoped_off", "full_off"), ("scoped_off", "F"))
PER_COMPARISON_ALPHA = 0.025
PRACTICAL_DIFFERENCE = 0.15
FINAL = frozenset(("PASS", "FAIL"))


@lru_cache(maxsize=None)
def _log_choose(n, k):
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def _probability(n, k, p):
    if not 0 <= k <= n:
        return 0.0
    if p == 0:
        return float(k == 0)
    if p == 1:
        return float(k == n)
    return math.exp(_log_choose(n, k) + k * math.log(p) + (n - k) * math.log1p(-p))


def binomial_ge(n, k, p):
    """Probability of at least k successes in n Bernoulli(p) draws."""
    if type(n) is not int or n < 0 or type(k) is not int or not 0 <= p <= 1:
        raise ValueError("Invalid binomial parameters")
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return min(1.0, max(0.0, math.fsum(_probability(n, j, p) for j in range(k, n + 1))))


def binomial_le(n, k, p):
    if type(n) is not int or n < 0 or type(k) is not int or not 0 <= p <= 1:
        raise ValueError("Invalid binomial parameters")
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return min(1.0, max(0.0, math.fsum(_probability(n, j, p) for j in range(k + 1))))


@lru_cache(maxsize=None)
def clopper_pearson(successes, n, confidence=0.9875):
    """Equal-tailed binomial interval, inverted numerically with 70 bisections."""
    if type(n) is not int or type(successes) is not int or not 0 <= successes <= n:
        raise ValueError("Invalid integer binomial counts")
    if not 0 < confidence < 1:
        raise ValueError("Invalid confidence level")
    if n == 0:
        return (0.0, 1.0)
    tail = (1 - confidence) / 2
    if successes == 0:
        lower = 0.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(70):
            mid = (lo + hi) / 2
            if binomial_ge(n, successes, mid) < tail:
                lo = mid
            else:
                hi = mid
        lower = lo
    if successes == n:
        upper = 1.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(70):
            mid = (lo + hi) / 2
            if binomial_le(n, successes, mid) > tail:
                lo = mid
            else:
                hi = mid
        upper = hi
    return (lower, upper)


def paired_interval(wins, losses, n, alpha=PER_COMPARISON_ALPHA):
    if any(type(x) is not int for x in (wins, losses, n)) or min(wins, losses, n) < 0 or wins + losses > n:
        raise ValueError("Invalid paired counts")
    if not 0 < alpha < 1:
        raise ValueError("Invalid error level")
    if n == 0:
        return {"lower": -1.0, "upper": 1.0, "discordance_interval": [0.0, 1.0],
                "conditional_win_interval": [0.0, 1.0], "confidence_at_least": 1 - alpha}
    m = wins + losses
    qi = clopper_pearson(m, n, 1 - alpha / 2)
    ti = clopper_pearson(wins, m, 1 - alpha / 2)
    corners = [q * (2 * t - 1) for q in qi for t in ti]
    return {"lower": min(corners), "upper": max(corners), "discordance_interval": list(qi),
            "conditional_win_interval": list(ti), "confidence_at_least": 1 - alpha,
            "method": "Exact conservative CP rectangle for discordance probability and conditional win probability"}


def exact_mcnemar_greater(wins, losses):
    if any(type(x) is not int or x < 0 for x in (wins, losses)):
        raise ValueError("Invalid discordant counts")
    return binomial_ge(wins + losses, wins, .5) if wins + losses else 1.0


def _resources(rows):
    result = {}
    for key in ("calls", "tokens", "ticks"):
        values = [r[key] for r in rows if key in r]
        result[key] = None if not values else {"sum": sum(values), "median": median(values),
                                              "min": min(values), "max": max(values)}
    return result


def domain_analysis(rows, domain, expected_n, inferential):
    selected = [r for r in rows if r.get("domain") == domain]
    table = {}
    for row in selected:
        key = (row["case"], row["arm"])
        if row["arm"] not in ARMS or key in table:
            raise ValueError("Unknown arm or duplicate assigned row")
        table[key] = row
    cases = sorted({row["case"] for row in selected})
    assignment_complete = len(cases) == expected_n and all((case, arm) in table for case in cases for arm in ARMS)
    outcome_complete = assignment_complete and all(r["status"] in FINAL for r in selected)
    by_arm = {}
    for arm in ARMS:
        assigned = [r for r in selected if r["arm"] == arm]
        by_arm[arm] = {"assigned": len(assigned), "outcomes": dict(Counter(r["status"] for r in assigned)),
                       "all_assigned_resources": _resources(assigned)}
    pairs = {}
    for left, right in COMPARISONS:
        wins, losses, ties, missing = 0, 0, 0, 0
        records = []
        for case in cases:
            a, b = table.get((case, left)), table.get((case, right))
            valid = a is not None and b is not None and a["status"] in FINAL and b["status"] in FINAL
            decision = "unknown" if not valid else "tie" if a["status"] == b["status"] else "win" if a["status"] == "PASS" else "loss"
            wins += decision == "win"
            losses += decision == "loss"
            ties += decision == "tie"
            missing += decision == "unknown"
            records.append({"case": case, "left": None if a is None else a["status"],
                            "right": None if b is None else b["status"], "decision": decision})
        n = wins + losses + ties
        stats = {"left": left, "right": right, "wins": wins, "losses": losses, "ties": ties,
                 "unresolved_pairs": missing, "observed_complete_pairs": n,
                 "assigned_expected_pairs": expected_n, "paired_rows": records,
                 "observed_complete_pair_difference": None if n == 0 else (wins - losses) / n,
                 "risk_difference": None, "risk_difference_interval": None, "one_sided_exact_p": None,
                 "decision": "DESCRIPTIVE_ONLY" if not inferential else "UNCERTAIN"}
        if inferential and outcome_complete:
            difference = (wins - losses) / expected_n
            interval = paired_interval(wins, losses, expected_n)
            p = exact_mcnemar_greater(wins, losses)
            positive_practical_observation = p <= PER_COMPARISON_ALPHA and difference >= PRACTICAL_DIFFERENCE
            practical_excluded = interval["upper"] < PRACTICAL_DIFFERENCE
            stats.update(risk_difference=difference, risk_difference_interval=interval, one_sided_exact_p=p,
                         positive_effect_test_pass=p <= PER_COMPARISON_ALPHA,
                         observed_difference_at_least_15pp=difference >= PRACTICAL_DIFFERENCE,
                         true_difference_at_least_15pp_supported=interval["lower"] >= PRACTICAL_DIFFERENCE,
                         practical_threshold_excluded=practical_excluded,
                         decision="PASS" if positive_practical_observation else "FAIL" if practical_excluded else "UNCERTAIN")
        pairs[left + "-" + right] = stats
    decision = "DESCRIPTIVE_ONLY"
    if inferential:
        decisions = [value["decision"] for value in pairs.values()]
        decision = "UNCERTAIN" if not outcome_complete else "PASS" if all(d == "PASS" for d in decisions) else "FAIL" if "FAIL" in decisions else "UNCERTAIN"
    conditions = {}
    for condition in sorted({r.get("condition", "unspecified") for r in selected}):
        part = [r for r in selected if r.get("condition", "unspecified") == condition]
        conditions[condition] = {arm: dict(Counter(r["status"] for r in part if r["arm"] == arm)) for arm in ARMS}
    return {"domain": domain, "expected_task_blocks": expected_n, "assigned_task_blocks": len(cases),
            "assignment_complete": assignment_complete, "outcome_complete": outcome_complete,
            "decision": decision, "arms": by_arm, "comparisons": pairs, "condition_descriptive": conditions}


def analyze(rows, *, schedule_completed=True, primary_n=128, artifact_n=32):
    if type(rows) is not list or any(not isinstance(r, dict) for r in rows):
        raise ValueError("Assigned rows required")
    if any(r.get("domain") not in ("allocation", "artifact") for r in rows):
        raise ValueError("Unknown domain")
    primary = domain_analysis(rows, "allocation", primary_n, True)
    secondary = domain_analysis(rows, "artifact", artifact_n, False)
    decision = primary["decision"] if schedule_completed else "UNCERTAIN"
    return {"schema": "hiergoal.replication.analysis.v1", "primary_decision": decision,
            "schedule_completed": bool(schedule_completed), "primary": primary,
            "artifact_descriptive": secondary,
            "primary_comparisons": list(primary["comparisons"]),
            "per_comparison_alpha": PER_COMPARISON_ALPHA, "familywise_alpha_bound": .05,
            "practical_observed_difference_threshold": PRACTICAL_DIFFERENCE,
            "pass_meaning": "Both comparisons reject equal success probabilities and show an observed gain of at least 15 percentage points. This is not proof that both true gains exceed 15 points.",
            "fail_meaning": "At least one exact conservative simultaneous upper bound is below the 15-point practical threshold. Nonsignificance alone is not FAIL or equivalence.",
            "uncertain_meaning": "Incomplete execution or remaining uncertainty under the frozen decision rule; never extended based on outcomes.",
            "confidence_method": "Trinomial factorization, two exact CP intervals per comparison with union bounds; conservative, not a normal approximation.",
            "assumptions": ["Independent generator/task and model-sampling blocks; paired arms within each block",
                "Allocation stable/change condition sampled IID before any responses, not selected from outcomes",
                "Inference concerns this frozen allocation generator and execution/prompt/model policy",
                "Artifact tasks and per-condition summaries are descriptive; no primary pooling",
                "One generated shared plan per task is charged to both advisory arms; no plan selection or repair",
                "Valid, identified API responses with known usage and status incomplete are terminal model-output-budget FAIL outcomes; no retry or resampling",
                "HTTP/network/model-identity/response-ID failures stop the study as missing or uncertain evidence, not model task failures",
                "No optional stopping, significance peeking, or outcome-based extension"],
            "general_real_world_superiority": "NOT_ESTABLISHED_BY_THIS_DESIGN"}


def exact_test_power(n, discordance_probability, risk_difference, alpha=PER_COMPARISON_ALPHA):
    """Planning calculation for one zero-null exact test, NOT joint PASS power.

    Assumes independent identically distributed paired outcomes with specified
    discordance q and true delta. Integrates conditional binomial power over
    the binomial discordance count. It does not use any current model results.
    """
    q, delta = discordance_probability, risk_difference
    if type(n) is not int or n < 1 or not 0 < q <= 1 or abs(delta) > q:
        raise ValueError("Invalid prospective alternative")
    theta = (q + delta) / (2 * q)
    total = 0.0
    for m in range(1, n + 1):
        threshold = next((w for w in range(m + 1) if exact_mcnemar_greater(w, m - w) <= alpha), m + 1)
        total += _probability(n, m, q) * binomial_ge(m, threshold, theta)
    return total


def planning_sensitivity():
    return {"not_empirical_results": True,
            "definition": "Power of one Bonferroni-level exact equality test against a specified positive alternative; not power of the two-comparison joint PASS or the stronger true-effect threshold.",
            "rows": [{"n": n, "discordance_probability": q, "true_difference": .15,
                      "one_sided_alpha": PER_COMPARISON_ALPHA,
                      "exact_single_test_power": exact_test_power(n, q, .15)}
                     for n in (64, 96, 128) for q in (.2, .3, .5)]}

# HierGoal Lab — Hierarchical Goal Control Research

[![Offline CI](https://github.com/Unjuno/hiergoal-lab/actions/workflows/offline.yml/badge.svg)](https://github.com/Unjuno/hiergoal-lab/actions/workflows/offline.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**Research question:** Under finite resources, when does external progression through
model-chosen intermediate state goals improve an LLM's ability to achieve an immutable
root objective? Can evidence-driven revision of the goal structure preserve that
objective when a subgoal becomes inappropriate?

This is an exploratory research project, not a demonstrated generally superior method.
The target is goal-directed progression and structural adaptation, not generic rejection
of invalid actions. Earlier negative and incomplete results remain part of the evidence.

## Current findings — 2026-12-05 JST

**Start with [研究の現在地・未解決点 (Japanese)](docs/research_status_ja.md).**
The authorized experiment series is complete: 119 actual OpenAI Responses requests
in v0.3 and 113 in the subsequent factorial study, all gpt-6-luna / low. Total usage
was 232 requests and 562,245 tokens. Different protocols are not pooled as a success rate.

### Display and enforcement separated

The [factorial follow-up](experiments/goal-progression/live-factorial-v0.1/run-47435726266-attempt-1/README_ja.md)
crossed full/scoped action suggestions with gate OFF/ON on three new tasks, plus a
root-only F baseline. All physical action names remained visible. All 15 assignments
finished: 7 PASS and 8 FAIL, with every failure reaching its ten-call limit.

| Task | F | Full, gate OFF | Full, gate ON | Scoped, gate OFF | Scoped, gate ON |
| --- | --- | --- | --- | --- | --- |
| Allocation, stable | FAIL | FAIL | FAIL | FAIL | FAIL |
| Allocation, change | FAIL | FAIL | FAIL | PASS | PASS |
| Artifact, change | PASS | PASS | PASS | PASS | PASS |

**There were zero scope rejections.** Replaying all 43 action responses from the six
gate-ON trajectories with only enforcement removed gave identical physical states,
root outcomes and ticks. The observed success difference cannot be explained by
actual gate blocking on those histories. Scoped presentation shows a benefit candidate
on one task; independent model draws, three shared task blocks and partial fixed
ordering do not establish a general causal effect or general superiority.

The prior unstated global predicate-uniqueness rule was disclosed in this new version,
along with the artifact predicates' inspection-cache requirement. All three new plans
were valid. Old sources and failures remain unchanged; the new outcomes do not isolate
the causal effect of that wording change.

### A bounded self-generated adaptation chain was observed

In [v0.3](experiments/goal-progression/live-v0.3/run-47429696658-attempt-1/README_ja.md),
under a representation requiring one model-chosen concrete commitment, Luna chose a
CSV parser goal, recognized its public withdrawal without a separate diagnostic
question, revised the actual predicate and completed the data artifact and independent
test. The fixed controller also recognized the conflict but could not change that
goal structure. An allocation revision was appropriate but did not complete within
the six continuation calls. Optional-specificity B prefixes did not expose an eligible
concrete target: their eight NOT_RUN continuations are not recognition failures.

The v0.3 main comparison was F 4/4, P/H/D each 3/4. One shared planning response failed
an unstated uniqueness rule before any operations; it is an apparatus specification
omission, not three independent hierarchy-execution failures. A separate actual
proposal replay also demonstrated an overly strict intermediate condition preventing
a valid build. All 32 v0.3 slots, including 7 FAIL and 8 NOT_RUN, remain archived.

These findings separate recognition, revision authority, proposal display, actual
enforcement, and completion under a finite budget. **General efficacy remains
unestablished.** The fixed series ends here; no outcome-based additional trials were run.

## Repository map

| Area | Role |
| --- | --- |
| [Latest factorial result](experiments/goal-progression/live-factorial-v0.1/run-47435726266-attempt-1/README_ja.md) | All 15 outcomes, raw evidence and display/enforcement separation |
| [Pre-v0.3 design draft (Japanese)](docs/experiment_plan_next_ja.md) | Historical draft; implementation decisions and results are recorded separately |
| [Current research synthesis](docs/research_status_ja.md) | Claims, evidence boundaries, and prioritized unresolved questions |
| [Goal progression](experiments/goal-progression/README.md) | Frozen apparatus, factorial and adaptation results, earlier comparisons and raw evidence |
| [Trajectory research](experiments/trajectory/README.md) | Finite-resource theory, synthetic control models and earlier live pilots |
| [Natural proposal replay](experiments/natural-errors/v0.1/README_ja.md) | Retrospective evidence; generic validation is not hierarchy-specific benefit |
| [Controlled recovery](experiments/controlled-recovery/README.md) | Historical matched repair study; not arbitrary structural adaptation |
| [Earlier method study](docs/results_20261126_ja.md) | v2.5 comparative, scale and reliability results, including failures |
| [Documentation index](docs/README.md) | Specifications, historical audit and execution guides |
| [Experiment archive](experiments/README.md) / [research index](experiments/research_index.json) | Run IDs, protocols, evidence and lifecycle |

Earlier v2.5 study and scale comparative criteria failed; finite reliability R9 passed.
Controlled recovery was 12/12 in each arm, with more tokens in the adaptive arm.
Earlier Luna trajectory pilot A/E/D 8/8, C 4/8, but no added benefit over free execution.
Natural-proposal replay observed 34/198 normal flat trials with public-condition violations,
all 198 eventually passed. Those violations are detectable by generic validation.
Different protocols, backends, task families and repetitions are not pooled.

## Reproduce without paid inference

Python 3.11+ and the standard library. The latest apparatus was tested with Python 3.13.5.

```bash
git clone https://github.com/Unjuno/hiergoal-lab.git
cd hiergoal-lab
python -m unittest discover -s experiments/goal-progression/factorial-v0.1 -p 'test_*.py' -v
python experiments/goal-progression/factorial-v0.1/runner.py prepare --output runs/progression-factorial-v01-prepare
```

For the earlier study, use `python -m unittest discover -s tests -v` and the
[historical protocol](docs/method_study_ja.md). Preparation and scripted/oracle tests
do not measure live model efficacy. For historical replay, use the exact source
commit and original artifact indicated in the archive receipt.

## Evidence and execution policy

Source manifests, raw experimental outcomes, negative results and missing assignments
must not be edited to improve conclusions. Ordinary pushes for the current progression
workflows perform offline validation. A paid run requires an explicit live selection
with its exact prepared manifest, or a workflow's validated one-time
authorization-only commit on the reviewed source. Both completed runs were explicitly
authorized by the user and passed preflight checks. Their authorization records cannot
be reused. Specification corrections were introduced only in the new factorial version;
the frozen v0.3 source remains available for exact replay. Existing workflows are
historical execution paths, not permission to repeat runs. Any next study requires
a separate protocol and deliberate resource decision.

Original Actions artifacts have finite retention. The factorial, v0.3 and isolation results include their
original ZIPs; the isolation apparatus also preserves the original v0.2 journal.
Earlier Git summaries and selected trace projections alone are not the raw logs.
See [contribution and preservation rules](CONTRIBUTING.md). Never commit credentials.

## Project references

- [Original Hermes proposal #156054](https://github.com/NousResearch/hermes-agent/issues/156054)
- [Earlier external Hermes integration](docs/ci_experiments_ja.md) (not native Hermes integration)
- [Theoretical background and related work](experiments/trajectory/v0.3/theory_ja.md)

Apache-2.0 independent research project. No endorsement by the Hermes Agent or model providers.

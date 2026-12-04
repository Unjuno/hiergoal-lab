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

The latest [v0.3 experiment](experiments/goal-progression/live-v0.3/run-47429696658-attempt-1/README_ja.md)
completed 119 actual OpenAI Responses requests with gpt-6-luna / low, using 274,371
tokens. All 32 assigned slots were retained: 17 PASS, 7 FAIL, 8 NOT_RUN. The eight
NOT_RUN continuations had no eligible concrete commitment in their two shared
prefixes; they are not recognition failures. Raw responses, source hashes, task
artifacts, semantic replay and separate reviews are archived.

**A bounded adaptation chain was observed:** under a representation that required
one model-chosen concrete commitment, Luna chose a CSV parser goal, recognized its
public withdrawal without a separate diagnostic question, changed the goal predicate
to an available parser, and completed the actual data artifact and independent test.
The fixed controller also recognized the conflict, but its actual goal structure
prevented the alternative. In the allocation domain, an appropriate revision was
observed but the trajectory exhausted its six continuation requests before completion.
These are conditional mechanism observations, not general superiority over free action.

| Main comparison | PASS / assigned | Finding |
| --- | ---: | --- |
| F: root-only | 4 / 4 | Completed every main task |
| P: advisory stages | 3 / 4 | One shared initial-plan rejection |
| H: enforced fixed stages | 3 / 4 | Same shared rejection; no success gain over P |
| D: adaptive stages | 3 / 4 | Same shared rejection; no main structural revisions |

The rejected plan repeated predicates in its final stage. **The apparatus enforced
a global uniqueness rule without stating it in the model-facing instructions.**
The three failures share one planning response and zero execution ticks; they are
not three independent hierarchy-execution failures. Their original labels remain.
Across the other three blocks, all methods succeeded and D used more logical calls
and tokens than F. A separate replay of one actual proposal showed a hierarchical
gate preventing a valid build because intermediate goals demanded an inspection cache
that the root contract did not require. That replay is offline, not a new LLM trial.

No general efficacy claim is established. The optional-specificity B plans did not
expose a concrete goal to withdrawal; the successful adaptation example belongs to
the explicitly elicited-specificity condition. Earlier [v0.2 results](experiments/goal-progression/live-v0.2/run-47392851630-attempt-1/README_ja.md)
and the [25-request isolation follow-up](experiments/goal-progression/live-isolation-v0.1/run-47418268351-attempt-1/README_ja.md)
remain unchanged, including their negative, censored and unexecuted outcomes.

## Repository map

| Area | Role |
| --- | --- |
| [Pre-v0.3 design draft (Japanese)](docs/experiment_plan_next_ja.md) | Historical design draft; implementation decisions and results are recorded in v0.3 |
| [Current research synthesis](docs/research_status_ja.md) | Claims, evidence boundaries, and prioritized unresolved questions |
| [Goal progression](experiments/goal-progression/README.md) | Frozen apparatus, v0.3 two-domain results, earlier comparisons and raw evidence |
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
python -m unittest discover -s experiments/goal-progression/v0.3 -p 'test_*.py' -v
python experiments/goal-progression/v0.3/runner.py prepare --output runs/progression-v03-prepare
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
authorization-only commit on the reviewed source. The completed v0.3 execution
was explicitly requested by the user after preflight checks. Its authorization cannot
be reused. The initial-plan specification omission requires a new version before
further inference; the frozen v0.3 source remains available for exact replay. Existing workflows are historical execution paths, not permission to repeat
runs. Any next study requires a separate protocol and deliberate resource decision.

Original Actions artifacts have finite retention. The v0.3 and isolation results include their
original ZIPs; the isolation apparatus also preserves the original v0.2 journal.
Earlier Git summaries and selected trace projections alone are not the raw logs.
See [contribution and preservation rules](CONTRIBUTING.md). Never commit credentials.

## Project references

- [Original Hermes proposal #156054](https://github.com/NousResearch/hermes-agent/issues/156054)
- [Earlier external Hermes integration](docs/ci_experiments_ja.md) (not native Hermes integration)
- [Theoretical background and related work](experiments/trajectory/v0.3/theory_ja.md)

Apache-2.0 independent research project. No endorsement by the Hermes Agent or model providers.

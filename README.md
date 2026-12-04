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

The latest [goal-progression v0.2 experiment](experiments/goal-progression/live-v0.2/run-47392851630-attempt-1/README_ja.md) used actual
OpenAI Responses API, gpt-6-luna / low. Two matched main conditions, four methods,
and two separately assigned mechanism trajectories. The run stopped at the global
observed-token threshold after 45 API requests and 101,444 tokens. Replay audit
passed; the experiment is incomplete.

| Method | PASS | FAIL | UNCERTAIN | Logical tokens (main assignments) |
| --- | ---: | ---: | ---: | ---: |
| F: root-only | 1 | 0 | 1 | 17,829 |
| P: advisory stages | 0 | 2 | 0 | 32,419 |
| H: enforced fixed stages | 2 | 0 | 0 | 24,932 |
| D: adaptive stages | 1 | 1 | 0 | 33,120 |

H outperformed P in both observed main conditions. No scope rejection or structural
revision occurred. The initial allocations differ between arms, and the comparison
does not isolate hard enforcement from control-specific context or model variation.
No superiority over F has been established. The two mechanism trajectories were
NOT_RUN; spontaneous structural adaptation remains unobserved in v0.1/v0.2.
All ten assigned outcomes are retained. This result is not a general efficacy PASS.

## Repository map

| Area | Role |
| --- | --- |
| [Current research synthesis](docs/research_status_ja.md) | Claims, evidence boundaries, and prioritized unresolved questions |
| [Goal progression](experiments/goal-progression/README.md) | Current apparatus, v0.1/v0.2 live records and archive receipts |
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
python -m unittest discover -s experiments/goal-progression/v0.2 -p 'test_*.py' -v
python experiments/goal-progression/v0.2/runner.py prepare --output runs/progression-v02-prepare
```

For the earlier study, use `python -m unittest discover -s tests -v` and the
[historical protocol](docs/method_study_ja.md). Preparation and scripted/oracle tests
do not measure live model efficacy. For historical replay, use the exact source
commit and original artifact indicated in the archive receipt.

## Evidence and execution policy

Source manifests, raw experimental outcomes, negative results and missing assignments
must not be edited to improve conclusions. Ordinary pushes for the current progression
workflows perform offline validation. A paid run requires an explicit manual live
selection with its exact prepared manifest. Existing workflows are preserved as
historical execution paths, not permission to repeat runs. No new paid experiment
is authorized by this repository reorganization. The next study requires a separate
protocol and a deliberate resource decision, not retrospective changes to stopped runs.

Original Actions artifacts have finite retention. Store original ZIPs independently
for complete replay; Git summaries and selected trace projections are not the raw logs.
See [contribution and preservation rules](CONTRIBUTING.md). Never commit credentials.

## Project references

- [Original Hermes proposal #156054](https://github.com/NousResearch/hermes-agent/issues/156054)
- [Earlier external Hermes integration](docs/ci_experiments_ja.md) (not native Hermes integration)
- [Theoretical background and related work](experiments/trajectory/v0.3/theory_ja.md)

Apache-2.0 independent research project. No endorsement by the Hermes Agent or model providers.

# HierGoal Lab — Hierarchical Goal Control Research


<!-- selfgoal-selective-v0.1:47808224612:start -->

## 2026-12-07 JST追加：実LLMの自己選択目標と選択的強制

**今回の事前登録主要判定：FAIL。** 少なくとも一つの主要比較で、同時保守区間の上限が事前の実用目標5ポイントを下回った。全領域で効果がないという判定ではない。

[実API run 47808224612](https://github.com/Unjuno/hiergoal-lab/actions/runs/47808224612)は、12,358実要求、IDを確認した12,358件のAPI応答、15,190,243 tokensを記録した。新しい512課題、F/A/Bの全1,536枠を保持し、終端PASS/FAILは1,536、UNCERTAINは0、NOT_RUNは0。独立整合性監査はPASSであり、科学的な主要判定とは別である。実行出力の形式不適合はF 17件、A 14件、B 12件を保持している。API応答の取得と有効行動は区別する。

| 方式 | 根目標成功 / 割当 | FAIL | UNCERTAIN / NOT_RUN | ゲート拒否数 | 目標撤回軌道 |
|---|---:|---:|---:|---:|---:|
| F：自由実行 | 443/512 | 69 | 0 / 0 | 0 | 0 |
| A：認定目標を助言 | 465/512 | 47 | 0 / 0 | 0 | 1 |
| B：同じ助言＋選択的強制 | 453/512 | 59 | 0 / 0 | 16 | 1 |

| 比較 | 勝ち / 負け / 同率 / 未確定 | 観測差 pp | 同時保守区間 pp | 片側 exact p | 判定 |
|---|---:|---:|---|---:|---|
| B-A | 35 / 47 / 430 / 0 | -2.344 | [-8.492, +3.851] | 0.9246624 | FAIL |
| B-F | 53 / 43 / 416 / 0 | +1.953 | [-4.684, +8.552] | 0.1791988 | UNCERTAIN |

**B−Aは同じ目標・認定・助言・撤回・生成費に拒否を追加する効果、B−Fは生成費を含む方法全体の比較である。** 二つの主要比較を各片側0.025で評価し、二効果の区間は標本モデルのもとで同時に少なくとも95%の被覆を持つ。PASSに用いる検定と保守区間は互いの反転ではない。

最終採用目標が空の場合、A/Bは同じ政策であるが、独立に生成されるAPI応答の実現は異なり得る。全体の観測差の符号だけを、拒否による害や個別の救済に帰属させない。空・非空の部分群、実際の拒否ケース、修正診断の記述集計は[結果の解釈に関する補足](experiments/goal-progression/live-selfgoal-selective-v0.1/run-47808224612-attempt-1/interpretation_ja.md)に示す。

今回の中間目標は実LLMが0〜2ジョブのinspect集合として提出した。初回の非空認定は150/512応答、公開feedback後の採用は20課題、最終的な非空採用は170/512課題。空のabstainと不認定からの退避は成功した目標生成に数えない。外部の公開証明器は提出集合の32世界への十分性を検査するが、最適集合へ差し替えない。診断用controlの目標は実行へ採用しない。

測定条件：gpt-6-luna、Responses API、reasoning low、service_tier default、最大出力4,096 tokens、最大8並列。各方式は合計10論理呼出・8物理ticks。Fは10回を行動に使え、A/Bは実際の目標生成1〜2回をそこから差し引く。実tokens・USD・証明器CPU費が同一という意味ではない。提供側HW・クロック・内部batchは未観測。

追加の実usageからの標準単価推計は **$3.883989**、保守計上は **$4.115934**。共有plannerを一度だけ数える研究実費と、A/Bそれぞれへ帰属するstandalone政策費を区別する。これらは確定請求額・残高・失効クレジットの充当確認ではない。

**適用範囲：5ジョブの公開有限配置環境、固定50/50混合、今回のモデルと予算に限定する。** 自由な自然言語の目標木や、任意領域でのHierGoal一般の優越へ拡張しない。以前の外部選択目標によるB−DのPASS、他のFAIL・未完記録・条件付き成立例を変更せず残す。

[完全報告](experiments/goal-progression/live-selfgoal-selective-v0.1/run-47808224612-attempt-1/report_ja.md)・[結果の解釈](experiments/goal-progression/live-selfgoal-selective-v0.1/run-47808224612-attempt-1/interpretation_ja.md)・[元証拠・集計・独立監査](experiments/goal-progression/live-selfgoal-selective-v0.1/run-47808224612-attempt-1)・[API追加なしの再現手順](experiments/goal-progression/selfgoal-analysis-v0.1/README_ja.md)・[凍結プロトコル](experiments/goal-progression/selfgoal-selective-v0.1/protocol_ja.md)・[限定保証・反例・変数表・完全証明](experiments/goal-progression/selfgoal-selective-v0.1/theory_scope_ja.md)。

実行source commit: `fa3f21075acf31276fa0280d59340822d667a006`。

**以下は過去時点の記録である。** 過去の条件・判定・研究方向を原文のまま保持し、今回の結果で遡及的に再採点しない。

<!-- selfgoal-selective-v0.1:47808224612:end -->



<!-- budget-aware-gate-v0.1:47764296532:start -->

## Latest budget-aware comparison — 2026-12-07 JST

**Prespecified primary decision: PASS.** The positive-difference test and the observed five-percentage-point practical criterion passed. This does not establish a population lower confidence bound of five points.

The new [real-API run](https://github.com/Unjuno/hiergoal-lab/actions/runs/47764296532) recorded **6,170 API attempts, 6,170 independently replayed valid responses and 7,148,816 tokens**. The final inventory contains 896 assigned trajectories: 896 terminal PASS/FAIL, 0 UNCERTAIN and 0 NOT_RUN. Integrity replay is PASS; that is distinct from the scientific decision above.

The sole confirmatory contrast, **Luna / tight / B−D**, has observed difference **+10.16 pp**, conservative 95% interval **[-1.75, +21.32] pp**, and one-sided exact McNemar **p = 0.00531101**. Wins/losses/ties/unresolved: 18/5/105/0.

| Model | Regime | S: fixed advice | D: fixed gate | A: budget advice | B: budget gate | Unresolved slots |
| --- | --- | --- | --- | --- | --- | --- |
| gpt-6-luna | tight | 121/128 | 110/128 | 121/128 | 123/128 | 0 |
| gpt-6-luna | zero_slack | 57/64 | 43/64 | 58/64 | 53/64 | 0 |
| gpt-6-sol | tight | 16/16 | 14/16 | 16/16 | 16/16 | 0 |
| gpt-6-sol | zero_slack | 12/16 | 12/16 | 15/16 | 15/16 | 0 |

Counts are root successes / assigned trajectories. Luna uses fresh tasks; Sol remeasures a frozen subset, so models and regimes are not pooled. All conditions use the Responses API, low reasoning, a 4,096-output-token cap and up to eight concurrent trajectories. Provider hardware, clock and internal batch are unobserved.

Usage-based standard-price estimate: **$4.137621**; conservative accounting: **$4.561776**. These are estimates from recorded usage, not invoices, account balance, or confirmation that expiring credits were applied.

**Scope:** the intermediate observation goals in this study were selected by an external finite search. This is not a new demonstration of model-generated goals or of general HierGoal superiority. B−A and the model/stress analyses remain descriptive; they do not establish a general benefit from enforcement. The earlier negative replication, incomplete pilot responses, and conditional checkpoint results remain part of the evidence.

[Full Japanese report](experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1/report_ja.md) · [Raw evidence ZIP](experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1/evidence.zip) · [Results and audit](experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1) · [Reproduction instructions](experiments/goal-progression/budget-aware-analysis-v0.1/README_ja.md) · [Scoped theory and limits](docs/budget_aware_gate_theory_ja.md)

**Historical record below:** the dated findings and research directions retained below describe their original experiments. They are preserved verbatim and are not retrospectively rescored by the new comparison.

<!-- budget-aware-gate-v0.1:47764296532:end -->


[![Offline CI](https://github.com/Unjuno/hiergoal-lab/actions/workflows/offline.yml/badge.svg)](https://github.com/Unjuno/hiergoal-lab/actions/workflows/offline.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**Research question:** Under finite resources, when does external progression through
model-chosen intermediate state goals improve an LLM's ability to achieve an immutable
root objective? Can evidence-driven revision of the goal structure preserve that
objective when a subgoal becomes inappropriate?

This is an exploratory research project, not a demonstrated generally superior method.
The target is goal-directed progression and structural adaptation, not generic rejection
of invalid actions. Earlier negative and incomplete results remain part of the evidence.

## Current findings — 2026-12-06 JST

A new [archived extension analysis](experiments/goal-progression/extension-control-analysis-v0.1/README_ja.md) examined all 384 allocation trajectories and 3,416 observation boundaries. 99 trajectories had a state with no complete assignment preserving current commitments, and 94 had a public-only zero certificate at least once. The relaxed set contains true extensions under the stated assumptions; nonempty is not a finite-budget reachability guarantee. An alternate full-product implementation matched all 10,248 values. A fixed selective recovery pilot (12 checkpoints, 48 continuations) passed offline acceptance, but [its first request stopped at HTTP 401 expired_secret_key](experiments/goal-progression/live-extension-control-v0.1/run-47556479452-attempt-1/README_ja.md): zero model responses, 1 UNCERTAIN, 47 NOT_RUN. No retries. After key replacement, the [unchanged-manifest relaunch](experiments/goal-progression/live-extension-control-v0.1/run-47605573211-attempt-1/README_ja.md) completed all 48 assignments: 39 PASS, 9 FAIL, 173 actual Luna responses and 533,067 tokens. F/C each passed 11/12, P 8/12, H 9/12. All 48 recovered the public optimistic extension condition in the first new response; actual H gate blocks were zero. No additional comparative benefit was established in this conditional sample. All 48 terminal states and 437 operations were independently rechecked, alongside CI semantic replay. The original 401 record remains separate.

The subsequent [observed-checkpoint repair study](experiments/goal-progression/live-checkpoint-repair-v0.1/run-47479768865-attempt-1/README_ja.md) completed
32/32 continuations (40 actual Luna requests; 111,592 tokens). Four model-generated
structural repairs and six deterministic repairs were followed by root success, but
all fixed and plan-discarding controls also succeeded. Adaptation cost additional
resources in this finite sample; no comparative benefit was established. The earlier
replication's negative decision and all original outcomes are unchanged.
All checkpoint arms used advisory plans with the hierarchical gate OFF; this is not evidence
that a mandatory stage gate can retain an impossible milestone without blocking progress.
The next research direction is to distinguish root-relevant achieved states from optional
commitments and test selective progression/enforcement under matched finite budgets.
This direction is a draft, not an implemented or validated method. See [open questions and next design](docs/research_status_ja.md).

**Start with the [research report (Japanese)](docs/research_report_ja.md) and
[current findings and unresolved questions](docs/research_status_ja.md).**
The completed prospective [replication, run 47470777537](experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/README_ja.md),
completed **3,646 actual OpenAI Responses requests and 8,958,771 tokens**, using
gpt-6-luna / low. All **160 task blocks and 480 assignments** were retained:
**358 task PASS and 122 task FAIL**. The prespecified **study decision is FAIL**;
semantic replay and the independent implementation of integrity checks both **PASS**.
Integrity checks establish recorded consistency, not external or provider attestation.

| Task family | Free baseline F | Full advice, gate OFF | Scoped advice, gate OFF |
| --- | ---: | ---: | ---: |
| Allocation, primary | 107/128 | 83/128 | 77/128 |
| Artifact, descriptive | 32/32 | 30/32 | 29/32 |

| Primary contrast | Observed success difference | Conservative confidence interval |
| --- | ---: | ---: |
| Scoped − full advice | −4.69 percentage points | [−23.09, +11.99] percentage points |
| Scoped − F | −23.44 percentage points | [−40.52, −7.96] percentage points |

The two intervals have **at least 95% joint coverage** under the frozen sampling
assumptions. Both upper bounds are below the prespecified +15-point practical
improvement threshold. Scoped advice also performed worse than F throughout its
interval in this allocation setting. This does not establish a general benefit or
general harm from hierarchical methods. The F comparison includes the cost of the
shared planning call; the full/scoped comparison shares that cost and the same plan.

All 160 full/scoped initial request pairs differed only in `suggested_actions`.
There were zero scope rejections and zero goal revisions. The archive preserves the
[summary](experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/summary.json),
[receipt](experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/receipt.json),
[original evidence ZIP](experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/evidence.zip),
and [figures](experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/results.svg).
The frozen apparatus, prompts, model, finite budgets and task generator define the
scope of these findings.

### Earlier exploration: display and enforcement separated

The previous, separately authorized v0.3 and factorial series used 119 + 113 = 232
actual requests and 562,245 tokens. That series was closed before the user's renewed
authorization for the replication above. Different protocols are not pooled as a success rate.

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
actual gate blocking on those histories. The benefit candidate on one task motivated
the larger replication; it did not reproduce as the prespecified practical benefit.
The original three shared task blocks and partial fixed ordering remain exploratory evidence.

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

These earlier findings separate recognition, revision authority, proposal display,
actual enforcement, and finite-budget completion. The replication evaluates fixed
advice, so its negative result does not erase the bounded adaptation example.
**General efficacy remains unestablished.** The final replication is complete;
no outcome-based extension was run under its authorization.

## Repository map

| Area | Role |
| --- | --- |
| [Completed replication](experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/README_ja.md) | All 480 outcomes, study FAIL, integrity PASS, original evidence and figures |
| [Research report](docs/research_report_ja.md) | Completed experiment synthesis, practical threshold, uncertainty and scope |
| [Earlier factorial result](experiments/goal-progression/live-factorial-v0.1/run-47435726266-attempt-1/README_ja.md) | All 15 outcomes, raw evidence and display/enforcement separation |
| [Pre-v0.3 design draft (Japanese)](docs/experiment_plan_next_ja.md) | Historical draft; implementation decisions and results are recorded separately |
| [Current research synthesis](docs/research_status_ja.md) | Claims, evidence boundaries, and prioritized unresolved questions |
| [Goal progression](experiments/goal-progression/README.md) | Frozen replication apparatus, earlier factorial/adaptation findings and raw evidence |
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
python experiments/goal-progression/replication-v0.1/runner.py prepare --output runs/progression-replication-v01-prepare
python -m zipfile -e experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/evidence.zip runs/progression-replication-v01-replay
python experiments/goal-progression/replication-v0.1/runner.py audit --output runs/progression-replication-v01-replay
```

These commands make **zero API requests**. Use fresh output directories. Preparation
checks the frozen apparatus; replay checks saved responses and transitions without
new inference. Neither is an additional sample of model performance.
For the earlier study, use `python -m unittest discover -s tests -v` and the
[historical protocol](docs/method_study_ja.md). Preparation and scripted/oracle tests
do not measure live model efficacy. For historical replay, use the exact source
commit and original artifact indicated in the archive receipt.

## Evidence and execution policy

Source manifests, raw experimental outcomes, negative results and missing assignments
must not be edited to improve conclusions. Ordinary pushes for the current progression
workflows perform offline validation. A paid run requires an explicit live selection
with its exact prepared manifest, or a workflow's validated one-time
authorization-only commit on the reviewed source. The replication used a new authorization
following the earlier series. Completed runs were explicitly authorized and passed
their preparation checks; their authorization records cannot be reused. Specification
changes were introduced in new versions, preserving earlier frozen sources and outcomes.
Existing workflows are
historical execution paths, not permission to repeat runs. Any next study requires
a separate protocol and deliberate resource decision.

Original Actions artifacts have finite retention. The replication, factorial, v0.3 and isolation results include their
original ZIPs; the isolation apparatus also preserves the original v0.2 journal.
Earlier Git summaries and selected trace projections alone are not the raw logs.
See [contribution and preservation rules](CONTRIBUTING.md). Never commit credentials.

## Project references

- [Original Hermes proposal #156054](https://github.com/NousResearch/hermes-agent/issues/156054)
- [Earlier external Hermes integration](docs/ci_experiments_ja.md) (not native Hermes integration)
- [Theoretical background and related work](experiments/trajectory/v0.3/theory_ja.md)

Apache-2.0 independent research project. No endorsement by the Hermes Agent or model providers.

# Goal progression — 現行研究系列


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

最終採用目標が空の場合、A/Bは同じ政策であるが、独立に生成されるAPI応答の実現は異なり得る。全体の観測差の符号だけを、拒否による害や個別の救済に帰属させない。空・非空の部分群、実際の拒否ケース、修正診断の記述集計は[結果の解釈に関する補足](live-selfgoal-selective-v0.1/run-47808224612-attempt-1/interpretation_ja.md)に示す。

今回の中間目標は実LLMが0〜2ジョブのinspect集合として提出した。初回の非空認定は150/512応答、公開feedback後の採用は20課題、最終的な非空採用は170/512課題。空のabstainと不認定からの退避は成功した目標生成に数えない。外部の公開証明器は提出集合の32世界への十分性を検査するが、最適集合へ差し替えない。診断用controlの目標は実行へ採用しない。

測定条件：gpt-6-luna、Responses API、reasoning low、service_tier default、最大出力4,096 tokens、最大8並列。各方式は合計10論理呼出・8物理ticks。Fは10回を行動に使え、A/Bは実際の目標生成1〜2回をそこから差し引く。実tokens・USD・証明器CPU費が同一という意味ではない。提供側HW・クロック・内部batchは未観測。

追加の実usageからの標準単価推計は **$3.883989**、保守計上は **$4.115934**。共有plannerを一度だけ数える研究実費と、A/Bそれぞれへ帰属するstandalone政策費を区別する。これらは確定請求額・残高・失効クレジットの充当確認ではない。

**適用範囲：5ジョブの公開有限配置環境、固定50/50混合、今回のモデルと予算に限定する。** 自由な自然言語の目標木や、任意領域でのHierGoal一般の優越へ拡張しない。以前の外部選択目標によるB−DのPASS、他のFAIL・未完記録・条件付き成立例を変更せず残す。

[完全報告](live-selfgoal-selective-v0.1/run-47808224612-attempt-1/report_ja.md)・[結果の解釈](live-selfgoal-selective-v0.1/run-47808224612-attempt-1/interpretation_ja.md)・[元証拠・集計・独立監査](live-selfgoal-selective-v0.1/run-47808224612-attempt-1)・[API追加なしの再現手順](selfgoal-analysis-v0.1/README_ja.md)・[凍結プロトコル](selfgoal-selective-v0.1/protocol_ja.md)・[限定保証・反例・変数表・完全証明](selfgoal-selective-v0.1/theory_scope_ja.md)。

実行source commit: `fa3f21075acf31276fa0280d59340822d667a006`。

**以下は過去時点の記録である。** 過去の条件・判定・研究方向を原文のまま保持し、今回の結果で遡及的に再採点しない。

<!-- selfgoal-selective-v0.1:47808224612:end -->



<!-- budget-aware-gate-v0.1:47764296532:start -->

## 2026-12-07 JST追加：予算を考慮した中間目標の比較

**主要判定は PASS。** 正差の検定と観測差5ポイント以上という運用基準を満たした。母効果の95%下限が5ポイント以上であるという保証ではない。

[今回の実API run](https://github.com/Unjuno/hiergoal-lab/actions/runs/47764296532)は **6,170要求、独立再生した有効応答6,170件、7,148,816 tokens** を記録した。全896割当の台帳を保持し、PASS/FAILまで終端したものは896、UNCERTAINは0、NOT_RUNは0。記録の独立整合性監査はPASSであり、研究の主要判定とは別である。

唯一の確認的比較 **Luna / tight / B−D** は観測差 **+10.16 pp**、保守的95%区間 **[-1.75, +21.32] pp**、片側exact McNemar **p=0.00531101**。勝ち・負け・同率・未確定は18・5・105・0対だった。

| モデル | 条件 | S固定助言 | D固定ゲート | A予算撤回助言 | B予算撤回ゲート | 未確定＋未実行 |
| --- | --- | --- | --- | --- | --- | --- |
| gpt-6-luna | tight | 121/128 | 110/128 | 121/128 | 123/128 | 0 |
| gpt-6-luna | zero_slack | 57/64 | 43/64 | 58/64 | 53/64 | 0 |
| gpt-6-sol | tight | 16/16 | 14/16 | 16/16 | 16/16 | 0 |
| gpt-6-sol | zero_slack | 12/16 | 12/16 | 15/16 | 15/16 | 0 |

表は根目標成功数／割当数。Lunaは新しい公開課題、Solは事前指定した同じ課題の一部を再測定し、モデルや条件を合算しない。測定はResponses API、reasoning low、最大出力4,096 tokens、最大8軌道並列。提供側HW・クロック・内部batchは未観測である。

今回のusageからの標準単価推計は **$4.137621**、保守計上は **$4.561776**。確定請求額、残高、失効予定クレジットの充当確認ではない。

**適用範囲：今回の観測中間目標は外部の有限探索で選択しており、モデル自己生成goal一般の実証ではない。HierGoal一般の優越へ拡張しない。**B−Aは強制そのものの効果を探索する副次比較であり、記述的な差を強制固有利益の確認へ格上げしない。空の初期配置と十分な選択観測という限定条件では、Bが拒否した後にも理想的な成功経路が残るが、LLMがその経路を選ぶ保証ではない。

[完全な追加研究報告](live-budget-aware-gate-v0.1/run-47764296532-attempt-1/report_ja.md)・[原証拠ZIP](live-budget-aware-gate-v0.1/run-47764296532-attempt-1/evidence.zip)・[集計と独立監査](live-budget-aware-gate-v0.1/run-47764296532-attempt-1)・[API追加なしの再現手順](budget-aware-analysis-v0.1/README_ja.md)・[限定保証の完全証明と反例](../../docs/budget_aware_gate_theory_ja.md)。

**以下は過去時点の記録である。** 旧replicationのFAIL、旧pilotのincomplete、条件付きforkやcheckpointの結果と当時の研究方向を原文のまま保持する。今回の追加比較によって遡及的に採点し直したり、過去の負の結果を置換したりしない。

<!-- budget-aware-gate-v0.1:47764296532:end -->


[統合研究報告](../../docs/research_report_ja.md)・[研究の現在地・未解決点](../../docs/research_status_ja.md)

## 選択的回復制御の実測完了 — 2026-12-06

[キー更新後の新run](live-extension-control-v0.1/run-47605573211-attempt-1/README_ja.md)：全48継続・39 PASS・9 FAIL、173実要求・533,067token。F/C11、P8、H9成功。全48初回公開回復、ゲート実遮断0。追加利益未確認。173要求の意味再生と48終端・437操作の別実装照合済み。旧停止と区別する。

## 公開拡張可能性の解析と認証停止 — 2026-12-06

[解析](extension-control-analysis-v0.1/README_ja.md)：384軌道3,416状態、真の空99軌道・公開証明94軌道、別実装10,248値一致。公開ゼロを用いた選択的回復の48枠を準備したが[run](live-extension-control-v0.1/run-47556479452-attempt-1/README_ja.md)は401期限切れ、応答0、UNCERTAIN1、NOT_RUN47。旧判定不変。

## 追加checkpoint repair — 2026-12-05

[実測結果](live-checkpoint-repair-v0.1/run-47479768865-attempt-1/README_ja.md)：全32継続PASS、40実要求・111,592token。元の全6露出と事前指定2対照から4方式を比較。モデル改訂4件、自動改訂6件、全対照も成功。比較優位は未確認。旧replication判定は変更しない。

## 完了した事前固定replication — 2026-12-05

[run 47470777537](live-replication-v0.1/run-47470777537-attempt-1/README_ja.md)は
**3,646実API要求・8,958,771 token、160課題・480割当を完了し、358 PASS・122 FAIL**だった。
**研究判定FAIL、意味的再生と別実装の整合性監査はPASS。** 監査は記録の整合性確認であり、第三者認証ではない。

| 課題群 | F | full_off | scoped_off |
|---|---:|---:|---:|
| allocation・主解析 | 107/128 | 83/128 | 77/128 |
| artifact・記述的集計 | 32/32 | 30/32 | 29/32 |

scoped−fullは−4.69ポイント、保守的区間[−23.09, +11.99]ポイント。
scoped−Fは−23.44ポイント、区間[−40.52, −7.96]ポイント。
凍結した標本抽出の仮定の下で、2区間の同時被覆率は95%以上。いずれも上限が事前の+15ポイント基準を下回り、
scoped−Fは区間全体が負だった。一般的優位性を示す結果ではなく、階層手法一般の否定でもない。
F比較は計画生成1要求の費用も含む。full/scopedは同じ計画と論理費用を共有し、全160課題の初回入力差は
`suggested_actions`だけだった。ゲート拒否・目標改訂はともに0。

測定条件はOpenAI Responses API、gpt-6-luna / low、1応答最大1,200出力token、各軌道最大10論理要求。
最初の割当課題を単独実行した後に最大4課題を並列実行した。提供側のHW・クロック・内部バッチは観測していない。
[集計](live-replication-v0.1/run-47470777537-attempt-1/summary.json)・
[原ZIP](live-replication-v0.1/run-47470777537-attempt-1/evidence.zip)・
[receipt](live-replication-v0.1/run-47470777537-attempt-1/receipt.json)・
[図](live-replication-v0.1/run-47470777537-attempt-1/results.svg)を保存した。

次の研究は[現在地・未解決点](../../docs/research_status_ja.md)の選択的達成制御案を参照。固定助言と強制達成を区別し、完了済みの実験を遡及的に再判定しない。

## 凍結版と過去の証拠

この系列は、誤操作を見つけるだけの検査から、中間状態の達成による進行制御と構造適応へ研究対象を戻したもの。
先行v0.3のF/P/H/Dはroot-only、助言、固定進行、適応進行を表す。
replicationはF/full_off/scoped_offの3条件で、全条件の実行ゲートはOFF。
過去のTrajectoryやmethodの同名文字とは必ずしも同じ条件ではない。

| 版 | 実行状況 | 結果 | 証拠 |
|---|---|---|---|
| [checkpoint repair v0.1](checkpoint-repair-v0.1/README_ja.md) | 40 API・111,592token、全32継続 | 全成功、自己改訂完遂4件、優位性未確認 | [結果](live-checkpoint-repair-v0.1/run-47479768865-attempt-1/README_ja.md)・[receipt](live-checkpoint-repair-v0.1/run-47479768865-attempt-1/receipt.json) |
| [replication v0.1](replication-v0.1/README_ja.md) | 3,646 API・8,958,771 token、全480枠完了 | 358 PASS・122 FAIL、研究FAIL・整合性PASS。allocation F 107/128、full 83/128、scoped 77/128 | [結果](live-replication-v0.1/run-47470777537-attempt-1/README_ja.md)・[原ZIP](live-replication-v0.1/run-47470777537-attempt-1/evidence.zip)・[receipt](live-replication-v0.1/run-47470777537-attempt-1/receipt.json) |
| [factorial v0.1](factorial-v0.1/README_ja.md) | 113 API・287,874token、全15枠完了 | 7 PASS・8 FAIL。表示の限定側だけが成功した1課題。ゲート拒否0・ON6軌道のOFF再生も全状態一致 | [結果](live-factorial-v0.1/run-47435726266-attempt-1/README_ja.md)・[原ZIP](live-factorial-v0.1/run-47435726266-attempt-1/evidence.zip)・[receipt](live-factorial-v0.1/run-47435726266-attempt-1/receipt.json) |
| [v0.3](v0.3/README_ja.md) | 119 API・274,371token、全枠処理終了 | 自己選択の具体目標を認識・改訂・実完遂した1例。主比較F 4/4、P/H/D各3/4（共有計画の説明不足を含む）。8継続は非露出NOT_RUN | [結果](live-v0.3/run-47429696658-attempt-1/README_ja.md)・[原ZIP](live-v0.3/run-47429696658-attempt-1/evidence.zip)・[receipt](live-v0.3/run-47429696658-attempt-1/receipt.json) |
| [v0.1](v0.1/README_ja.md) | 16/16終端・43 API | F/P/D 4/4、H 3/4、適応0 | [結果](live-v0.1/run-47380920416-attempt-1/README_ja.md)・[receipt](live-v0.1/run-47380920416-attempt-1/receipt.json) |
| [v0.2](v0.2/README_ja.md) | 7/10終端・45 API・予算停止 | H-P 2勝、D-H 1負1同、F一件未確定、B未実行、適応0 | [結果](live-v0.2/run-47392851630-attempt-1/README_ja.md)・[receipt](live-v0.2/run-47392851630-attempt-1/receipt.json) |
| [切り分けv0.1](isolation-v0.1/README_ja.md) | 全割当終了・25 API・53,020token | 所与制約の認識2/2、修正1件、撤回側は8要求で未完遂。8単発比較、F別補完PASS | [結果](live-isolation-v0.1/run-47418268351-attempt-1/README_ja.md)・[原ZIP](live-isolation-v0.1/run-47418268351-attempt-1/evidence.zip)・[receipt](live-isolation-v0.1/run-47418268351-attempt-1/receipt.json) |

先行する別の承認系列はv0.3の119要求とfactorialの113要求、計232実要求・562,245tokenで終了した。
その後、ユーザーの新たな許可に基づく上記replicationを実行した。成功率や標本数を版間で合算しない。
factorialは固定計画の表示と拒否を分離した探索的プロトコルであり、1課題の便益候補は今回の実用的改善基準を満たさなかった。
v0.3の自然／具体条件・主比較／機構継続を区別する。具体化要求下の1例の完遂を一般優位性としない。
初期計画の重複禁止規則の未記載は装置の説明不足として記録し、元の3件のFAILを変更しない。

v0.2の方式比較と、切り分けv0.1の別追試も区別する。実行済みプロトコルは凍結する。
旧v0.2の全体資源停止・UNCERTAIN・NOT_RUNは変更しない。未実施だった機構は別予算の
追試で観測し、Fの中断地点も別runで補完した。所与の構造への明示診断なので、モデルが
自ら生成した構造の自発的な認識・修正とは異なる。一般的優位性は依然未実証。
replication、factorial、v0.3、切り分けv0.1の原ZIPはGitにも保全。その他の元ZIPは各receiptのartifact URLと保管期限を参照。

## API要求0での再現

リポジトリルートで実行する。Python 3.11以上と標準ライブラリを使用し、実測のCI環境はPython 3.13.5。
出力先には未作成のディレクトリを使う。準備・保存応答の再生は追加のモデル性能測定ではない。

```bash
python experiments/goal-progression/replication-v0.1/runner.py prepare --output runs/progression-replication-v01-prepare
python -m zipfile -e experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/evidence.zip runs/progression-replication-v01-replay
python experiments/goal-progression/replication-v0.1/runner.py audit --output runs/progression-replication-v01-replay
```

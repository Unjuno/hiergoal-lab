# ドキュメント索引

[最新の公開拡張可能性の解析](../experiments/goal-progression/extension-control-analysis-v0.1/README_ja.md)・[選択的回復試験の認証停止](../experiments/goal-progression/live-extension-control-v0.1/run-47556479452-attempt-1/README_ja.md)を追加した。

[選択的回復制御の実測完了](../experiments/goal-progression/live-extension-control-v0.1/run-47605573211-attempt-1/README_ja.md)：キー更新後、同一マニフェストで全48継続。F/C11、P8、H9。追加利益未確認。

この索引は、現在の結果、実験仕様、運用手順、当時の監査記録を読み分けるための入口である。
最初に[研究報告](research_report_ja.md)、[研究の現在地・未解決点（2026-12-06）](research_status_ja.md)、[Goal progression系列](../experiments/goal-progression/README.md)を読む。
最新の[checkpoint repair](../experiments/goal-progression/live-checkpoint-repair-v0.1/run-47479768865-attempt-1/README_ja.md)は全32継続成功（40実要求・111,592token）。4件の自己改訂完遂を観測したが、固定助言・計画破棄・機械改訂も全成功で比較便益は未確認。次期方針は現在地文書の選択的達成制御の計画案を参照。
完了した事前固定[replication・run 47470777537](../experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/README_ja.md)は、
**3,646実API要求・8,958,771 token、480割当（358 PASS・122 FAIL）、研究FAIL・整合性監査PASS**。
主解析のallocationはF 107/128、full_off 83/128、scoped_off 77/128。
scoped−fullの差の区間は[−23.09, +11.99]ポイント、scoped−Fは[−40.52, −7.96]ポイントで、
凍結した標本抽出の仮定の下で同時被覆率は95%以上。後者は区間全体が負で、一般的優位性を支持しない。
再現は凍結したreplicationの`prepare`と保存応答の`audit`で行い、API要求0。
[コマンド](../experiments/goal-progression/README.md#api要求0での再現)と
[原ZIP・receipt・図を含む保存先](../experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/)を参照。

以下の2026-11-26/27資料は旧method/controlled-recovery系列の歴史的記録。
過去資料の「次に実行する」「実APIは未確認」などの記述は、その資料を作成した時点の状況を表す。

## 1. 研究の現在地と旧系列の結果

| 文書 | 用途 |
|---|---|
| [checkpoint repair実測](../experiments/goal-progression/live-checkpoint-repair-v0.1/run-47479768865-attempt-1/README_ja.md) | 全32継続・4自己改訂例・比較優位未確認。再照合記録 |
| [完了した事前固定replication](../experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/README_ja.md) | 160課題・480割当の結果、研究FAIL、再生・整合性PASS、原証拠と図 |
| [当時の次期研究・実験計画（検討案）](experiment_plan_next_ja.md) | 歴史的草案。後続のv0.3とfactorialで実装・実行。確定仕様は各凍結版を参照 |
| [統合研究報告](research_report_ja.md) | 自己生成目標の改訂、表示と実行ゲート、有限予算での比較を証拠に沿って統合 |
| [研究の現在地・未解決点 — 2026-12-06](research_status_ja.md) | 現行研究の成果・未解決点・全証拠の位置づけ |
| [Goal progression結果](../experiments/goal-progression/README.md) | 最終replication、factorial、v0.3、旧v0.1/v0.2の実測結果と保存記録 |
| [Controlled Recovery構築・起動状況 — 2026-11-27](recovery_pilot_status_20261127_ja.md) | 新基盤の検証、実APIの期限切れキーによる停止、証拠と再開手順 |
| [旧method結果 — 2026-11-26](results_20261126_ja.md) | 実行済みのStudy・Scale・Reliability、初期Hermesの結果と主張の範囲 |
| [考察整理 — 2026-11-26](discussion_20261126_ja.md) | 観測事実、原因候補、未検証の仮説を区別する |
| [リポジトリ構成](repository_map_ja.md) | コード、課題、採点、テスト、workflow、保存物の対応 |
| [実験アーカイブ索引](../experiments/README.md) | 実行ID、版、保存された証拠を探す |
| [変更と証拠保全](../CONTRIBUTING.md) | 変更前の確認、オフライン検証、履歴の扱い |

## 2. 比較研究の仕様と実行

| 文書 | 内容 | 読む際の注意 |
|---|---|---|
| [凍結replicationプロトコル](../experiments/goal-progression/replication-v0.1/README_ja.md) | 3条件・主解析128課題・記述的32課題、予算・対応解析・停止規則 | 実行済みの事前仕様。結論は結果と研究報告を参照 |
| [Controlled Recovery Pilot](controlled_recovery_protocol_ja.md) | 同じ故障後状態から固定指示と一度の再計画を比較する24試行 | 新しい独立プロトコル。6固有課題の装置パイロットで、有効性の確証は行わない |
| [比較実験プロトコル](method_study_ja.md) | 三方式、課題族、予算、故障、採点、解析、コマンド | プロトコル指紋対象。当時の本文を保持 |
| [9要件の検証可能性監査](method_requirements_audit_ja.md) | R1〜R9の証拠と判定範囲 | プロトコル指紋対象。当時の本文を保持 |
| [実API実験の開始条件と永続保存](method_live_launch_ja.md) | 手動実行、公開結果、raw artifact、終了確認 | 実行前に確認。現在の成績は最新結果を参照 |

**プロトコル指紋に含まれる文書は、進捗表示のために書き換えない。**
上の2文書に加え、下記のv2.4監査とv2.5修正記録も対象となる。
対象一覧は[`study_protocol.SOURCE_FILES`](../hiergoal/study_protocol.py)に定義され、
`.github/workflows/method-study.yml`も含む。本文中の版・実行予定・未確認事項は作成時点の記録として読み、
現在地は[旧method結果](results_20261126_ja.md)で確認する。
仕様を変更する際は、新しいソース指紋とmanifestを持つ実験として扱う。

## 3. 歴史的な監査・修正・実行前検証

次の資料は、変更の理由と当時の検証を保存した記録である。
記載されたテスト件数や準備完了を、現在の実モデル性能の根拠にはしない。

| 文書 | 対象版・役割 |
|---|---|
| [実行前検証記録](method_study_readiness_ja.md) | v2.1のオフライン検証と準備状況 |
| [追加再監査](method_reaudit_v2_1_ja.md) | v2.1での指摘、修正、回帰検証 |
| [Pilotの再計画対象の修正](method_pilot_fix_v2_2_ja.md) | v2.2の実行と再生の不整合修正 |
| [Mechanismの計画形式と重複入力の修正](method_mechanism_fix_v2_3_ja.md) | v2.3のスキーマと入力構成の修正 |
| [9要件の再監査と修正](method_reaudit_v2_4_ja.md) | v2.4の監査・有限基準。プロトコル指紋対象 |
| [Scale実験の再開修正](method_resume_v2_5_ja.md) | v2.5の計画順序再生・HTTP診断・継続方針。プロトコル指紋対象 |

対応するmanifest、オフライン結果、旧実行の診断資料は[実験アーカイブ](../experiments/README.md)に残す。
旧結果を現在の仕様で上書きせず、実行時のソースと条件を対応させる。

## 4. 初期Hermes実験の経路

現行の比較研究はHermesを必須としない。以下は外付けHermes制御器の仕様と運用を確認する資料である。

| 文書 | 内容 |
|---|---|
| [Hermes / OpenAI API実験のCI手順](ci_experiments_ja.md) | 導入、接続確認、pilot、benchmark、結果回収 |
| [初期Benchmarkプロトコル](benchmark_protocol_ja.md) | 同じCSV台帳課題の4欠陥条件×2反復、比較なしの観察 |
| [Issue #156054への対応](issue-156054-conformance.md) | 外付け実装と原提案の機能範囲、未実装のnative統合 |
| [OpenCode Free ACP研究プロトコル](protocol_ja.md) | 初期の任意バックエンドと固定課題の仕様 |
| [独立再監査 — 2026-11-18](re-audit-2026-11-18.md) | 初期実装への指摘と当時の検証状況 |

初期の実Hermesの実行結果は[旧method結果](results_20261126_ja.md)から辿れる。
Hermesのnative `/goal`・Kanbanへの統合や、OpenCode経路の実証結果と同一視しない。

## 5. 結果を読むときの区別

- **オフラインの成功：** 装置・採点・再生の検査。モデルの性能測定ではない。
- **試行のPASS：** その課題・予算での最終採点合格。比較優位とは別。
- **監査のPASS：** 記録された条件・遷移・結果の整合性。手法の有効性とは別。
- **有限基準のPASS/FAIL：** 事前指定した範囲の判定。任意課題への一般化ではない。
- **UNCERTAIN：** 証拠不足や対象外など、判定を確定できない状態。勝手に成功や失敗へ変換しない。

[リポジトリの入口へ戻る](../README.md)

## 最新の結果と先行系列

[replication：固定計画の助言表示を比較した最終実験](../experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1/README_ja.md)。
3,646実API要求で全480行が完了し、事前の+15ポイント改善基準はFAIL。元の失敗・raw evidenceを保持する。

[先行factorial：候補表示と実行ゲートの切り分け](../experiments/goal-progression/live-factorial-v0.1/run-47435726266-attempt-1/README_ja.md)。
113実API要求、全15行を完了。表示条件に沿った成功差1課題、実際のゲート拒否0、一般的優位性は未確定。

[v0.3：自己生成した具体目標の認識・改訂・実完遂と、主比較の負の結果](../experiments/goal-progression/live-v0.3/run-47429696658-attempt-1/README_ja.md)。119実API要求。原データ・装置の仕様伝達不足・未解決点を含む。

v0.3とfactorialの232要求・562,245 tokenは既に終了した先行承認系列。
replicationはユーザーの新たな許可による別の事前固定実験であり、成功率を版間で合算しない。

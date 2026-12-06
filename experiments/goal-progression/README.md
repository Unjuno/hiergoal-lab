# Goal progression — 現行研究系列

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

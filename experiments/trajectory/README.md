# Trajectory Lab — 実行・証拠の索引

## 現在の結果：v0.4（2026-12-04 JST）

[初回screenの実結果と元記録](live-v0.4/run-47232186869-attempt-1/README_ja.md)：
Lunaの実APIを5回使用し、Eの2課題はともに成功、不正buildは0件。
凍結規則による判定は **CEILING**。評価には進まず、中間制御の追加効果は未測定。

[課題受入検査の修正](challenge-repair-v0.1/README_ja.md)では、旧6課題の更新回避経路を検出し、
構築済みチェックポイントで実効的な更新を回避できない修正候補をオフライン検査する。
追加のモデル実行はなく、有効性や実モデルでの識別力を確認したものではない。

[v0.4の実験設計・実行手順](v0.4/README_ja.md) と
[専用workflow](https://github.com/Unjuno/hiergoal-lab/actions/workflows/trajectory-v04.yml)。
自然な依存関係違反が提案された同じ状態から、最終ゲートのみのEと中間ゲート付きCを比較する。
開発2課題・評価4組、Luna / low固定。通常pushはAPIなし。
screen最大8要求、適格なら別の明示起動でevaluation最大28要求。
装置検証・凍結準備・初回screenは完了。上記の結果と、実モデルの追加効果を区別する。

以下のv0.3起動規約・凍結ファイルは旧版の記録として保持する。

## 旧版：v0.3 — GitHub Actions

## 位置づけ

元のローカル凍結パッケージ29ファイルを [v0.3/](v0.3/) にバイト単位で保存。
復元用 [original.zip.b64](v0.3/original.zip.b64) を base64 -d すると元ZIP
(SHA-256 11aa1b3cdd8b3148e8700f0a73c0773cc67bc416e4ff4c61a6c716143c0c298b) が得られる。
既存の controlled-recovery、旧実験と凍結条件は変更しない。
[理論](v0.3/theory_ja.md)、[全結果と限界](v0.3/report_ja.md)、[元の実行説明](v0.3/README_ja.md)を併読。

## 起動

[Trajectory Lab v0.3](https://github.com/Unjuno/hiergoal-lab/actions/workflows/trajectory-v03.yml)
の Run workflow で branch main を選ぶ。

| mode | API要求上限 | 実行 |
|---|---:|---|
| prepare (既定) | 0 | 38凍結テスト＋CIアダプタテスト、900条件の再現、後向き監査、manifest照合 |
| screen | 18 | 非制約A、6課題だけ。screen_run_idは空 |
| evaluation | 72 | 別の6課題・A/B/C/Eの24割当。正常終了・永続保存済みの適格screen run IDを指定 |

既存の repository secret OPENAI_API_KEY を使用。キー設定の変更は不要だが
有効性は実推論まで不明。gpt-6-luna、reasoning low、batch 1、各試行3要求、
12操作枠、観測12,000 tokens停止閾値、最大出力1,200を変更しない。
トークン閾値は厳密な課金上限ではない。Dの実API評価は許可していない。

通常push・prepareは推論しない。screenとevaluationは所有者のmainへの明示dispatch、
初回attempt限定。各phaseで先行dispatch又は永続記録が存在すれば拒否する。
CI事故でも同一phaseを自動再試行しない。Re-run jobsは禁止。
この追加のCI起動制約は研究不正防止・費用制限のためで、凍結課題や評価基準は変えない。
GitHub側履歴・保存記録が削除される場合にまで完全な一回性を保証するものではない。
screen不適格なら終了し、evaluationへ進まない。適格でも自動起動しない。

## 結果の確認・保存

study jobはread権限、OpenAI secretは推論stepのみに渡す。
非推論jobで凍結版ソフトウェアを使って意味再生監査し、途中停止・未実施も保持。
安全なファイル名、サイズ、資格情報パターン、SHA-256を確認したデータだけをartifactとし、
独立したpublish jobが `experiments/trajectory/live-v0.3/run-<id>-attempt-1/` へ追記する。
publish jobはOpenAI secretを受け取らず、モデル出力をコードとして実行しない。
credential-like内容の検出時は公開を停止する。公開用フィルターは任意の秘密情報を
完全に検出する保証ではない。全課題は合成データに限定する。

`receipt.json` がrun・commit・phase・ファイルSHAを対応づける。
`ci-audit.json` は元traceの再生結果。通信障害や途中traceは成功として扱わない。
適格性判定にはscreen workflow全体の成功、保存記録の整合、凍結されたscreen_ruleの成立を要求。
保存したハッシュは提供者署名ではない。小規模パイロットから有効性PASSは出さない。

# HierGoal Trajectory Lab v0.3

2026-11-29 JST。APIなしの理論・機構検証と、実モデル探索的パイロットの起動準備。Python 3.13.5標準ライブラリのみ。外部依存なし。旧v0.1/v0.2は変更しない。実験は人工版管理環境であり、実LLMでの有効性は未検証。

## 成果物

- `theory_ja.md`：3命題の完全証明、変数表、次元確認、既存研究との境界。
- `report_ja.md`：全結果の解釈、否定的結果、H/T/D/C/U、API移行基準。
- `protocol.json`, `FROZEN.sha256`, `LIVE_MANIFEST.json`：900セル計算前に固定した条件、ソース、実モデル課題と予算。ローカル凍結であって外部登録の証明ではない。
- `lab.py`, `offline.py`, `test_lab.py`：版付き環境と圧縮遷移、到達性検査と厳密前向き計算。
- `audit.py`：結果生成後に追加した後向き再帰の数値照合。遷移・提案定義は共有。
- `live.py`, `test_live.py`：モデルのバッチ操作、停止・使用量・保存・意味再生監査。テスト用の応答は一時ファイルのみ。
- `results/v0.3/`：900全セル（厳密値JSON、表示CSV）、75到達性ケース、全比較・実行情報。`results/`に監査・テストログ・準備済み実モデルmanifest。

## API不要の再現

```bash
sha256sum -c FROZEN.sha256
python3 -m unittest -v test_lab test_live
python3 offline.py --output results/reproduction
cmp results/v0.3/exact.json results/reproduction/exact.json
cmp results/v0.3/reachability.json results/reproduction/reachability.json
python3 audit.py
python3 live.py prepare --output results/prepare-new
```

`audit.py`は既存exact.jsonを検査するための事後監査器。新規実験は必ず別ディレクトリに出力し、古い結果を上書きしない。`python -O`は禁止（監査assertを無効化するため）。`PARENT.sha256`は元コンテナにある過去の2アーカイブの照合記録。移動先では対応する旧アーカイブを用いて指紋を比較する。

## 実APIを開始する場合のみ

このリリースではまだ実行していない。新規環境で有効なOPENAI_API_KEYを安全に環境変数に設定すること。キーをファイル、チャット、記録に入れない。実モデル識別子は旧実験のgpt-6-lunaを固定したが、提供側の現在の利用可能性は未確認。別モデルへの暗黙の代替をしない。

```bash
python3 live.py screen --output results/live-screen-01 --approve-paid-api
python3 live.py verify --output results/live-screen-01 --split screen
```

最大6課題×3要求=18要求。`summary.json`の`screen_eligible`がtrueかつ完全な監査済みの記録がある場合だけ、次を独立して明示起動できる。falseなら追加比較は停止し、その結果を保持。成功したり失敗したりするまで引き直さない。

```bash
python3 live.py evaluation --output results/live-evaluation-01 --screen-evidence results/live-screen-01 --approve-paid-api
python3 live.py verify --output results/live-evaluation-01 --split evaluation
```

評価6課題×4腕×3要求=最大72要求。準備・verifyは推論を行わない。各試行12操作枠・最大3要求・観測トークン12,000停止閾値・各出力1,200上限。HTTPエラー/不明応答でバッチ停止、再送なし、全未実施枠を残す。応答後の閾値超過は課金済みの可能性があり、金額上限を保証しない。タイムアウトはsocket timeoutと応答前後の時間チェックで、厳密な全通信wall time上限ではない。プロセス強制終了時は途中traceを保持して監査不完全として扱い、再開・再送しない。時間停止の判定は監査で独立に再構成できない。保存ハッシュは改変の照合手段であり、提供者署名ではない。Dの実API実験は許可していない。

モデルへの制約と最終検査の差を計測する探索的検証であり、研究全体の本試験ではない。評価課題は同じグラフテンプレートの別ラベル・更新条件で、統計的外的妥当性に限界がある。スクリーニング停止条件はあらかじめ選んだ診断規則で、検出力の保証ではない。実LLMの有効性判定はUNCERTAINのまま。

GitHubの既存ワークフロー・APIキー設定は変更していない。この版をGitHub Actionsで起動する設定はまだ追加していない。ローカルの上記CLIは準備・模擬応答・監査まで検証済みで、実サービス応答だけが未確認。

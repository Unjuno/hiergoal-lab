# Budget-aware gate v0.1：原応答からの独立再解析

## 1. 目的と実行範囲

このディレクトリの4本は、保存済みの実API応答を独立実装で再生し、集計・日本語報告・図を作るための分析プログラムである。**分析による新しいLLM/API呼出は0件**であり、`OPENAI_API_KEY` は不要。モデルを再実行して同じ応答を得ることではなく、同じ原証拠から同じ判定・集計を得る再現を目的とする。依存パッケージのインストールにはパッケージ配布元への通信が必要になり得るが、モデルAPIを呼び出さない。

| ファイル | 役割 | 主な出力 |
|---|---|---|
| `independent_prior_audit.py` | 旧pilot・64課題追試・checkpoint forkの3原ZIPを独立再生 | `prior_evidence_audit.json` |
| `independent_new_audit.py` | 今回の原ZIPから公開表・状態遷移・容量・根目標・撤回・統計・費用を独立照合 | `audit.json`、`failure_analysis.json`、`interventions.json`、`findings_ja.md` |
| `build_budget_report.py` | 新旧監査と原集計を照合し、日本語報告・集計CSVを生成 | `report_ja.md`、`trials_summary.csv`、`comparisons.csv` |
| `plot_budget_results.py` | 実データ監査済み集計を可視化 | `results.svg`、`results.png`、`results.pdf` |

独立監査は凍結した実験実行器をimportしない。監査の `PASS` は原証拠との整合性を意味し、研究仮説が支持されたという意味ではない。仮説の判定は別フィールド `primary.decision` の `PASS` / `FAIL` / `UNCERTAIN` を読む。

実行記録：[GitHub Actions run 47764296532](https://github.com/Unjuno/hiergoal-lab/actions/runs/47764296532)。実験ソースはcommit `87f40503dd34ce2e59a2d89e1c146a9274eb930e` の `experiments/goal-progression/budget-aware-gate-v0.1/` に固定されている。分析と成果物を後から追加するcommitは、凍結済みの実験ソースや原応答を書き換えるものではない。

## 2. 確認した依存環境と実装前提

| 項目 | 独立分析で実際に確認した値 | 役割・前提 |
|---|---|---|
| Python | CPython 3.12.16 | 標準ライブラリのJSON・ZIP・整数演算・時刻・CLI |
| NumPy | 2.3.5 | 公開配置の独立総当たり計算、分位点集計 |
| SciPy | 1.17.0 | 独立な二項分布の確率・beta分位点による区間再計算 |
| Matplotlib | 3.10.8 | 静的なPNG・SVG・PDF作図 |
| 作図backend | `Agg` | GUI・ディスプレイ接続不要 |
| 図の既定フォント | `DejaVu Sans` | 英語ラベルで出力。図はローカル環境のフォント描画に依存する |
| モデル実行器 | Python標準ライブラリ | この分析用requirementsを実API実行器へ追加する必要はない |

`requirements.txt` は実測した直接依存のバージョンを固定する。推移依存・wheelハッシュ・OS/BLASの完全なlockではない。再解析した環境のPython・NumPy・SciPyバージョンは新監査の `runtime` に記録される。浮動小数の微小差に対する照合許容幅は監査ソースに明示されており、整数の成功数や原JSONのhashを丸めて照合するものではない。PNG/PDF/SVGの完全なbyte一致は、フォント・ライブラリ・メタデータに依存するため再現目標に含めない。

以下はLinux/macOSのシェルで、**リポジトリのルートから**実行する。成果物を含む `experiment/budget-aware-gate-v01` ブランチを取得した状態を想定する。作業中の別ブランチをこの手順が自動で切り替えることはない。

```bash
python3.12 -m venv .venv-hiergoal-analysis
.venv-hiergoal-analysis/bin/python -m pip install -r experiments/goal-progression/budget-aware-analysis-v0.1/requirements.txt
```

`python3.12` が別のパスにある環境では、そのCPython実行ファイルを指定する。以降も同じ仮想環境を使い、Pythonの `-O` オプションや `PYTHONOPTIMIZE` は有効にしない。独立監査には証拠を検査する `assert` が含まれるためである。

## 3. 必要な原証拠

| 実験 | リポジトリ内の入力ZIP |
|---|---|
| 旧64課題追試 | `experiments/goal-progression/live-cap-replication-v0.1/run-47721382223-attempt-1/evidence.zip` |
| 旧checkpoint fork | `experiments/goal-progression/live-gate-fork-v0.1/run-47729967490-attempt-1/evidence.zip` |
| 旧coupled pilot | `experiments/goal-progression/live-coupled-information-v0.1/run-47709853065-attempt-1/evidence.zip` |
| 今回のbudget-aware比較 | `experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1/evidence.zip` |

各ZIPはGitHub Actionsから取得した原アーカイブのbyte列を保持する。旧ZIPのファイル名は公開時に `evidence.zip` となるが、監査の引数は実ファイルのパスを渡せる。内容を展開・再圧縮するとZIP全体のSHA-256が変わるため、旧ZIPを再圧縮して代用しない。

原ZIPがまだない、ダウンロードが不完全、または最終 `trials.json` がない場合は、正常な実測報告を生成できない。保存済みの部分証拠を成功した完全実験として置換せず、入力不足または未完を記録する。

## 4. 再解析の正確なCLI

出力先 `reproduce-budget` は解析用の新しいディレクトリ名の例である。以下の新監査ディレクトリと報告ディレクトリは上書きを拒否する。再度実行する場合は、新しい出力ディレクトリ名を使う。

### 4.1. 旧証拠3本の独立監査

```bash
.venv-hiergoal-analysis/bin/python experiments/goal-progression/budget-aware-analysis-v0.1/independent_prior_audit.py \
  --replication experiments/goal-progression/live-cap-replication-v0.1/run-47721382223-attempt-1/evidence.zip \
  --fork experiments/goal-progression/live-gate-fork-v0.1/run-47729967490-attempt-1/evidence.zip \
  --pilot experiments/goal-progression/live-coupled-information-v0.1/run-47709853065-attempt-1/evidence.zip \
  --output reproduce-budget/prior_evidence_audit.json
```

旧監査はZIPのSHA-256・CRC、応答IDの重複、元応答からの行動、遷移、終端容量、fork選択・同一入力条件を確認する。旧追試の負の判定や旧pilotの出力上限によるincompleteはそのまま保持する。

### 4.2. 今回の原応答の独立監査

```bash
.venv-hiergoal-analysis/bin/python experiments/goal-progression/budget-aware-analysis-v0.1/independent_new_audit.py \
  --archive experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1/evidence.zip \
  --output reproduce-budget/new_audit \
  --expected-manifest c7bfbe43354fce361529c492d43a9fc1a40f204e52599681b85d4f3c01965c20 \
  --exclusions experiments/goal-progression/budget-aware-gate-v0.1/exclusions.json
```

正式な分析では `--expected-manifest` と `--exclusions` を省略しない。後者を渡すことで、過去の88公開表と新192公開表の重複ゼロも確認する。報告生成器はこの重複確認が未実施の監査を受け付けない。

新監査が行う主な検査は次の通り。

- 公開表・隠れた抽選・凍結slot・全モデル設定とhashの一致。
- 元API応答の解析、原入力の再構築、全記録状態・物理容量・根目標の独立再生。
- A/Bの同一撤回規則、zero-slackでの拒否ゼロと入替再生。
- 有効応答IDの重複なしと、全応答が記録された軌道で使用されること。
- 主要p値・個別比較区間・全成功数・usage・最終費用台帳の独立計算。
- 全FAILについて、真の費用を使った評価専用の理想到達可能性を各状態境界で計算。

最後の検査は後知恵の評価用探索であり、隠れた正解をLLMやゲートへ渡す処理ではない。

### 4.3. 原ZIPからsummaryだけを読み出す

報告生成器には原集計JSONも渡す。以下は原ZIPを変更せず、その中の一つの `summary.json` だけを取り出す。ZIP内の任意パスを一括展開しない。

```bash
.venv-hiergoal-analysis/bin/python - <<'PY'
import json
import zipfile
from pathlib import Path

archive_path = Path('experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1/evidence.zip')
output_path = Path('reproduce-budget/summary.json')
if output_path.exists():
    raise SystemExit('Refusing to overwrite an existing summary.json')
with zipfile.ZipFile(archive_path) as archive:
    names = [name for name in archive.namelist()
             if name == 'summary.json' or name.endswith('/summary.json')]
    if len(names) != 1:
        raise SystemExit('Exactly one summary.json is required')
    payload = archive.read(names[0])
    json.loads(payload)
output_path.parent.mkdir(parents=True, exist_ok=True)
output_path.write_bytes(payload)
PY
```

### 4.4. 日本語報告・集計CSVを生成

```bash
.venv-hiergoal-analysis/bin/python experiments/goal-progression/budget-aware-analysis-v0.1/build_budget_report.py \
  --audit-dir reproduce-budget/new_audit \
  --summary reproduce-budget/summary.json \
  --prior-audit reproduce-budget/prior_evidence_audit.json \
  --output reproduce-budget/report
```

出力は次の3本。

| 出力 | 内容 |
|---|---|
| `reproduce-budget/report/report_ja.md` | 読める完全な報告。主要判定、全群、失敗分解、費用、理論、旧証拠、限界を含む |
| `reproduce-budget/report/trials_summary.csv` | モデル×条件×群の集計16行。個々の軌道の行ではない |
| `reproduce-budget/report/comparisons.csv` | 対応付き比較20行。主要／副次の区分付き |

報告生成器は独立監査と原集計を再照合し、原ZIPまたは隣接requestsディレクトリから応答IDも再確認する。そのため、監査だけを別のPCへコピーして原ZIPを削除すると動作しない。監査・報告を同じリポジトリルートから続けて実行するか、移転先の原ZIPを使って監査を再生成する。

### 4.5. 同じ独立監査から作図

```bash
.venv-hiergoal-analysis/bin/python experiments/goal-progression/budget-aware-analysis-v0.1/plot_budget_results.py \
  --audit reproduce-budget/new_audit/audit.json \
  --output reproduce-budget/report
```

`results.svg`、`results.png`、`results.pdf` を報告と同じディレクトリへ出力する。図はLuna/Sol、tight/zero-slackを別パネルにし、主要B−Dの差と保守的95%区間を示す。未確定・未実行がある場合の成功率の分母は割当済み全軌道であり、完了軌道だけの分母へ置き換えない。

## 5. MOCKを実測に混ぜない

準備時のMOCKは、応答パーサ、異常停止、費用予約、監査の動作を検査するための合成fixtureである。実LLMの性能測定ではない。

- 新監査の `--allow-mock` はfixture検査専用である。正式な上記CLIには付けない。
- MOCKの応答IDは `OFFLINE_MOCK_...`、実API原記録の応答IDは `resp_...` と区別される。
- MOCKを許可して監査しても、結果は `MOCK_ONLY` となり `PASS` にはしない。
- 報告生成器は `audit.status == PASS` を要求し、原応答IDも読み直す。MOCKを渡すと報告・CSVを作る前に拒否する。
- 作図も `PASS` の監査だけを受け付ける。MOCKのラベルや監査JSONを書き換えて実測として扱わない。

`resp_` という形式だけが実API呼出を暗号学的に認証するわけではない。GitHub実行記録・原ZIP・固定hash・使用量・内部整合性を合わせた証拠であり、第三者による課金照合や提供者署名の検証ではない。

## 6. 凍結したhashと原証拠

### 6.1. 今回の実験

| 対象 | hash / commit |
|---|---|
| 固定source commit | `87f40503dd34ce2e59a2d89e1c146a9274eb930e` |
| runner Git blob SHA-1 | `a1af2622a582bd5cfb9e8e76e81d8db5b7594d91` |
| protocol Git blob SHA-1 | `d9ead0b4fb1251bf6974c41fd6e5c8a82c76dbae` |
| exclusions Git blob SHA-1 | `f420e08036c5259a1fb188791317ad3e0f177495` |
| 基底runner Git blob SHA-1 | `528ee64525674d8fe802dbdb2e4aa781cb963c92` |
| workflow Git blob SHA-1 | `1d042be6f01b83fbfa16594c4ea77fb38adf867c` |
| manifest canonical JSON SHA-256 | `c7bfbe43354fce361529c492d43a9fc1a40f204e52599681b85d4f3c01965c20` |
| cases canonical JSON SHA-256 | `6a23f0e5147faa8206974683168963e03d20e33a221bb781b548c2670b77946d` |
| slots canonical JSON SHA-256 | `e891e1088aa8e1fcf54a33c5847bfa656ccbe148d472d12b9eda15a4d7248d84` |

Git blobのSHA-1はファイルbytesだけのSHA-1ではなく、Gitのblobヘッダを含む識別値である。canonical JSONのSHA-256も整形済みJSONファイルbytesのhashとは区別する。正規化は各分析ソースに実装されている。

今回の原ZIP全体のSHA-256とbytes数は、ダウンロードした実ファイルから新監査の `source.sha256` と `source.bytes` に記録する。未取得の原ZIPに仮のhashを埋めない。報告生成器はその原ZIPを再読して監査時hashとの一致を確認する。

### 6.2. 旧原ZIPのSHA-256

| 実験 | 原ZIPのSHA-256 |
|---|---|
| 旧64課題追試 | `eddac8bb3eef8949231a4b5ef9329ae6cfa99a86597009bb0892d607832fbaf4` |
| 旧checkpoint fork | `88d771d0324d3b8b80484b57ad927ee86682e35628510333e2657dc611441935` |
| 旧coupled pilot | `89afa88cb7ddc431ae45fd1028b29d41bda2af7b221f313df4d696585624e83f` |

旧データの成功・失敗は新結果によって書き換えない。旧forkは13課題14状態の条件付き比較で、追加1要求を与えるR+は同資源比較ではない。旧pilotのincompleteも記録から除外しない。

## 7. 主解析の範囲と判定の読み方

事前割当はLunaの新規192課題（tight 128、zero-slack 64）×4群、Solの事前指定32課題（各条件16）×4群、合計896軌道である。Solは同じ課題の再測定なので、Lunaと独立の新規課題を増やしたと数えない。

| 項目 | 固定した意味 |
|---|---|
| 主要比較 | Luna / tight / B−Dのみ |
| 統計仮説 | Bの根目標成功確率がDより高いという正差 |
| 実務の運用基準 | 観測した成功率差が5パーセントポイント以上 |
| PASS | 主要枠完遂・各群の非completed率およびparse無効率各5%以下・費用前提適合の上で、観測差5 pp以上かつ片側exact McNemar p値0.05以下 |
| FAIL | 同じ前提条件が成立し、差の保守的95%区間の上限が5 pp未満 |
| UNCERTAIN | 上記以外、主要未完、品質不良、記録された予約／費用前提の違反 |
| 副次比較 | B−A、A−S、その他の比較、全zero-slack、全Sol。記述・探索として扱う |

PASSは「正差の検定を通過し、観測差が実務閾値を満たした」という運用上の判定であり、母効果が5 pp以上であることの95%下限保証ではない。FAILも、正の小効果の不存在や全環境での無効性を意味しない。

対応付き区間は勝ち率・負け率のClopper–Pearson区間について四つの片側裾を各0.0125とし、差の保守的95%区間を作る。副次区間は比較ごとの周辺区間であり、全比較同時区間ではない。効果を見て主要比較・閾値・標本数を変えない。

原典：

- Clopper & Pearson (1934), [DOI: 10.1093/biomet/26.4.404](https://doi.org/10.1093/biomet/26.4.404)。
- McNemar (1947), [DOI: 10.1007/BF02295996](https://doi.org/10.1007/BF02295996)。

## 8. 解釈と再現の限界

**課題の範囲。** 本研究は外部の有限探索で選択した観測中間目標について、固定助言S、固定強制D、予算撤回助言A、予算撤回強制Bを比較する。モデル自己生成目標一般・階層型エージェント一般の優越を実証するものではない。B−Aの副次差から強制固有利益を確認したとは断定しない。

**理論の範囲。** 今回のBの未緩和・選択観測未達の到達可能状態では配置が空であり、選択観測後に全公開世界へ対応する固定配置が存在する。この構造のもとでは、Bが拒否した直後にも予算内の成功政策が残る。実際のLLMがその政策を選ぶ保証ではない。任意の既存配置や複数段階の目標へ広げる場合、移設費用を落とした単純下限は不十分になり得る。完全証明は `docs/budget_aware_gate_theory_ja.md` を参照する。

**モデル・ハードウェア。** 実APIの設定はreasoning low、最大出力4,096 tokens、service_tier default、1要求1操作、最大8軌道並列。提供側のHW・クロック・内部batchは未観測であり、応答時間から純粋なモデル計算速度を推定しない。分析・図の中央値と範囲には通信・待機時間が含まれる。

**課金。** 標準費用と入力に1.25係数を掛けた保守計上はusageと固定単価による推計であり、確定請求・残高・失効前クレジットの充当額ではない。価格根拠は実験プロトコル内の公式URLを参照する。独立監査は要求ごとの予約条件と最終台帳を照合するが、原証拠には時刻付きの全並行入場台帳がないため、すべての瞬間の予約額を外部証拠だけで再構築したとは称さない。

**証拠の強さ。** 保存された受理候補について乱数列と公開値表を再生するが、記録以前に候補が一つも省略されていないことの独立証明とは区別する。内部の別実装による再生であり、第三者認証ではない。有限標本・LLM応答揺らぎ・モデルalias変化・狭い環境分布という不確かさは残る。

## 9. ERROR CHECK と次に考える問い

正常な再解析では、旧監査と新監査が整合性 `PASS`、報告生成時にも原summaryと監査が一致し、MOCK・重複ID・固定hashの差異が拒否される。一方、研究の主要判定はデータから再計算された値をそのまま表示する。整合性検査がPASSでも、研究仮説のFAILやUNCERTAINをPASSへ書き換えない。

制御工学の到達可能性、逐次意思決定の観測費用、ソフトウェアエージェントの限られた操作回数という三分野へ転用する際にも、まず費用構造と観測の十分性を明示する必要がある。

**自分で考えるための問い：外部で選んだ中間目標に付いている今回の限定保証を、LLM自身が生成・修正する中間目標にも付けるには、公開情報からどの証明を検査すべきか。**

## 10. 保全・概要更新用の補助プログラム

`build_budget_overviews.py` は実監査済みの結果を既存の概要4文書へ追加する保守用プログラムである。`--audit` に新監査JSON、`--sources` に元文書をリポジトリ相対パスで保存したディレクトリ、`--output` に新しい出力先を渡す。元本文を保持し、挿入箇所と変更前後のhashを記録する。GitHubへの書込みやモデル呼出は行わない。

`archive_and_reproduce.py` と `archive_plan.json` は、この研究の原ZIP6本を一度だけ保全する専用Actions workflow用である。既知のartifact ID・byte数・SHA-256を照合し、既存ファイルへの上書きを拒否する。原ZIP6本の保全に加え、旧3実験と今回1実験の独立再計算を行う。依存導入と証拠のGit commitは専用workflow側で行い、追加のLLM/API要求は0件である。通常の再解析には第4節の手順を使う。

# 自己選択目標と選択的強制：API追加なしの再現

このディレクトリは、事前固定した実LLM試験の保存証拠を解析するためのものです。解析・図表生成・証拠復元ではモデルAPIを呼びません。新しい有料実験の再送を行うものではありません。

## 1. 凍結した試験

- 実行: [47808224612 / attempt 1](https://github.com/Unjuno/hiergoal-lab/actions/runs/47808224612)
- 実行ソース: `fa3f21075acf31276fa0280d59340822d667a006`
- 実験・独立監査コード: [selfgoal-selective-v0.1](../selfgoal-selective-v0.1)
- [事前プロトコル](../selfgoal-selective-v0.1/protocol_ja.md)
- [変数表・完全証明・反例](../selfgoal-selective-v0.1/theory_scope_ja.md)
- [結果と原証拠の保存先](../live-selfgoal-selective-v0.1/run-47808224612-attempt-1)

固定識別子:

| 対象 | SHA-256 |
|---|---|
| manifest | `af81e5095090953dbbda10bb6f0550a674fd6a56e8e0738b8e65b3ab2652c399` |
| 512 cases | `429565ee309e2f9ccb594f94b275d699b218f3ebb219d65786821da58b20df0d` |
| 全候補台帳 | `b737e457b343ca983cb2740fee22d90e47b50fb981e3a92abef3b24eb8dcbee3` |
| 実行枠・診断順序 | `55a90d0985ba66ca12e543cf7c86163f8ed8ac8e664f83f1840a38efe449b3a4` |

実測結果は実行完了後の原証拠・監査・研究報告で確認してください。オフラインの `MOCK_ONLY` は装置検査用であり、実LLMの性能や実費の測定値ではありません。

## 2. 再現環境

保存用CIは Ubuntu 24.04、Python 3.13.5、NumPy 2.3.5、SciPy 1.17.0、Matplotlib 3.10.8 を固定します。提供側のLLMハードウェア・クロック・内部batchは未観測です。グラフのbackendは非対話の `Agg`、PDFのフォントはType 42です。図は英語表記、日本語の説明は研究報告に含めます。

```bash
python -m pip install -r experiments/goal-progression/selfgoal-analysis-v0.1/requirements.txt
```

生データの整数、応答ID、判定、資源台帳は完全一致を要求します。別実装による浮動小数の統計再計算のみ、絶対許容差 `1e-12` を使います。日時や解析環境の出所情報、PDFメタデータは再生成時に変わり得ます。原ZIPのバイト一致と、派生図表の数値一致を区別してください。

## 3. 原ZIPの復元と監査

以下はリポジトリのrootで実行します。`evidence.zip` が単体であればそのまま使えます。分割保存されている場合は、各partを同じディレクトリに揃え、新しい出力パスへ復元します。

```bash
python experiments/goal-progression/live-selfgoal-selective-v0.1/run-47808224612-attempt-1/reassemble_evidence.py \
  --manifest experiments/goal-progression/live-selfgoal-selective-v0.1/run-47808224612-attempt-1/evidence.zip.manifest.json \
  --output /tmp/hiergoal-selfgoal-evidence.zip

python experiments/goal-progression/selfgoal-selective-v0.1/independent_audit.py \
  --archive /tmp/hiergoal-selfgoal-evidence.zip \
  --output /tmp/hiergoal-selfgoal-audit \
  --exclusions experiments/goal-progression/selfgoal-selective-v0.1/exclusions.json \
  --expected-manifest af81e5095090953dbbda10bb6f0550a674fd6a56e8e0738b8e65b3ab2652c399
```

復元器は各partの長さ・SHA-256、連結後の長さ・SHA-256、ZIP CRCを検査します。既存の出力を上書きしません。独立監査は実験runnerをimportせず、全4,767候補、公開32世界、目標認定、control不採用、資源費用、全1,536枠、応答ID、物理遷移、主要判定を別実装で検査します。

## 4. 報告・CSV・図の生成

```bash
python experiments/goal-progression/selfgoal-analysis-v0.1/build_report.py \
  --archive /tmp/hiergoal-selfgoal-evidence.zip \
  --audit-dir /tmp/hiergoal-selfgoal-audit \
  --output /tmp/hiergoal-selfgoal-report \
  --run-id 47808224612 \
  --source-commit fa3f21075acf31276fa0280d59340822d667a006 \
  --source-blob e3920fdb5cd7d2ce6a827645063009bb948517a7 \
  --prior-budget-audit experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1/independent_audit.json \
  --prior-evidence-audit experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1/prior_evidence_audit.json
```

出力は日本語報告、出所と集計JSON、全ケース・軌道・応答・planner分類のCSV、主要比較・目標生成・費用・介入のPNG/PDFです。生成能力の初回成績、公開feedback後の採用、abstainを分けます。共有plannerを一度だけ数えた研究費と、A/Bそれぞれに帰属させたstandalone政策費も別に示します。

## 5. 判定と履歴の保存

`independent_audit.json` の整合性PASSと、研究仮説のPASS/FAIL/UNCERTAINは別です。初回の通信停止や費用停止も未実行枠ごと保持します。完全な監査・再現ができない場合は、原証拠を保全して未完を明記し、完成した研究結果を作りません。

`archive_and_publish.py` はGitHub内の専用保存workflowで、確定したartifact ID・SHA・長さを持つ `archive_recovery_plan.json` 一つだけを新規追加したcommitを受理します。固定branch・attempt 1・親commit・ソースhash・原証拠hashの照合を維持します。原ZIPが80 MiBを超える場合は分割し、既存の過去結果を変更せず、新しい結果ディレクトリだけを保存します。

初回の保存run `47826642743` は、トークンの文字種を過剰に制限した検査によりダウンロード前に停止しました。保存・commitは0件で、実験結果や原証拠には影響していません。旧 `archive_plan.json` は変更せず保持し、上記の新しい固定名で保存処理だけを再開します。認証値の形式は推測せず、制御文字を拒否し、curl設定の引用符・バックスラッシュをescapeして標準入力に渡します。認証値はログ・ファイルに保存しません。

`build_overviews.py` は、別保存した従来4文書のバイト列とSHAを検査し、新結果の節を追加します。追加節を取り除くと旧文書とバイト単位で一致することを確認するため、過去の負結果・未完記録・当時の解釈を置き換えません。

## 6. 解釈の範囲

B−Aは同じ目標・公開認定・助言・撤回・生成費から強制だけを変えた比較です。B−Fは目標生成の費用を含めた方法全体の比較です。10論理呼出・8 ticksという上限の共通性は、実tokens・実ドル・証明器のCPU計算量の同一性を意味しません。

「撤回」は中間目標を優先する明示的な助言欄を消し、Bでは以後の未達拒否を止め、履歴でinspectを任意と通知する操作です。初期計画の採用目標・採用経路・公開認定情報は `planning_information` に残り、この取扱いはA/B共通です。

対象は5ジョブの有限配置環境における、LLMが提出した0〜2ジョブの観測目標です。自然言語の任意の目標木や、任意の領域における階層制御の優位性を、この一試験から主張しません。

## 7. 事前の検出力計算

`design_power.py` と `design_power.json` は、プロトコル第7.2節の計画値を再現します。モデルの実測値ではありません。各比較について、独立同分布の対応結果を仮定した厳密な二項和です。両主要比較を同時に通過する確率には読み替えません。

| 記号・コード名 | 意味（日本語） | 単位（SI） | 定義 | 定義域・前提 | 型 |
|---|---|---|---|---|---|
| n | ケース数 | 1（件数） | 今回は512 | 正整数、固定 | スカラー |
| q | 二方法の成否が異なる確率 | 1 | 勝と敗の確率の合計 | 0より大きく1以下 | 確率 |
| delta | 母集団の成功確率差 | 1 | 勝確率から敗確率を引く | 0以上q以下 | スカラー |
| m | 成否が異なったケース数 | 1（件数） | nケースから生じるdiscordant数 | 0〜nの整数 | スカラー |
| first_win_count | 判定を通過できる最小の勝ち数 | 1（件数） | 観測差5ポイントと片側p値0.025の両条件を満たす最小整数 | 存在しないmでは寄与0 | スカラー |
| value | 一比較の検出力 | 1 | m別の条件付き通過確率を、mの出現確率で加重した和 | 0〜1、固定政策と独立標本を仮定 | 確率 |

導出は次のとおりです。成否が異なる確率と、成功確率差から、勝確率は両者の和の半分、敗確率は両者の差の半分になります。したがって、成否が異なった場合の勝確率は、勝確率をqで割った値です。まずmはn試行・確率qの二項分布に従い、mに条件付けた勝ち数もその条件付き勝確率の二項分布に従います。各mについて、観測差と帰無分布の上側p値の両条件を満たす勝ち数を求め、その条件付き上側確率を計算します。最後にmの二項確率で加重して全mについて足し合わせれば、全確率の法則から通過確率が得られます。

次元確認：個数から作る成功率差・確率・p値・検出力はいずれも無次元です。ここでの差0.05は5パーセントポイントであり、相対的な5%改善ではありません。真の差がちょうど5ポイントでは一比較の通過確率は約50%、10ポイントでは仮定したdiscordant確率0.1〜0.3の範囲で約98.23〜99.998%です。生成・実行・費用の停止確率を加えた全工程の完遂確率ではありません。

```bash
python experiments/goal-progression/selfgoal-analysis-v0.1/design_power.py
```

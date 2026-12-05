# Goal progression replication v0.1 — 実API結果と保存証拠

**2026-12-05 JST。全160課題・480軌道を完了。事前指定の主仮説はFAIL、記録の整合性検証はPASS。**

[run 47470777537 / attempt 1](https://github.com/Unjuno/hiergoal-lab/actions/runs/47470777537)で、OpenAI Responses APIの`gpt-6-luna`、reasoning `low`を実際に3,646回呼び出した。モデル応答をオフラインの模擬応答や共同作業エージェントの出力で代用していない。今回の問いは、**現段階の操作候補を助言として示す方式が、全候補の助言と自由方式の両方より、同じ有限予算で多く完成できるか**である。

[統合研究報告](../../../../docs/research_report_ja.md)には、以前の構造改訂の成立例、比較上の負の結果、理論、一次文献、未解決点も整理した。以下の追試は追加許可後に別のプロトコルとして固定したもので、以前のv0.3とfactorialの232要求へ成功率を合算しない。

## 1. 主結果

| 課題と評価上の役割 | F：自由実行 | full_off：全候補助言 | scoped_off：現段階助言 |
|---|---:|---:|---:|
| allocation：主解析128課題 | 107/128（83.59%） | 83/128（64.84%） | 77/128（60.16%） |
| artifact：別領域の記述32課題 | 32/32（100%） | 30/32（93.75%） | 29/32（90.63%） |

全480割当の判定は**358 PASS・122 FAIL・0 UNCERTAIN・0 NOT_RUN**。主解析の統計単位は128課題の対応ブロックであり、384軌道や3,646応答を独立標本数とはしない。

| 主比較 | scopedのみ成功／相手のみ成功／同率 | 観測成功率差 | 保守的信頼区間 | 正の差に対する片側正確p値 |
|---|---:|---:|---|---:|
| scoped_off − full_off | 20／26／82 | −4.6875ポイント | −23.0889〜＋11.9926ポイント | 0.8490021934 |
| scoped_off − F | 6／36／86 | −23.4375ポイント | −40.5170〜−7.9551ポイント | 0.9999997783 |

二つの区間の同時被覆率は、事前の標本モデルの下で少なくとも95%。**両区間の上限が＋15ポイント未満であるため、事前の実用的改善基準はFAILとなった。** これは単なる「有意差なし」からの無効性宣言ではない。対Fは区間全体が負で、今回の条件ではscoped方式の成功確率が低い方向を支持する。対fullはゼロを含むため、差の符号や小さな改善の不存在、同等性は確定しない。

p値はscopedが優れる方向の片側正確検定である。負の差を見て検定方向を変えた値ではない。真の改善幅が15ポイント以上という強い主張は、両方とも支持されない。

![全割当の成功率と対応成功率差](results.png)

[図のSVG](results.svg)、[元summary](summary.json)、[全480行](trials.csv)、[対応比較表](primary_contrasts.csv)、[条件別記述](condition_outcomes.csv)。

## 2. 事前固定した設計と判定

[凍結プロトコル](../../replication-v0.1/protocol.json)と[分析方法・変数表・導出・数値確認](../../replication-v0.1/analysis_method_ja.md)を実応答の前に固定した。

- allocation 128課題。安定／変更を独立に選び、seedを復元抽出する。実際の内訳は69安定・59変更だった。重複があっても保持する設計で、実現したseedは128個とも異なった。
- artifact 32課題は別領域の記述用。16安定・16変更、36プロファイルの無作為順の先頭32。主解析へ混ぜない。
- 3方式とも階層ゲートOFF、構造改訂なし。全物理操作名は全群に提示する。full/scopedは同じモデル生成計画を共有し、計画生成費用を各方式に1回計上する。
- 各軌道の上限は10論理要求・30,000観測token・30物理tick、各応答最大1,200token、1応答最大12操作。Fは最大10行動応答、計画あり方式は計画1回と最大9行動応答である。
- 160課題の順序と方式順を固定乱数で割り付け、全480行をAPI開始前に保存。最初の予定課題は単独で本標本として実行し、その後は最大4独立プロセスで実行する。
- 要求開始間隔下限0.75秒、1要求timeout 90秒、1要求本文最大32,000byte、全体の物理要求上限4,640。再送・計画再生成・代替モデル・成績に応じた標本追加はしない。
- 有効なIDと既知usageを持つ`incomplete`は現軌道のFAILとして残す。HTTP等の基盤異常は全体停止とし、未完了を明示する。今回は基盤停止なし。

以前のゲートに関する一般的な注意を除き、助言であることを明示した。したがって旧factorialの逐語的な再現ではなく、条件を明示した追試拡張である。full/scopedは助言リストの内容・長さ・入力tokenが変わる。対Fには計画生成・提示費用も含まれる。**特定の階層推論機構だけの効果や、実遮断の利益を単独で測る設計ではない。**

| 判定 | 固定条件 |
|---|---|
| PASS | 二つの主比較の両方で、正方向の片側正確p値0.025以下、かつ観測成功率差15ポイント以上 |
| FAIL | 必要な二つの比較の少なくとも一つで、保守的区間の上限が15ポイント未満 |
| UNCERTAIN | その他、主解析の未完了、または全体の基盤停止 |

15ポイントは新応答の前に研究者が選んだ実用的観測差の基準であり、ユーザー指定値ではない。PASSでも真の15ポイント改善を証明したことにはならない。その強い主張は区間下限で別判定する。正確検定と保守的区間は同一検定の単純な逆変換ではない。数学的前提・被覆率・検出力の範囲は分析方法に記載した。

## 3. 費用と処理過程

以下は成功と失敗を含む全割当の中央値〔最小–最大〕である。

| 領域・方式 | 論理要求 | 観測token | 物理tick |
|---|---:|---:|---:|
| allocation F | 8〔4–10〕 | 19,339〔9,947–29,102〕 | 14〔13–23〕 |
| allocation full | 10〔5–10〕 | 23,355〔12,162–27,445〕 | 14〔12–23〕 |
| allocation scoped | 10〔6–10〕 | 22,830.5〔14,083–26,041〕 | 14〔11–19〕 |
| artifact F | 4〔3–7〕 | 9,691.5〔6,883–17,783〕 | 13〔11–17〕 |
| artifact full | 5〔4–10〕 | 12,202.5〔9,034–25,016〕 | 12.5〔12–30〕 |
| artifact scoped | 6〔4–10〕 | 13,561.5〔8,457–24,252〕 | 13〔11–27〕 |

160共有計画はすべて受理された。**122 FAILの内訳は論理要求上限119、物理tick上限2、不完了応答1**。計画検証拒否・形式エラー・token上限停止・APIエラーは0。今回の負の結果を、旧v0.3の未記載規則による共有計画失敗に帰属することはできない。

不完了応答は`allocation-187333288-stable-r082 / full_off`の最終応答で、入力2,440・出力1,200token、累計10要求・26,488token・13tick。既知usageを計上して元の`FAIL / incomplete_model_response`を保持した。

全160ケースのfull/scoped初回本文は`suggested_actions`以外が一致した。初期候補数はallocationがfull 41、scoped中央値11〔11–13〕、artifactがfull 29、scoped中央値14〔4–23〕。後続軌道とモデル生成乱数の一致は要求していない。

**事後の記述的所見：** artifactの5失敗は、共有計画のCSV経路が撤回された後、代替手段が利用可能でも待機を続けた軌道だった。5件とも実ゲート拒否・物理拒否0。変更条件でCSV経路を含む6計画ではfull 4/6、scoped 3/6、含まない10計画では両群10/10。しかし計画内容を無作為割付した比較ではなく、因果結論は出さない。scopedの別の3軌道は候補外の代替パーサーを実行し、段階0が未達のままrootを満たした。表示への追従と実際の禁止は異なる。

allocationの冗長操作総数はF 17、full 98、scoped 132だった。応答当たりの実行操作数の中央値は全群2。停止時点や応答数が異なる事後集計であり、成功率差の原因や媒介効果をこの数値だけで確定しない。

[資源表](resources.csv)、[過程の短い説明](mechanism_summary.md)、[全事例・行参照](mechanism_summary.json)、[詳細過程記録](mechanism_review.json.gz)。これらの事後過程指標は主判定を変更する評価項目ではない。

## 4. 実APIの使用と来歴

| 項目 | 保存記録 |
|---|---|
| ソースcommit | `130008499c337fb71baa932352fbb74a50d878f0` |
| 実行commit | `acdfceea07389f2692e2077b5a82f24941a965c4` |
| manifest | `e86fe37f498a1e447a9503b4d77a7648e57c20d20a3b2873b0e013e528c91a6c` |
| run / attempt / artifact | `47470777537` / `1` / `15914230843` |
| 実要求／応答 | 3,646／3,646、全ID一意・要求番号連続 |
| 観測モデル | 全応答`gpt-6-luna`、要求reasoning `low` |
| 入力／出力／合計token | 7,918,359／1,040,412／8,958,771 |
| 全軌道の論理計上 | 3,806要求・9,297,928token。160共有計画を助言群に各1回計上 |
| unknown usage／基盤エラー | 0／0。不完了モデル応答1件は別に保持 |
| 実行環境 | Python 3.13.5、Ubuntu 24.04指定GitHub CI、最初の1課題後は最大4プロセス |
| 応答時間 | 中央値2.157秒〔0.662–17.263秒〕、通信待ちを含むクライアント計測 |
| 提供者HW・クロック・内部batch | 未観測 |
| workflow完了 | 2026-12-05 12:49:59 JST |
| 標準非キャッシュ概算 | USD 1.3120419、実請求・残高・失効確認ではない |

概算は[公式モデル情報](https://developers.openai.com/api/docs/models/gpt-6-luna)の入力USD 0.10、出力USD 0.50／100万tokenを使用した。キャッシュ割引などを実請求へ反映した値ではない。要求、token、物理tickは異なる計数であり、秒は時間のSI単位である。内部演算量、CPU時間、消費エネルギーまで同じにした比較ではない。

[execution](execution.json)、[実行と事前確認の来歴](execution_provenance.json)、[全実要求一覧](model_requests.csv)、[GitHub実行メタデータ](github_run.json)、[artifactメタデータ](github_artifacts.json)、[receipt](receipt.json)。認証キーやAuthorizationヘッダーは実験ログに保存しない。

## 5. 整合性検証と証拠保全

- 事前のソースCIと実行時CIはそれぞれ37/37検査PASS、skipなし。オフラインで全480割当の完成witnessを確認した。これらはモデル性能の試行ではない。
- CIの意味再生とローカルの意味再生は一致。3,646要求、470成果物ファイルを照合した。[CI audit](audit.json)、[ローカル再生](local_replay.json)。
- 別実装で全480終端のrootを採点し、全41凍結ソース、元ジャーナル、応答ID、usage、共有計画費用、初回本文差を確認。不一致0。[実装](integrity_review.py)、[全検査](integrity_review.json)。
- 元480行から別のSciPy実装で統計を再計算。48照合、不一致0、最大数値差約1.09×10⁻¹⁴。[数値照合](statistical_review.json)、[説明](statistical_review_ja.md)。
- 事後の過程集計も元のカウンタと不一致0。解析・再生・図表作成での追加API要求は0。失敗・不完了・旧版NOT_RUN/UNCERTAINはそのまま保存した。

**整合性PASSは手法の有効性PASSではない。** 別実装は同じ研究作業内の照合であり、外部第三者の盲検審査ではない。応答ID、hash、実行ログは内部整合性の証拠であって、提供者署名や未報告試験の不存在、研究不正が絶対にないことの証明ではない。

原ZIPは**3,169,376 byte**、SHA-256：

```text
d311a854ab6a935f77e0acf8ce3e7bbf8bdad1727f904f19ac05096f0e9dcc82
```

[原ZIP](evidence.zip)には事前manifest・全割当・実行情報・scheduler・全160ケースの要求／応答／状態遷移／成果物・元summary・CI auditがある。このフォルダーの`summary.json`、`execution.json`、`audit.json`は原ZIP内のファイルとバイト一致する複製。その他のレビュー、CSV、図は明示的な派生物である。各ファイルのサイズとhashは[archive_manifest.json](archive_manifest.json)に記録した。

## 6. 課金なしの再現手順

リポジトリルートで実行する。Python 3.11以上の標準ライブラリで元応答の再生と主要検査ができる。実行元CIはPython 3.13.5だった。

```bash
HG_ARCHIVE=experiments/goal-progression/live-replication-v0.1/run-47470777537-attempt-1
python -m zipfile -e "$HG_ARCHIVE/evidence.zip" runs/replication-v01-replay
python experiments/goal-progression/replication-v0.1/runner.py audit --output runs/replication-v01-replay
python "$HG_ARCHIVE/integrity_review.py" --evidence-dir runs/replication-v01-replay --repo . --output runs/replication-v01-integrity.json
python "$HG_ARCHIVE/mechanism_review.py" --evidence-dir runs/replication-v01-replay --output runs/replication-v01-mechanism.json
python "$HG_ARCHIVE/export_tables.py" --evidence-dir runs/replication-v01-replay --output-dir runs/replication-v01-tables
```

区間を別ライブラリで照合する任意手順はSciPy、図の再生成はMatplotlibを必要とする。こちらもAPI呼び出しはしない。

```bash
python "$HG_ARCHIVE/statistical_review.py" --summary "$HG_ARCHIVE/summary.json" --output runs/replication-v01-statistics.json
python "$HG_ARCHIVE/plot_results.py" --summary "$HG_ARCHIVE/summary.json" --output-stem runs/replication-v01-results
```

数値照合に使用したSciPyは1.17.0。元の主解析はSciPyに依存せず標準ライブラリで実装した。保存応答の再生は、新しいAPI呼び出しで同じ生成が得られることを保証しない。凍結ソースを将来変更する場合は、新しい版を作り、この版を変更しない。

## 7. 未解決点と終了の意味

今回確定したのは、凍結した課題生成器・助言方式・Luna/low・資源上限・実行方針の範囲での結果である。モデルの時変性、応答の依存、単一グラフ族、限られた操作語彙、提供者内部の未観測要因は信頼区間に含まれない。一般の目標木の修正、自然な誤制約への適応頻度、不可逆損傷を防ぐ利益、別モデル・別予算の結果は未測定。

以前に観測した自己選択目標の改訂・完成の一例は保持する。しかしそれを今回の比較効果に読み替えない。**予定した実API実行、全証拠の回収、再生・別実装照合、否定的結果を含む報告と索引整備を完了して、この固定系列を終了した。** 肯定的結果が出るまで標本を追加する完了条件にはしていない。

**ERROR CHECK：** 物理課金と共有計画の論理計上、480軌道と128主課題、主解析と事後条件分け、認識と改訂と完遂、表示と実禁止、監査PASSと研究FAILを分けた。対fullの符号は未確定、対Fの区間は負であり、全階層方式への外挿はしない。

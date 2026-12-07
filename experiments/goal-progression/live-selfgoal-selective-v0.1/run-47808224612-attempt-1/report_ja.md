# HierGoal 自己生成観察 goal と選択的強制：保存済み実 API データの研究報告

作成日時: 2026-12-07T22:15:17+09:00。実行 ID: 47808224612。

## 1. 〈本論〉結論と主張の範囲

事前登録規則の総合判定は **FAIL**。全主要枠完了: **True**、応答品質条件: **True**、予算前提: **True**。判定と研究工程の完了は別であり、負結果・不確定結果を含めて固定計画を終える。

全512割当を分母にすると、初回の LLM 提案で非空 goal が公開認定を通過したのは **150/512 (29.30%)**。診断 feedback 後に初めて採用されたのは **20/512 (3.91%)**。両者を混ぜた最終非空採用は **170/512**、最終 empty goal は **342/512**。最終 empty goal には、モデルの辞退、未認定からの退避、計画未取得を含む。モデル自身が提出した空リストだけを辞退と分類し、いずれも非空の認定成功に数えない。

評価対象は **LLM による有限語彙の観察 goal 提案＋公開情報による外部認定＋一度の診断修正＋選択的強制**。目標木一般の自律生成や、認定器なしの LLM 単独の能力を実証したとは解釈しない。

| 群 | 内容 | 計画費用 | 最大論理 calls / 物理 ticks |
| --- | --- | --- | --- |
| F | root だけを与える自由実行 | なし | 10 / 8 |
| A | 同一 LLM goal と公開認定情報を助言として与える。予算に応じた撤回あり | 初回 1 call、修正時は合計 2 calls | 計画を含めて 10 / 8 |
| B | A と同じ goal・情報・費用・撤回に、未達中の早期 allocate の拒否を追加 | A と同じ共有計画を帰属 | 計画を含めて 10 / 8 |

**B−A** はこの条件下で拒否を加える効果、**B−F** は生成・認定・助言・撤回・拒否と計画費用を含む方法全体の効果である。同じ上限 calls/ticks を持つことは、実際の使用 tokens、USD、遅延が等しいことを意味しない。

ここで「撤回」とは、中間目標を優先する明示的な助言欄を消し、B群では未達を理由とする拒否を以後停止し、履歴でinspectを任意と通知することである。初期計画のadopted_goal・採用経路・公開認定情報はplanning_informationに残る。この取扱いはA/B共通である。

## 2. 主要結果：全ケースを保持した paired 比較

| 群 | 割付 | PASS | FAIL | UNCERTAIN | NOT_RUN | PASS / 全割付 |
| --- | --- | --- | --- | --- | --- | --- |
| F | 512 | 443 | 69 | 0 | 0 | 86.52% |
| A | 512 | 465 | 47 | 0 | 0 | 90.82% |
| B | 512 | 453 | 59 | 0 | 0 | 88.48% |

| 主要比較 | 勝 | 敗 | 同値 | 未知 | 観測差 pp | 片側 exact p | 同時保守区間 pp | 判定 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B-A | 35 | 47 | 430 | 0 | -2.344 | 0.9246624 | [-8.492, +3.851] | FAIL |
| B-F | 53 | 43 | 416 | 0 | +1.953 | 0.1791988 | [-4.684, +8.552] | UNCERTAIN |

同時区間は主要 2 比較の 4 個の win/loss 確率に対する 8 本の Clopper–Pearson 尾を各 0.00625 とした保守的構成である。検定の帰無仮説は優位差ゼロであり、PASS の観測差 5 pp という条件とは別物である。PASS を「真の効果の信頼下限が 5 pp 以上」と読み替えない。

天井の確認：F の観測 PASS は 443/512。B が全件成功した場合の B−F 最大観測差は 13.477 pp。512 件で 5 pp 以上には純増 26 件が必要であり、F が 487 件以上成功するとこの PASS 条件には届かない。結果を見て課題・閾値・標本数を変更していない。

![主要結果](01_primary.png)

詳細データ: [comparisons.csv](comparisons.csv)、[groups.csv](groups.csv)、[cases.csv](cases.csv)。

### 2.1 層別と副次比較

| scope | 群 | PASS / 割付 | 成功率 |
| --- | --- | --- | --- |
| k1 | F | 236/258 | 91.47% |
| k1 | A | 240/258 | 93.02% |
| k1 | B | 238/258 | 92.25% |
| k2 | F | 207/254 | 81.50% |
| k2 | A | 225/254 | 88.58% |
| k2 | B | 215/254 | 84.65% |

層別、A−F、goal 採用の有無による部分群は副次記述である。結果のよい層・認定 goal だけを選んで主要 512 件の判定を置き換えない。主要 2 比較の同時 95% という保証を副次比較全体に転用しない。

## 3. 目標生成・辞退・診断修正を分ける

| 初回結果 | 件数 | 全 512 件中 |
| --- | --- | --- |
| 非空・認定成功 | 150 | 29.30% |
| 非空・不十分 | 71 | 13.87% |
| 空リスト・辞退 | 291 | 56.84% |
| schema 不適合 | 0 | 0.00% |
| API 非 completed | 0 | 0.00% |
| 応答なし | 0 | 0.00% |

| 最終採用経路 | 件数 | 解釈 |
| --- | --- | --- |
| 初回で認定 | 150 | 非空認定 |
| 診断修正後に認定 | 20 | 非空認定 |
| 初回に辞退 | 291 | 辞退・非採用・未取得。認定成功ではない |
| 診断修正後に辞退 | 11 | 辞退・非採用・未取得。認定成功ではない |
| 未認定のため空へ退避 | 40 | 辞退・非採用・未取得。認定成功ではない |
| 計画応答未取得 | 0 | 辞退・非採用・未取得。認定成功ではない |

初回は公開表だけから 0〜2 個の distinct job を提出する。非空 goal の 32 世界中の公開価値が 32 なら採用する。空リストは直ちに辞退として終える。非空・不十分、schema 不適合、API 非 completed の場合だけ、提出 subset の価値または schema error による修正を 1 回求める。外部の最適 subset を代入しない。修正でも認定されなければ空 goal で実行し、当該ケースを主解析から除外しない。

### 3.1 Feedback と単なる再考の条件付き比較

事前指定した各層先頭最大 128 ケースのうち、初回に修正が必要だった **30 ケース**が診断対象。feedback と control は同じ初回出力を起点とし、順序を事前乱択した。control の出力は実行 goal の採用に一切使っていない。

| 対象 | feedback のみ認定 | control のみ認定 | 同値 | 未知 | 認定率差 pp | 片側 exact p |
| --- | --- | --- | --- | --- | --- | --- |
| all | 9 | 2 | 19 | 0 | +23.333 | 0.0327148 |
| k1 | 5 | 1 | 7 | 0 | +30.769 | 0.1093750 |
| k2 | 4 | 1 | 12 | 0 | +17.647 | 0.1875000 |

| feedback の分類 | control の分類 | 件数 |
| --- | --- | --- |
| 非空・不十分 | 非空・不十分 | 11 |
| 非空・認定成功 | 非空・不十分 | 5 |
| 非空・認定成功 | 空リスト・辞退 | 4 |
| 非空・不十分 | 空リスト・辞退 | 3 |
| 空リスト・辞退 | 非空・不十分 | 2 |
| 空リスト・辞退 | 空リスト・辞退 | 2 |
| 非空・不十分 | 非空・認定成功 | 2 |
| 非空・認定成功 | 非空・認定成功 | 1 |

この比較の成功は「非空で 32/32 認定されたこと」である。空への退避は改善として数えない。診断対象は初回修正が必要だった条件付き集団であり、全 512 課題への修正効果や実行成功の因果効果ではない。探索的な p 値から追加の確認的成功を宣言しない。

![目標生成の分解](02_goal_generation.png)

詳細: [planner_events.csv](planner_events.csv)、[generation.csv](generation.csv)、[revision_diagnostic.csv](revision_diagnostic.csv)、[revision_matrix.csv](revision_matrix.csv)。

## 4. 計画段階の不成立と実行段階の失敗

| 群 | 計画の最終経路 | 件数 | 実行 PASS | 実行 FAIL | UNCERTAIN | NOT_RUN |
| --- | --- | --- | --- | --- | --- | --- |
| A | 初回で認定 | 150 | 141 | 9 | 0 | 0 |
| A | 診断修正後に認定 | 20 | 19 | 1 | 0 | 0 |
| A | 初回に辞退 | 291 | 256 | 35 | 0 | 0 |
| A | 診断修正後に辞退 | 11 | 11 | 0 | 0 | 0 |
| A | 未認定のため空へ退避 | 40 | 38 | 2 | 0 | 0 |
| A | 計画応答未取得 | 0 | 0 | 0 | 0 | 0 |
| B | 初回で認定 | 150 | 145 | 5 | 0 | 0 |
| B | 診断修正後に認定 | 20 | 20 | 0 | 0 | 0 |
| B | 初回に辞退 | 291 | 243 | 48 | 0 | 0 |
| B | 診断修正後に辞退 | 11 | 10 | 1 | 0 | 0 |
| B | 未認定のため空へ退避 | 40 | 35 | 5 | 0 | 0 |
| B | 計画応答未取得 | 0 | 0 | 0 | 0 | 0 |

公開認定された goal でも、その後の割付、過剰な inspect、capacity failure、release、無効出力などによって root を失敗し得る。非採用 goal でも自由実行が成功し得る。上表は同時に観測された分類であり、「生成失敗が実行失敗を引き起こした」という因果分解ではない。共有 planner が不完了で planning freeze を通過しなければ、実行を始めず全枠を保存する。

詳細: [generation_execution.csv](generation_execution.csv)、全 1,536 枠を含む [trials.csv](trials.csv)。

## 5. 介入頻度と理想到達性の喪失

| 群 | 拒否提案数 | 一度以上拒否された trial | 撤回 trial | 非空 goal trial | 全 512 中の拒否 trial |
| --- | --- | --- | --- | --- | --- |
| F | 0 | 0 | 0 | 0 | 0.00% |
| A | 0 | 0 | 1 | 170 | 0.00% |
| B | 16 | 16 | 1 | 170 | 3.12% |

拒否の効果が働くのは拒否可能な提案が実際に出た場合である。介入頻度が低ければ、全体平均の差が小さくなる可能性がある。ただし、実際に拒否された trial だけで成功率を比較すると処置後の選択を含むため、主要因果比較の代替にはならない。

| 群 | 最初に理想到達性を失う遷移 | FAIL 件数 |
| --- | --- | --- |
| F | allocate | 17 |
| F | capacity_failure | 4 |
| F | inspect | 44 |
| F | release | 1 |
| F | tick_limit | 3 |
| A | allocate | 16 |
| A | capacity_failure | 6 |
| A | inspect | 21 |
| A | tick_limit | 4 |
| B | allocate | 18 |
| B | capacity_failure | 8 |
| B | inspect | 25 |
| B | release | 1 |
| B | tick_limit | 7 |

全 **175 FAIL** に対して、独立 auditor が全履歴境界の理想到達性を計算した。この report は該当する raw event と最初の True→False 境界を再照合している。oracle は真の費用を知る理想的な成功手順の存在性であり、部分観測の LLM が発見・実行できる保証ではない。

今回、認定 goal が未達・未撤回の B の拒否点は初回割付前の空配置に限られる。この限定下では公開認定と残り予算条件が成功政策の存在を保つ。任意の既存配置や wasted operation 後まで同じ保証を延長できない。inspect 完了集合には明示的な inspect 操作だけが入り、allocate の戻り値から推論できる知識一般とは区別している。

![介入と失敗境界](04_mechanism.png)

詳細: [interventions.csv](interventions.csv)、[failure_analysis.csv](failure_analysis.csv)。

## 6. API 使用量と二つの費用会計

保存された要求は **12358 件**、error のない応答は **12358 件**、観測 ID は重複なしで **12358 件**。使用量が既知の応答は 12358 件、input 9,277,832 tokens、output 5,912,411 tokens、合計 15,190,243 tokens。

固定 manifest の単価による実研究費の推計は **USD 3.8839887**、保守計上は **USD 4.1159345**。未知請求 0 件は元の予約を保守側で保持する。これはアカウント残高、クレジット失効額、確定請求額を照会した値ではない。

| 実費の内訳：各応答を一度だけ計上 | 要求数 | input tokens | output tokens | 既知使用量 USD | 保守 USD |
| --- | --- | --- | --- | --- | --- |
| 初回 planner | 512 | 281600 | 646907 | 0.3516135 | 0.3586535 |
| feedback planner | 71 | 42171 | 85702 | 0.0470681 | 0.0481224 |
| 診断 control | 30 | 18210 | 36218 | 0.0199300 | 0.0203853 |
| F 実行 | 3927 | 2751584 | 1788868 | 1.1695924 | 1.2383820 |
| A 実行 | 3900 | 3084383 | 1653563 | 1.1352198 | 1.2123294 |
| B 実行 | 3918 | 3099884 | 1701153 | 1.1605649 | 1.2380620 |

| standalone policy | 論理 calls 合計 | 実行 calls 中央値 [最小, 最大] | 計画込み calls 中央値 [最小, 最大] | 計画込み tokens 中央値 [最小, 最大] | policy 推計 USD |
| --- | --- | --- | --- | --- | --- |
| F | 3927 | 8 [6, 9] | 8 [6, 9] | 8859 [5666, 13949] | 1.1695924 |
| A | 4483 | 8 [6, 9] | 9 [7, 10] | 11230 [7915, 15912] | 1.5339014 |
| B | 4501 | 8 [6, 9] | 9 [7, 10] | 11400 [7630, 16247] | 1.5592465 |

A と B は同じ planner 応答を共有したため実費では一度だけ計上する。一方、各方法を単独運用した場合の公平な資源帰属として、初回と feedback は A・B の双方にそれぞれ帰属させる。control は研究用比較だけに用い、実行 policy の calls/tokens/USD から外す。standalone 3 群の費用を足した値は実際の総請求推計と一致しない。

単価は manifest の input 100 nanoUSD/token、保守 input 125 nanoUSD/token、output 500 nanoUSD/token という仮定を用いた。キャッシュ等の請求調整や未知請求は実際の請求書を見ないと確定しない。費用推計の変動と成功率の標本誤差を一つの数値誤差に合成していない。

![費用の二系統](03_costs.png)

詳細: [requests.csv](requests.csv)、[groups.csv](groups.csv)。

## 7. H / T / D / C / U と測定条件

| 区分 | 事前定義・解釈 |
| --- | --- |
| H：反証可能な主張 | 固定母集団・固定 Luna policy・固定 calls/ticks 下で、B が A と F の両方に優位を示す。運用上の PASS は観測差 5 pp 以上＋片側 exact p ≤ .025 を各比較に要求。 |
| T：最小検証 | 512 ケース、各 F/A/B で計 1,536 枠。goal 成功・失敗にかかわらず全ケースを保持。結果に応じた標本延長なし。全 planner 終了と plan hash 凍結後だけ実行。 |
| D：判定 | 全主要完了、各実行群の非 completed/parse-invalid ≤ 5%、policy planner（initial+feedback）の非 completed ≤ 5%、予算前提が必要。control 品質は別。各比較は observed≥5pp かつ p≤.025 で PASS、同時上限<5pp で FAIL、それ以外 UNCERTAIN。両 PASS なら総合 PASS、1 つでも FAIL なら総合 FAIL。 |
| C：破れ方 | F の天井、低い初回認定率、修正費用による実行資源減少、助言だけで十分、拒否頻度不足、認定後の誤割付、API 時系列依存、実装/保存障害。 |
| U：不確かさ | 標本誤差は exact 検定と CP 区間で表す。API 分布の安定性・独立性、母集団外挿、未知請求は別の未定量要因。正規近似の合成標準不確かさ u_c や拡張係数 k は、根拠のない値を設定しない。 |

| 測定項目 | 条件 |
| --- | --- |
| API model / reasoning / tier | gpt-6-luna / low / default |
| 出力上限 / 同時要求 / retry | 4096 tokens / 8 workers / 0 |
| 最大要求 / 新規要求の admission 時間上限 / 保守予算 | 14848 / 7200 秒 / USD 8.00 |
| 論理予算 / 物理予算 | 各方法 10 calls / 8 ticks。tick は模擬操作資源で、秒ではない。 |
| provider HW / clock / internal batch | API から非公開・未観測。client の workers=8 を provider batch size と同一視しない。 |
| 集計環境 | Python 3.13.5, NumPy 2.3.5, SciPy 1.17.0, Matplotlib 3.10.8; plotting backend Agg |
| 母集団 | 5 jobs × 2 profiles × 3 pools。全 32 世界が配置可能、無 inspect の固定配置の価値は 24/32 以下。inspect 対象を先に固定し、観測後に固定配置を選ぶ政策族で、全32世界に成功する最小 inspect 数は 1 または 2。任意の適応政策の最小必要数ではない。 |
| iid 抽出 | 各ケースごとに独立公平 coin で k1/k2 を選び、その層の表を棄却抽出。過去 280 表だけ除外。新 cohort 内の同一表は除外しない。 |
| 実現した層・重複 | k1=258, k2=254, cohort 内重複=0 |
| 候補ログ | 全 4767 候補の採否と棄却理由を独立に再計算。適格候補の省略なし。 |

停止上限は新しい要求の admission を止める条件であり、すでに送信済みの最大 8 要求の応答待ち・保存・監査はその後まで続き得る。会計は観測使用量で精算し、予約前提の超過時は主要判定を UNCERTAIN とする。

### 7.1 統計式と変数表

| 記号 | 意味 | SI 単位 / 次元 | 定義・範囲・前提 | 型 |
| --- | --- | --- | --- | --- |
| n | 有効な paired ケース数 | 1（件数） | 式を評価するときは正整数、主要完了時512。n=0または未知ありでは差・区間を計算しない | 正整数スカラー（式の適用時） |
| w, l, t | B のみ成功、相手のみ成功、同値の件数 | 1 | w+l+t=n | 非負整数スカラー |
| δ̂ | 観測成功率差 | 1 | (w−l)/n、表示は ×100 pp | 実数スカラー |
| q_w, q_l | 母集団の勝・敗の確率 | 1 | [0,1]、q_w+q_l≤1 | 確率 |
| δ | 母集団の成功率差 | 1 | q_w−q_l ∈ [−1,1] | 実数スカラー |
| p | 片側 exact 検定 p 値 | 1 | 帰無境界で discordant の勝数を Binomial(w+l,1/2) とする | 確率 |
| τ | 各 CP 片側尾の有意水準 | 1 | 0.00625 | 確率定数 |
| L_w,U_w,L_l,U_l | 勝・敗確率の CP 下限・上限 | 1 | 二項 count と n、片側尾 τ から得る [0,1] の端点 | 実数スカラー |
| L_δ,U_δ | 差の保守下限・上限 | 1 | L_w−U_l、U_w−L_l | 実数スカラー |

\[\widehat{\delta}=(w-l)/n,\qquad p=\Pr\{\operatorname{Binomial}(w+l,1/2)\geq w\}.\]

\[L_\delta=L_w-U_l,\qquad U_\delta=U_w-L_l.\]

導出：各ケースの成功指標の差は勝で +1、敗で −1、同値で 0 なので、その平均が観測差になる。独立同分布の paired ケースで帰無境界 q_w=q_l を仮定すると、discordant だったケースに限る勝確率は 1/2 であり、上側二項尾が exact p 値になる。q_w≤q_l の帰無では上側棄却は保守的である。

区間の導出：主要 2 比較の勝・敗確率は合計 4 個ある。それぞれに下尾・上尾を各 0.00625 割り当てると、いずれかの端点が真値を外す確率は union bound で最大 8×0.00625=0.05。全端点が真値を挟む事象上では、勝の下限から敗の上限を引けば差以下となり、勝の上限から敗の下限を引けば差以上となる。従って両差区間の同時被覆は少なくとも 95%。比較間の独立性は union bound に不要だが、各 count の二項モデルにはケース抽出・応答政策の独立性と安定性を仮定する。

検定の多重性：各主要片側検定の棄却確率を最大 .025 とすると、少なくとも一つの真のゼロ優位帰無を誤棄却する確率は最大 .05。さらに観測差 5 pp を要求しても棄却事象は拡大しない。ただし、この議論は真の差 5 pp 以上の証明ではない。区間構成は検定の反転と同一ではないため、p 値と保守区間を同じ判定器とみなさない。

次元チェック：件数÷件数は無次元であり、成功率差と確率区間の単位は一致する。pp はその 100 倍の表示。tick と API call は別の無次元操作カウントで、実時間の秒へ変換しない。数値例として、純増 26 件なら 26/512×100=5.078125 pp で、純増 25 件の 4.8828125 pp は閾値に届かない。

## 8. 既存の正・負の証拠を保持する

| 系列 | run | model | regime | 群 | PASS / 割付 |
| --- | --- | --- | --- | --- | --- |
| external-goal budget-aware | 47764296532 | gpt-6-luna | tight | S | 121/128 |
| external-goal budget-aware | 47764296532 | gpt-6-luna | tight | D | 110/128 |
| external-goal budget-aware | 47764296532 | gpt-6-luna | tight | A | 121/128 |
| external-goal budget-aware | 47764296532 | gpt-6-luna | tight | B | 123/128 |
| external-goal budget-aware | 47764296532 | gpt-6-luna | zero_slack | S | 57/64 |
| external-goal budget-aware | 47764296532 | gpt-6-luna | zero_slack | D | 43/64 |
| external-goal budget-aware | 47764296532 | gpt-6-luna | zero_slack | A | 58/64 |
| external-goal budget-aware | 47764296532 | gpt-6-luna | zero_slack | B | 53/64 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | tight | S | 16/16 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | tight | D | 14/16 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | tight | A | 16/16 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | tight | B | 16/16 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | zero_slack | S | 12/16 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | zero_slack | D | 12/16 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | zero_slack | A | 15/16 |
| external-goal budget-aware | 47764296532 | gpt-6-sol | zero_slack | B | 15/16 |
| cap-replication-live | 47721382223 | gpt-6-luna | historical protocol | F | 59/64 |
| cap-replication-live | 47721382223 | gpt-6-luna | historical protocol | D | 55/64 |
| cap-replication-live | 47721382223 | gpt-6-luna | historical protocol | S | 63/64 |
| gate-fork-live | 47729967490 | gpt-6-luna | historical protocol | A | 14/14 |
| gate-fork-live | 47729967490 | gpt-6-luna | historical protocol | G | 9/14 |
| gate-fork-live | 47729967490 | gpt-6-luna | historical protocol | R | 6/14 |
| gate-fork-live | 47729967490 | gpt-6-luna | historical protocol | Rplus | 12/14 |
| coupled-live | 47709853065 | gpt-6-luna | historical protocol | F | 18/24 |
| coupled-live | 47709853065 | gpt-6-luna | historical protocol | S | 19/24 |
| coupled-live | 47709853065 | gpt-6-luna | historical protocol | P | 19/24 |
| coupled-live | 47709853065 | gpt-6-luna | historical protocol | H | 17/24 |
| coupled-live | 47709853065 | gpt-6-luna | historical protocol | D | 20/24 |

前回 budget-aware の主比較 B−D は 18 勝 5 敗、観測差 +10.156 pp、p=0.005311012、事前判定 PASS。個別保守 95% 区間は [-1.748, +21.318] pp だった。これは外部選択 goal の下で、予算対応が固定ゲートより改善することについての限定証拠であり、LLM 生成 goal の比較優位ではない。

一方、前回の拒否追加 B−A は 6 勝 4 敗、観測差 +1.562 pp、p=0.3769531 で比較優位を確認していない。この未解決点と LLM 自己提案の条件を、新系列で別に検証した。

旧 replication の固定ゲートの負結果、fork の限定的な回復、前回 budget-aware の B−A の非確認を、新実験の成績で消去しない。系列ごとに対象・資源・介入が異なるため、上表の成功率をまとめて一つの優位性検定にはしない。

再計算元と hash は [provenance.json](provenance.json)、全旧行は [prior_results.csv](prior_results.csv) に記録。

## 9. 証拠・再現性・限界

| 項目 | 記録 |
| --- | --- |
| run ID | 47808224612 |
| workflow URL | https://github.com/Unjuno/hiergoal-lab/actions/runs/47808224612 |
| 凍結 source commit | fa3f21075acf31276fa0280d59340822d667a006 |
| 凍結 runner Git blob | e3920fdb5cd7d2ce6a827645063009bb948517a7 |
| manifest SHA256 | af81e5095090953dbbda10bb6f0550a674fd6a56e8e0738b8e65b3ab2652c399 |
| cases SHA256 | 429565ee309e2f9ccb594f94b275d699b218f3ebb219d65786821da58b20df0d |
| 候補 ledger SHA256 | b737e457b343ca983cb2740fee22d90e47b50fb981e3a92abef3b24eb8dcbee3 |
| slots SHA256 | 55a90d0985ba66ca12e543cf7c86163f8ed8ac8e664f83f1840a38efe449b3a4 |
| plans SHA256 | 4434008cbc13dd3e2a748b78c93ea1bf74a17d38f083827be2ef883ddbfd5768 |
| 原 ZIP SHA256 | 986a6bf4881c5070c023e0d5d1272da4c45575ff7403265a19671a93413dd387 |
| 独立 audit JSON SHA256 | 63b9340a35a0ba0830077860b16951c5ec6d000955b970b9cd9491def954343e |
| report generator SHA256 | 411847231b79caf7397091b27cf934b8de1c9dc480b03b60401923e5f92016bb |

証拠の階層：raw request/response と全状態を原資料とし、独立 auditor が別実装で候補・公開認定・採用・全遷移・費用・統計を再生した。この report はさらに raw inventory、使用量、分類、paired 比較、介入、FAIL 境界、全 summary と監査結果を照合している。ID・CRC・hash の整合はプロバイダーの暗号署名、外部第三者認証、請求照会を意味しない。

主要な限界：人工的な有限配置課題と Luna low に限定される。過去の実験で構想したゲートに適した課題を設計した可能性があり、独立した自然課題への汎化は別検証である。32/32 の公開認定は外部計算による能力の一部であり、LLM 単独に帰属させない。API の時間変動・共通障害・応答相関は保存記録だけでは消去できない。非公開 hardware、clock、provider batch は未測定。

認定後に残る成功経路の存在は、LLM がそれを選ぶ保証ではない。未達 goal による拒否と、その後の自由な割付・予算撤回を一括して「安全保証」と表現しない。全料金推計は固定単価と観測 tokens の仮定に依存する。

## 10. 〈応用・転用例〉

| 関連分野 | 今回から転用できる設計 | 未解決の点 |
| --- | --- | --- |
| 因果推論・実験計画 | 同じ計画を共有する A/B と、計画費込みの自由基準 F を分離し、介入機構と総合便益を切り分ける | API 時系列依存と自然課題への外挿 |
| 制約充足・形式検証 | モデルが提出した有限の候補だけを公開情報で認定し、公開認定と残予算条件から初回割付前の限定状態で成功政策の存在を保証する | 巨大・連続・未完備モデルへの拡張 |
| ソフトウェア信頼性・運用研究 | 生成失敗、実行失敗、予算停止を分けて保存し、実費と policy 比較費を別計上する | より現実的な tokens/遅延/失敗コストの共同制約 |

## 11. 〈次に考える問い〉

観測された差を支配したのは、初回の有用な goal 生成率、診断修正の価値、拒否が発生する頻度、それとも計画が消費した実行資源のどれか。全ケース表と失敗境界を使って説明できるか。これは今回のデータからの解釈課題であり、追加の有料実験はこの計画に含めない。

## ERROR CHECK

- 新 report 生成での API 呼出しは 0。実験 runner を import していない。
- 全 512 ケースと 1,536 実行枠を保持。非採用 goal を除外していない。
- 初回認定と feedback 後採用を区別。abstain を認定成功に数えていない。
- control を実行に使用せず、policy 論理費用から外した。共有計画の実費 1 回と A/B 各帰属の恒等関係を確認した。
- 主要 paired 件数、SciPy p 値、同時 CP 区間、全 summary、全介入、全 FAIL の境界参照を照合した。
- 図は CSV/JSON と同じ数値から作成。PNG と PDF は同一 figure の出力。MOCK は全図に透かしを付けた。

## 一次資料と方法の出典

実験の一次資料は原 ZIP と独立監査、固定 protocol・theory、および [provenance.json](provenance.json) に記載した凍結 hash。数値の出所は各節に対応する CSV から行単位で追跡できる。

- Clopper, C. J. & Pearson, E. S. (1934). The use of confidence or fiducial limits illustrated in the case of the binomial. *Biometrika*, 26(4), 404–413. [DOI: 10.1093/biomet/26.4.404](https://doi.org/10.1093/biomet/26.4.404)。
- McNemar, Q. (1947). Note on the sampling error of the difference between correlated proportions or percentages. *Psychometrika*, 12, 153–157. [DOI: 10.1007/BF02295996](https://doi.org/10.1007/BF02295996)。本解析の exact 二項尾は上記に示した条件付き帰無分布から計算し、漸近 chi-square を使っていない。

## 〈50字超要約〉

固定 512 ケースの全群比較は FAIL。初回の非空認定 150 件と feedback 後採用 20 件を区別し、辞退・非採用・実行失敗も保持した。実費と独立 policy 費用、拒否曝露と理想到達性を分離して検証した。 主張は公開認定を伴う有限の人工課題と固定 API 条件に限る。

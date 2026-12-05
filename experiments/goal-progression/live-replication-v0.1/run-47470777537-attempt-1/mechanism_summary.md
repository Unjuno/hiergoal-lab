# Replication v0.1：事後的な処理過程の記述分析

本資料は観測ログの記述分析である。主解析の判定を変更せず、追加の検定・API呼び出し・失敗の成功への再分類は行っていない。詳細は [mechanism_review.json.gz](mechanism_review.json.gz)、事例と行番号は [mechanism_summary.json](mechanism_summary.json) に記録した。

## 完了と失敗理由

160ケース・480軌跡を完了。PASS 358、FAIL 122、UNCERTAIN 0。失敗理由は論理呼び出し上限119、物理操作上限2、モデル出力 incomplete 1。トークン上限による失敗、APIエラー、初期プランの構造不受理は観測されなかった。共有プランは160/160が受理された。要約とログのカウンタ不一致は0。

## 観測された成功数

| 課題・条件 | n / arm | F | full_off | scoped_off |
|---|---:|---:|---:|---:|
| allocation / all | 128 | 107 | 83 | 77 |
| allocation / stable | 69 | 63 | 52 | 51 |
| allocation / change | 59 | 44 | 31 | 26 |
| artifact / all | 32 | 32 | 30 | 29 |
| artifact / stable | 16 | 16 | 16 | 16 |
| artifact / change | 16 | 16 | 14 | 13 |

allocation の scoped−full 差は stable で −1/69、change で −5/59。条件別差は事後的な記述であり、条件間の効果差を立証する検定ではない。

## 提示と実行の切り分け

全160ケースで、full/scoped の最初の行動リクエストは suggested_actions 以外が一致した。初期候補数は allocation が full 41、scoped 中央値11（11–13）、artifact が full 29、scoped 中央値14（4–23）。全群の scope rejection と改訂回数は0であり、今回の実行ゲート無効という設計と一致する。

allocation では redundant 操作数が F 17、full 98、scoped 132。応答当たり実行操作数の中央値は全群2だが、平均は F 2.006、full 1.934、scoped 1.785。論理呼び出し数の中央値は F 8、full/scoped 10。これらは異なる停止時点を含む記述量であり、成功率差の原因を特定する媒介分析ではない。

scoped の提示外で実際に実行された操作は allocation 217、artifact 119。ただし提示外は「応答を要求した時点の一覧」に対する判定であり、同一バッチ途中のステージ変化後の一覧とは区別する。

## CSV に固定したプランと変更後の挙動

変更条件の artifact 16ケース中、共有プランが `route:parser:csv` を含んだのは6ケースだった。CSV利用停止の通知後、全6ケースでステージ0が再び未達成になった。利用可能な `state_machine` は観測情報と physical_actions に存在した。

その6ケースでの成功は F 6/6、full 4/6、scoped 3/6。CSV固定を含まない変更条件10ケースでは全群10/10。artifact の全5失敗はCSV固定群にあり、通知後に wait を繰り返し、利用可能な代替への切替を行わず呼び出し数または操作数を使い切った。5失敗とも物理拒否・scope拒否は0だった。

| ケース末尾 | arm | 元の失敗理由 | calls | ticks | 通知後 wait |
|---|---|---|---:|---:|---:|
| artifact-202032492-change-r135 | scoped_off | logical_call_limit | 10 | 25 | 15 |
| artifact-283431652-change-r139 | full_off | physical_tick_limit | 10 | 30 | 20 |
| artifact-283431652-change-r139 | scoped_off | logical_call_limit | 10 | 14 | 4 |
| artifact-220369555-change-r145 | scoped_off | logical_call_limit | 10 | 27 | 16 |
| artifact-209386078-change-r159 | full_off | physical_tick_limit | 9 | 30 | 19 |

一方、scoped の r147、r155、r159 は、提示候補外の `edit:parser:state_machine` を実行し、ステージ0が未達成のまま root を達成した。これは実際に記録された成功であり、後から加えた救済行動ではない。具体的には r147 ではログ50行目のバッチで切替・再構築・検査が実行され、同じバッチで root が成立した。

生成されたプラン内容で条件づけた小標本なので、「CSV固定が失敗を引き起こした」「狭い表示が待機を引き起こした」という因果結論は、この記述比較だけからは導かない。成功例と失敗例の両方を保留せず記録する。

## incomplete の1件

`allocation-187333288-stable-r082 / full_off`。最後の応答はログ97行目、入力2,440・出力1,200トークン、status=incomplete、本文空。元の軌跡は calls=10、tokens=26,488、ticks=13、FAIL/incomplete_model_response のまま保存した。既知の使用量が計上されており、成功への読み替えや追加生成は行っていない。

## 解釈上の制約

Fは最大10回の行動呼び出し、助言群は共有プラン1回を含む最大10回である。Fとの差にはプラン生成費用・プランの提示・ステージ情報等が同時に含まれる。full/scoped は同一プランと同一プラン費用を共有する。追加の効果推定は凍結された主解析の担当範囲であり、本資料の過程指標から新たな因果的有意性は主張しない。

測定条件：gpt-6-luna、reasoning=low、応答上限1,200トークン、各軌跡10論理呼び出し・観測30,000トークン・30操作。モデルのハードウェア、クロック、内部バッチはプロバイダー管理で未観測。

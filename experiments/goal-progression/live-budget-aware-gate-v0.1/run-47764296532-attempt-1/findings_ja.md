# 新実験の独立検証

検証状態: **PASS**。追加API要求0件。

全896枠、6170有効応答、6170遷移を照合。初回4群同一入力は224組。

主要B−D判定: **PASS**。

| model | regime | arm | PASS | FAIL | UNCERTAIN | NOT_RUN | gate blocks | waived |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| gpt-6-luna | tight | S | 121 | 7 | 0 | 0 | 0 | 0 |
| gpt-6-luna | tight | D | 110 | 18 | 0 | 0 | 24 | 0 |
| gpt-6-luna | tight | A | 121 | 7 | 0 | 0 | 0 | 9 |
| gpt-6-luna | tight | B | 123 | 5 | 0 | 0 | 13 | 5 |
| gpt-6-luna | zero_slack | S | 57 | 7 | 0 | 0 | 0 | 0 |
| gpt-6-luna | zero_slack | D | 43 | 21 | 0 | 0 | 20 | 0 |
| gpt-6-luna | zero_slack | A | 58 | 6 | 0 | 0 | 0 | 18 |
| gpt-6-luna | zero_slack | B | 53 | 11 | 0 | 0 | 0 | 24 |
| gpt-6-sol | tight | S | 16 | 0 | 0 | 0 | 0 | 0 |
| gpt-6-sol | tight | D | 14 | 2 | 0 | 0 | 5 | 0 |
| gpt-6-sol | tight | A | 16 | 0 | 0 | 0 | 0 | 4 |
| gpt-6-sol | tight | B | 16 | 0 | 0 | 0 | 1 | 1 |
| gpt-6-sol | zero_slack | S | 12 | 4 | 0 | 0 | 0 | 0 |
| gpt-6-sol | zero_slack | D | 12 | 4 | 0 | 0 | 4 | 0 |
| gpt-6-sol | zero_slack | A | 15 | 1 | 0 | 0 | 0 | 4 |
| gpt-6-sol | zero_slack | B | 15 | 1 | 0 | 0 | 0 | 5 |

標準単価による使用量推計: $4.137621。保守計上: $4.561776。残高／確定請求を照会した値ではない。

FAILの全履歴について、真の費用を知る理想的な到達可能性を各境界で解析した。これはLLMが知り得る情報からの実行可能性保証ではない。詳細は failure_analysis.json を参照。

ERROR CHECK: raw応答・全状態・容量・root・waiver・予算・主要検定を別実装で照合。mockの場合は性能測定として使用しない。

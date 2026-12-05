# Extension control v0.1 — API認証停止（2026-12-06 JST）

[装置](../../extension-control-v0.1/README_ja.md) ／ [歴史解析](../../extension-control-analysis-v0.1/README_ja.md) ／ [run](https://github.com/Unjuno/hiergoal-lab/actions/runs/47556479452) ／ [原ZIP](https://github.com/Unjuno/hiergoal-lab/actions/runs/47556479452/artifacts/15947724247)

元Fの128軌道から最初の公開ゼロ境界で残4要求以上かつ将来撤回なしの33候補を抽出。
費用を抑えるため各条件の最小index6件、計12状態を固定、F/C/P/Hの48継続枠、最大260実要求。
選択は旧終端成績・真の隠れた解数・追加API応答に依存しない。Fは共通prefix後の継続であり初期からのFの再試行ではない。
全12状態で、オフラインの完成witnessは残要求数・操作枠内に収まった（真の解を知る構成witness）。
10状態で物理的に合法な新規割当が初期の回復ゲートで保留され得ることを確認。
事前4テスト、装置受入れ、マニフェスト一致PASS。新しいモデル性能はこれらの検査で測っていない。

## 実行結果
最初のF要求でHTTP 401、error_code=expired_secret_key。応答0、未知usage1、観測token0。
使用量不明なので請求0や残高不足と断定しない。事前停止規則どおり再送・別モデルなし。
48割当はUNCERTAIN1・NOT_RUN47、成功/失敗の実測0。全4比較12件ずつ未確定。
CIの成功と停止記録の再生PASS（1要求）を、実モデル有効性のPASSと解釈しない。
[CI集計の正規化射影](summary_ci.json)・[receipt](receipt.json)・[事前受入れ記録](preparation.json)。

取得ZIPのSHA-256はActions記録と一致。CRC・凍結manifest・原4ファイルのhash・journal終端とsummary一致・全割当を確認。
原ZIPは期限付きActions artifactとユーザーに提示するダウンロードで保持し、Gitには射影・hash・再現手順を保存する。
新しいローカル意味再生は実施せず、元CIの監査を確認した。完全再現には元ZIPを保存する。

```bash
git checkout def5a3106ddf996e20eed68e77f21cc5a8a75fa9
python -m zipfile -e /path/to/extension-control-original.zip runs/extension-stopped
python experiments/goal-progression/extension-control-v0.1/extension.py audit --output runs/extension-stopped
```

**研究判定：UNCERTAIN（未測定）。** 次に進める場合は、有効な認証を確認して独立した新runとして全48枠を実行する。
失敗した認証を消さない。今回の整理では再起動しない。資源費用・追加作用の比較は未確定のまま保持する。

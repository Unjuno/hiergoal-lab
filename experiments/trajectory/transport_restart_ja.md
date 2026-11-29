# Trajectory v0.3 — 通信障害からの一度限りの再開

## 決定と根拠

旧screen run [46259287207](https://github.com/Unjuno/hiergoal-lab/actions/runs/46259287207) は最初のHTTP 400で停止。モデル応答なし、実行操作0、完了課題0/6、1送信の使用量不明。全記録を残す。[独立疎通診断46323339329](https://github.com/Unjuno/hiergoal-lab/actions/runs/46323339329) はHTTP 200、実験と同じモデル・reasoning・出力上限・JSON応答形式、ただし短い別入力。旧HTTP 400の原因は不明。

今回の変更は、旧screenに実験成績が存在しないことを再生監査で確認した上での**一度限りの通信障害再開手順**である。旧記録を消去せず、旧ワークフローの再実行禁止を解除しない。新しい結果から課題や判定基準を選び直すことはしない。

- 旧receiptと疎通診断のGit blob SHAを固定し、旧全証拠のチェックサムと意味再生を確認する。
- 元の凍結manifest 59a6fa4a1826f74c1cd5bc03962d8748c5ed060af193b15b401c8b6a9de35db7、課題・モデル・プロンプト・3要求/試行・操作/トークン予算・採点・停止規則・runnerの全指紋対象を保持。
- 元のlive.mainとResponsesを実行し、HTTP openerのみ依存性注入。エラー時には既存の許可リスト型診断を使い、HTTPコード、error code/type/param、request ID等の安全な識別子・数値を別ファイルに保存する。生のエラー文・body・Authorizationは保存しない。元のHTTPエラー分類と停止を維持し、リトライしない。
- 診断を元の要求bytesのSHA-256・HTTPステータスと照合し、欠測や不整合も明示する。元のtraceのハッシュ鎖は変更しない。
- 所有者の明示的dispatch、main、初回attemptのみ。新ワークフローでscreenを一度許可し、以降の再dispatchを拒否。履歴と永続記録の双方を確認する。CI事故でも同一手順による再々実行は不可。
- evaluationは再開screenの適格性・正常終了・保存済み証拠の監査成立を確認した後に、別の明示操作でのみ起動する。評価方式・停止基準は元と同一。
- 通常pushとprepareはAPIを呼ばない。過去の一要求の使用量は不明なので、累積課金ゼロ等は主張しない。旧screenの欠測、疎通診断、再開screenを別に報告する。

## 起動

[Trajectory Lab v0.3 transport restart](https://github.com/Unjuno/hiergoal-lab/actions/workflows/trajectory-v03-resume.yml)
から Run workflow、branch main、mode screen、screen_run_id 空欄を選ぶ。最大18要求。
評価への進行基準は凍結済みscreen_ruleと同じ。適格な再開screenのrun IDを指定したevaluationは最大72要求。
旧ワークフローのRe-run jobsや旧screenは使用しない。

保存先：`experiments/trajectory/live-v0.3-resume/run-<id>-attempt-1/`。
receiptに旧停止・診断との関連を持つauthorizationを含め、別jobで検証済みの合成データだけをmainに追記する。
完全な任意秘密情報検出や提供者署名を保証しない。実API結果の有効性判定はパイロットのためUNCERTAIN。

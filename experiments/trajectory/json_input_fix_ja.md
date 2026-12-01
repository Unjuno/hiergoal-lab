# Trajectory v0.3 — JSON mode 入力修正版

## 変更理由と研究上の扱い

旧screen [46259287207](https://github.com/Unjuno/hiergoal-lab/actions/runs/46259287207) と再開screen [46488918253](https://github.com/Unjuno/hiergoal-lab/actions/runs/46488918253) は、同一の最初の要求で HTTP 400。モデル応答0件、完了課題0件。2件の証拠・凍結ソースを保全する。
後者の診断は invalid_request_error / input。独立診断 [46323339329](https://github.com/Unjuno/hiergoal-lab/actions/runs/46323339329) は同じモデル・出力設定でHTTP 200。

[OpenAI公式JSON mode仕様](https://help.openai.com/en/articles/8555517-function-calling-in-the-openai-api) によると、Responsesのtop-level instructionsだけにJSONの語を含めるのでは不足し、input内にもJSONの語が必要。
失敗した初回要求はinputが純粋なJSONシリアライズ文字列で、語としてjsonを含まない。instructionsにはJSONが存在する。
これは仕様上の具体的な不備である。旧エラー本文は保存されていないので、この不備だけが拒否理由とは未確定。

## 修正

新アダプタは送信直前にinput文字列へ **Return a JSON object.** と改行を前置する。元のタスク・状態・履歴の文字列はそのまま。その他のリクエストフィールドを変えない。
論理manifest・凍結された runner・採点・課題・モデル・予算・screen_ruleは維持する。ただし、実際の入力テキストが変わるため、プロンプトのバイト同一性やトークン同一性は主張しない。全方式に同じ前置きを適用し、実測使用量に含める。追加前置きによって送信バイト上限を超える場合は送信前停止（リクエスト枠を消費した扱い）。
各送信意図について論理要求と実送信形式のSHA-256・長さを別記録に保持。旧traceに対する再計算で照合。HTTP診断は変換後の要求SHA-256と照合する。ハッシュと送信意図は提供側受信や提供者署名を保証しない。

公式仕様に従う修正であり、まだ実通信で検証した修正ではない。模擬HTTPで必須語と実際の送信バイト、元の採点・停止・保存を試験する。

## 起動・停止

新しいワークフローのみ使用する。通常push・prepareではAPIを呼ばない。

### 独立実通信診断（screenの前に必須）

[Trajectory v0.3 corrected-wire probe](https://github.com/Unjuno/hiergoal-lab/actions/workflows/trajectory-v03-jsonfix-probe.yml) の Run workflow → main を一度だけ起動する。研究課題を含まない合成入力を使用し、最初に拒否された論理入力と同じ1136 UTF-8バイト、同じモデル・reasoning・出力上限・JSONモード・修正アダプタで最大1要求のみ送る。成功条件は完了した応答、検証済み使用量、厳密な `{"ok":true}`、送信意図記録の一致。応答本文・鍵は記録しない。結果と送信記録、許可リスト型HTTP診断をartifactに保存する。研究データとして集計しない。

同一コミットの診断が正常終了し、診断ステップと証拠保存ステップが成功していない限りscreenは開始しない。診断失敗時はscreenをdispatchせず、記録を保持して再調査する。同一コミットの診断の再dispatch・Re-run jobsは拒否する。CI実行メタデータはゲートの根拠であり、提供者署名や将来の全要求成功を保証しない。診断後にmainが変更された場合はそのコミットの診断が必要。screen認可証拠に診断run IDとコミットを記録し、evaluationにも引き継ぐ。

### 研究screen

[Trajectory Lab v0.3 JSON input fix](https://github.com/Unjuno/hiergoal-lab/actions/workflows/trajectory-v03-jsonfix.yml)
の Run workflow → main → screen → screen_run_id 空欄。
旧2回のゼロ応答停止・診断を再検証し、新修正版を一回だけ明示的に起動できる（6課題、最大18要求）。
これは以前の一度限りの通信再開とは別の、文書化した入力仕様修正版である。旧ワークフローの規則を緩和しない。再修正・追加実行は自動化しない。
screenが正常終了、保存、旧screen_rule成立、wire監査PASSの場合にのみ評価へ進む。評価は別の6課題×4方式、最大72要求、別の明示的起動。今回の変更によって優位性を主張しない。

保存先: experiments/trajectory/live-v0.3-jsonfix/run-ID-attempt-1/。
旧停止、診断、修正後観測は全て別記録として扱う。追加の失敗があれば保全して停止し、都合のよい観測だけを選ばない。

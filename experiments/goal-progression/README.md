# Goal progression — 現行研究系列

[研究の現在地・未解決点](../../docs/research_status_ja.md)

この系列は、誤操作を見つけるだけの検査から、中間状態の達成による進行制御と構造適応へ研究対象を戻したもの。
F/P/H/Dはroot-only、助言、固定進行、適応進行を表す。過去のTrajectoryやmethodの同名文字とは必ずしも同じ条件ではない。

| 版 | 実行状況 | 結果 | 証拠 |
|---|---|---|---|
| [factorial v0.1](factorial-v0.1/README_ja.md) | 113 API・287,874token、全15枠完了 | 7 PASS・8 FAIL。表示の限定側だけが成功した1課題。ゲート拒否0・ON6軌道のOFF再生も全状態一致 | [結果](live-factorial-v0.1/run-47435726266-attempt-1/README_ja.md)・[原ZIP](live-factorial-v0.1/run-47435726266-attempt-1/evidence.zip)・[receipt](live-factorial-v0.1/run-47435726266-attempt-1/receipt.json) |
| [v0.3](v0.3/README_ja.md) | 119 API・274,371token、全枠処理終了 | 自己選択の具体目標を認識・改訂・実完遂した1例。主比較F 4/4、P/H/D各3/4（共有計画の説明不足を含む）。8継続は非露出NOT_RUN | [結果](live-v0.3/run-47429696658-attempt-1/README_ja.md)・[原ZIP](live-v0.3/run-47429696658-attempt-1/evidence.zip)・[receipt](live-v0.3/run-47429696658-attempt-1/receipt.json) |
| [v0.1](v0.1/README_ja.md) | 16/16終端・43 API | F/P/D 4/4、H 3/4、適応0 | [結果](live-v0.1/run-47380920416-attempt-1/README_ja.md)・[receipt](live-v0.1/run-47380920416-attempt-1/receipt.json) |
| [v0.2](v0.2/README_ja.md) | 7/10終端・45 API・予算停止 | H-P 2勝、D-H 1負1同、F一件未確定、B未実行、適応0 | [結果](live-v0.2/run-47392851630-attempt-1/README_ja.md)・[receipt](live-v0.2/run-47392851630-attempt-1/receipt.json) |
| [切り分けv0.1](isolation-v0.1/README_ja.md) | 全割当終了・25 API・53,020token | 所与制約の認識2/2、修正1件、撤回側は8要求で未完遂。8単発比較、F別補完PASS | [結果](live-isolation-v0.1/run-47418268351-attempt-1/README_ja.md)・[原ZIP](live-isolation-v0.1/run-47418268351-attempt-1/evidence.zip)・[receipt](live-isolation-v0.1/run-47418268351-attempt-1/receipt.json) |

今回の固定実験列はv0.3の119要求とfactorialの113要求、計232実要求・562,245tokenで終了。
factorialは固定計画の表示と拒否を分離した別プロトコル。表示の便益候補1課題と一般的優位性を区別する。
v0.3の自然／具体条件・主比較／機構継続を区別する。具体化要求下の1例の完遂を一般優位性としない。
初期計画の重複禁止規則の未記載は装置の説明不足として記録し、元の3件のFAILを変更しない。

v0.2の方式比較と、切り分けv0.1の別追試も区別する。実行済みプロトコルは凍結する。
旧v0.2の全体資源停止・UNCERTAIN・NOT_RUNは変更しない。未実施だった機構は別予算の
追試で観測し、Fの中断地点も別runで補完した。所与の構造への明示診断なので、モデルが
自ら生成した構造の自発的な認識・修正とは異なる。一般的優位性は依然未実証。
v0.3と切り分けv0.1の原ZIPはGitにも保全。その他の元ZIPは各receiptのartifact URLと保管期限を参照。

# Goal progression v0.1 実測記録

[元run](https://github.com/Unjuno/hiergoal-lab/actions/runs/47380920416) ／ [元artifact](https://github.com/Unjuno/hiergoal-lab/actions/runs/47380920416/artifacts/15863912118)

2026-12-05 JST。runはcommit `69650a237a40def143ffff8ff746ee9286fad547` で実行。
実API43要求、観測67,310 token、16試行完了、CI再生監査PASS。
F/P/D各4/4、H3/4、構造変更0。実応答モデル名は全43件gpt-6-luna。
元ZIPのSHA-256は `6b75f6f5729093f347d6f8f816cb86b4802b5a3e29255c53a8096d9c1faf3b97`。
取得ZIPを照合し、journalの4件の共有計画とHの応答を確認。
4件とも全調査・全割当の2段階。4919-change Hの要求43は同一JSONオブジェクトが
英字Leasedを挟んで2回出現した。v0.1の厳密パーサはこれを不正と判定した。
この失敗を構造適応の効果と解釈しない。原プロトコルの成績は変更しない。

[summary.json](summary.json)はCI出力の集計を構造化した保存物であり、元の生journalの代替ではない。
元artifactは保持期限付き。v0.2は別の課題・予算・処理規則であり、新旧成績を同一条件の改善として比較しない。

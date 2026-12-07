#!/usr/bin/env python3
"""Build a Japanese report from independently audited LIVE evidence only.

No API calls and no remote writes. A MOCK_ONLY audit is rejected before output
creation. The recorded source ZIP (or summary's adjacent requests directory)
must still be available for an additional response-ID/inventory check.

Usage:
  python build_budget_report.py --audit-dir new_audit \
    --summary raw/summary.json --output final_report
Optional: --prior-audit prior_evidence_audit.json
"""
import argparse
import csv
import hashlib
import json
import math
import re
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

MODELS = ("gpt-6-luna", "gpt-6-sol")
REGIMES = ("tight", "zero_slack")
ARMS = ("S", "D", "A", "B")
COMPARISONS = ("B-D", "B-A", "A-S", "D-S", "B-S")
EXPECTED = {"manifest_sha256": "c7bfbe43354fce361529c492d43a9fc1a40f204e52599681b85d4f3c01965c20",
            "cases_sha256": "6a23f0e5147faa8206974683168963e03d20e33a221bb781b548c2670b77946d",
            "slots_sha256": "e891e1088aa8e1fcf54a33c5847bfa656ccbe148d472d12b9eda15a4d7248d84"}
REPO = "https://github.com/Unjuno/hiergoal-lab"
COMMIT = "87f40503dd34ce2e59a2d89e1c146a9274eb930e"
RUN = REPO + "/actions/runs/47764296532"
SOURCE = REPO + "/blob/" + COMMIT + "/experiments/goal-progression/budget-aware-gate-v0.1/runner.py"
PROTOCOL = REPO + "/blob/" + COMMIT + "/experiments/goal-progression/budget-aware-gate-v0.1/protocol_ja.md"
THEORY = REPO + "/blob/" + COMMIT + "/docs/budget_aware_gate_theory_ja.md"
RESULT_PATH = "experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1"
RESULTS = REPO + "/tree/experiment/budget-aware-gate-v01/" + RESULT_PATH
PRIOR_RUN = REPO + "/actions/runs/47721382223"
FORK_RUN = REPO + "/actions/runs/47729967490"
PILOT_RUN = REPO + "/actions/runs/47709853065"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def equal(a, b, where=""):
    if isinstance(a, bool) or isinstance(b, bool):
        require(type(a) is type(b) and a == b, "Mismatch: " + where)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        require(math.isfinite(a) and math.isfinite(b) and abs(a-b) < 1e-10,
                "Numeric mismatch: " + where)
    elif isinstance(a, dict) and isinstance(b, dict):
        require(set(a) == set(b), "Keys mismatch: " + where)
        for k in a:
            equal(a[k], b[k], where + "/" + str(k))
    elif isinstance(a, list) and isinstance(b, list):
        require(len(a) == len(b), "Length mismatch: " + where)
        for i, (x, y) in enumerate(zip(a, b)):
            equal(x, y, where + "/" + str(i))
    else:
        require(type(a) is type(b) and a == b, "Mismatch: " + where)


def live_id_check(audit, summary, summary_path):
    """Read actual response identifiers; never promote a mock audit."""
    source = Path(audit["source"]["path"])
    records = []
    if source.is_file():
        require(zipfile.is_zipfile(source), "Audited source is not a ZIP")
        actual_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        require(actual_hash == audit["source"]["sha256"], "Audited ZIP SHA-256 changed")
        with zipfile.ZipFile(source) as archive:
            names = sorted(n for n in archive.namelist()
                           if re.search(r"(?:^|/)requests/[0-9]+\.json$", n))
            records = [json.loads(archive.read(n)) for n in names]
    else:
        roots = [source / "requests", Path(summary_path).parent / "requests"]
        root = next((p for p in roots if p.is_dir()), None)
        require(root is not None, "Live source ZIP or requests directory is required for ID verification")
        records = [read_json(p) for p in sorted(root.glob("[0-9]*.json"))]
    require(len(records) == summary["actual_attempts"], "Raw request inventory differs from summary")
    ids = [r["response"]["id"] for r in records
           if isinstance(r.get("response"), dict) and r["response"].get("id")]
    require(ids, "No response IDs available; cannot produce a live research report")
    require(all(isinstance(i, str) and i.startswith("resp_") for i in ids),
            "Non-live or OFFLINE_MOCK response ID; report refused")
    require(len(ids) == len(set(ids)), "Duplicate response IDs")
    valid = [r for r in records if "response" in r and "error" not in r]
    require(len(valid) == summary["valid_responses"] == audit["checks"]["unique_valid_response_ids"],
            "Validated response-ID count differs")
    return {"all_observed_response_ids": len(ids), "valid_response_ids": len(valid),
            "raw_request_records": len(records)}


def validate(audit_dir, summary_path, prior_path):
    audit = read_json(audit_dir / "audit.json")
    require(audit.get("status") == "PASS", "Audit status must be PASS; MOCK_ONLY or failed evidence is rejected")
    require(audit.get("new_model_calls") == 0, "Unexpected audit-side model calls")
    summary = read_json(summary_path)
    failures = read_json(audit_dir / "failure_analysis.json")
    interventions = read_json(audit_dir / "interventions.json")
    prior = read_json(prior_path)
    require(prior.get("status") == "PASS", "Prior-evidence audit must be PASS")
    for name, expected in EXPECTED.items():
        require(audit.get(name) == summary.get(name) == expected, "Frozen evidence hash mismatch: " + name)
    for field in ("results", "paired", "usage", "budget"):
        equal(audit[field], summary[field], field)
    equal(audit["trial_statuses"], summary["statuses"], "trial_statuses")
    require(audit["primary"]["decision"] == summary["confirmatory"]["decision"], "Primary decision mismatch")
    equal(audit["primary"]["contrast"], summary["confirmatory"]["contrast"], "primary contrast")
    for k in ("complete", "quality_gate", "budget_assumptions_valid"):
        require(audit["primary"][k] == summary["confirmatory"][k], "Primary gate mismatch: " + k)
    checks = audit["checks"]
    require(checks["all_slots"] == checks["terminal_inventory"] == 896, "Incomplete final slot inventory")
    require(checks["public_value_tables"] == 192 and checks["hidden_draws"] == 192, "Unexpected case inventory")
    require(checks["prior_public_overlap"] == 0, "Disjointness with earlier public tasks must be verified")
    require(checks["independent_primary_p_and_CI"] == checks["budget_accounting"] == "PASS", "Missing independent checks")
    require(checks["physical_and_controller_transitions"] == checks["unique_valid_response_ids"] > 0,
            "All valid responses must have replayed transitions")
    require(checks["zero_slack_AB_same_kernel_replays"] > 0, "Missing A/B kernel replay")
    require(len(failures) == audit["failed_trials_oracle_analyzed"] == audit["trial_statuses"].get("FAIL", 0),
            "Incomplete failure analysis")
    require(len(interventions) == audit["intervention_count"], "Intervention inventory mismatch")
    require(len({f["slot"] for f in failures}) == len(failures), "Duplicate failure analysis")
    for model in MODELS:
        for regime in REGIMES:
            expected = (128 if regime == "tight" else 64) if model == MODELS[0] else 16
            for arm in ARMS:
                result = audit["results"][model][regime][arm]
                require(result["assigned"] == sum(result["statuses"].values()) == expected, "Assigned inventory mismatch")
                fs = [f for f in failures if (f["model"], f["regime"], f["arm"]) == (model, regime, arm)]
                require(len(fs) == result["statuses"].get("FAIL", 0), "Failure cohort mismatch")
                its = [x for x in interventions if x["slot"].split("/")[0] == model
                       and x["slot"].split("/")[-1] == arm
                       and x["slot"].split("/")[1].startswith("budget-" + regime + "-")]
                require(sum(x["outcome"] == "gate_block" for x in its) == result["gate_blocks"], "Gate count mismatch")
                require(sum(x["waive"] for x in its) == result["waived_trials"], "Waiver count mismatch")
            require(audit["results"][model]["zero_slack"]["B"]["gate_blocks"] == 0,
                    "Zero-slack B gate invariant failed")
    for x in interventions:
        if x["slot"].endswith("/B") and x["outcome"] == "gate_block":
            require(x["unallocated"] == 5, "B gate encountered a pre-existing allocation")
            needed = x["unallocated"] + x["unmet"]
            require(x["after_calls"] >= needed and x["after_ticks"] >= needed,
                    "B gate rejected without the restricted-family witness budget")
    id_check = live_id_check(audit, summary, summary_path)
    return audit, summary, failures, interventions, prior, id_check


def fmt(x, digits=2, signed=False):
    if x is None:
        return "—"
    if isinstance(x, int):
        return f"{x:,}"
    return format(x, ("+" if signed else "") + f",.{digits}f")


def pp(x):
    return "—" if x is None else f"{100*x:+.2f} pp"


def interval(c):
    value = c.get("individual_conservative_95_interval")
    return "未完のため算出しない" if value is None else f"[{100*value[0]:+.2f}, {100*value[1]:+.2f}] pp"


def pval(c):
    p = c.get("one_sided_exact_p")
    return "—" if p is None else f"{p:.6g}"


def median_range(q, digits=1):
    if not q:
        return "未測定"
    return f"{fmt(q['50'], digits)} [{fmt(q['0'], digits)}, {fmt(q['100'], digits)}]"


def table(headers, rows):
    def cell(x):
        return str(x).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(map(cell, headers)) + " |",
                       "| " + " | ".join("---" for _ in headers) + " |"] +
                      ["| " + " | ".join(map(cell, row)) + " |" for row in rows])


def aggregate_rows(audit):
    rows, comparisons = [], []
    for model in MODELS:
        for regime in REGIMES:
            for arm in ARMS:
                r = audit["results"][model][regime][arm]
                q = audit["quantiles"][model][regime][arm]
                st = r["statuses"]
                row = dict(model=model, regime=regime, arm=arm, assigned=r["assigned"],
                           passed=st.get("PASS", 0), failed=st.get("FAIL", 0),
                           uncertain=st.get("UNCERTAIN", 0), not_run=st.get("NOT_RUN", 0),
                           success_pct=100*st.get("PASS", 0)/r["assigned"],
                           api_responses=r["responses"], input_tokens=q["input_tokens"],
                           output_tokens=q["output_tokens"], total_tokens=r["tokens"],
                           gate_blocks=r["gate_blocks"], waived_trials=r["waived_trials"],
                           capacity_failures=r["failed_allocations"], releases=r["releases"],
                           invalid_actions=r["invalid_actions"], stage_completed_before_first_allocate=r["stage_first"],
                           noncompleted_responses=r["noncompleted"], parse_invalid_responses=r["parse_invalid"],
                           ticks_used=r["ticks_used"])
                for name, units in (("trial_calls", "calls"), ("trial_tokens", "tokens"), ("request_seconds", "seconds")):
                    for stat, percentile in (("median", "50"), ("min", "0"), ("max", "100")):
                        row[name + "_" + stat + "_" + units] = q[name][percentile] if q[name] else None
                rows.append(row)
            for key in COMPARISONS:
                c = audit["paired"][model][regime][key]
                ci = c.get("individual_conservative_95_interval")
                comparisons.append(dict(model=model, regime=regime, comparison=key,
                    analysis_role="confirmatory_primary" if (model, regime, key) == (MODELS[0], "tight", "B-D") else "descriptive_secondary",
                    win=c["win"], loss=c["loss"], tie=c["tie"], unknown=c["unknown"],
                    paired_assigned=sum(c[x] for x in ("win", "loss", "tie", "unknown")),
                    gain_pp=100*c["gain"] if "gain" in c else None,
                    individual_95_lower_pp=100*ci[0] if ci else None,
                    individual_95_upper_pp=100*ci[1] if ci else None,
                    one_sided_exact_p=c.get("one_sided_exact_p")))
    return rows, comparisons


def old_evidence(prior):
    archives = prior["archives"]
    cap = next(x for x in archives if x["archive"].startswith("cap-replication-live-"))
    fork = next(x for x in archives if x["archive"].startswith("gate-fork-live-"))
    pilot = next(x for x in archives if x["archive"].startswith("coupled-live-"))
    require(all(x["status"] == "PASS" for x in (cap, fork, pilot)), "Prior archive audit incomplete")
    rows = []
    for name, item, arms in (("旧64課題追試", cap, ("F", "S", "D")),
                              ("旧checkpoint fork", fork, ("A", "R", "Rplus", "G"))):
        for arm in arms:
            r = item["arm_statistics"][arm]
            den = r.get("PASS", 0) + r.get("FAIL", 0)
            rows.append((name, "R+" if arm == "Rplus" else arm,
                         f"{r.get('PASS',0)}/{den}", r.get("FAIL", 0), r["requests"], r["blocks"]))
    return cap, fork, pilot, rows


def render(audit, summary, failures, interventions, prior, id_check):
    primary = audit["primary"]
    c = primary["contrast"]
    results = audit["results"]
    d = results[MODELS[0]]["tight"]["D"]
    b = results[MODELS[0]]["tight"]["B"]
    ba = audit["paired"][MODELS[0]]["tight"]["B-A"]
    budget = audit["budget"]
    status = primary["decision"]
    invalid_proposals = sum(row["parse_invalid"] for regimes in results.values()
                            for arms in regimes.values() for row in arms.values())
    complete_all = sum(audit["trial_statuses"].get(k, 0) for k in ("PASS", "FAIL")) == audit["checks"]["all_slots"]
    decision_text = {
        "PASS": "主要比較は事前に定めた運用基準を満たした。これは正差の検定通過と観測差の実務閾値達成を意味し、母効果の95%下限が5 pp以上という意味ではない。",
        "FAIL": "主要比較は事前に定めた5 ppの実用目標を満たさず、保守的区間の上限もその閾値を下回った。小さな利益の不存在や、あらゆる環境での無効性を示す判定ではない。",
        "UNCERTAIN": "主要比較について、事前のPASSまたはFAIL基準では結論が確定しなかった。品質・完遂・費用前提と、効果の区間を分けて確認する必要がある。"
    }[status]
    lines = ["# HierGoal：予算を考慮した中間目標ゲートの最終研究報告", "",
             "## 1. 〈本論〉", "",
             f"**主要判定：{status}。** {decision_text}", "",
             f"Lunaのtight条件で、Bは **{b['statuses'].get('PASS',0)}/{b['assigned']}**、Dは **{d['statuses'].get('PASS',0)}/{d['assigned']}** の成功だった。"
             f"対応付き成功率差は **{pp(c.get('gain'))}**、保守的95%区間は **{interval(c)}**、正差を対象にした片側 exact McNemar p 値は **{pval(c)}**。"
             f"勝ち・負け・同率・未確定は順に {c['win']}・{c['loss']}・{c['tie']}・{c['unknown']} 対である。", "",
             "この片側検定と保守的区間は、同じ統計手続きの反転ではない。区間は勝ち率・負け率を別々に広く囲んで差を作るため、"
             "検定が有意でも区間が0を含むことがある。区間から正の下限や5 pp以上の下限が確定したとは主張しない。", "",
             f"同じ主要課題での副次比較B−Aは **{pp(ba.get('gain'))}**、{ba['win']}勝{ba['loss']}敗、片側p値 **{pval(ba)}** だった。"
             "固定ゲートDを修正する比較と、助言だけのA/Sに強制機能を追加する利益は別問題である。"
             "今回、助言のみへの優越・同等性・非劣性、強制固有の追加利益は確認していない。群ごとのAPI応答は独立なので、成功数の純増をその件数の個別救済と解釈しない。", "",
             f"[事前固定プロトコル]({PROTOCOL})、[固定ソース]({SOURCE})、[実行記録]({RUN})、[集計・独立監査の保存先]({RESULTS})。"
             "以下の新実験の数値は、原応答から別実装で再計算した監査と原集計の一致を確認して使用した。", "",
             "### 1.1. 今回完成させたものと、検証した主張", "",
             f"全 {audit['checks']['all_slots']} 軌道の最終台帳を保存した。"
             + ("全軌道がPASSまたはFAILで終了している。" if complete_all else "未確定または未実行の軌道が残っており、その枠も消さずに表示する。")
             + f"新しいAPI試行は {summary['actual_attempts']:,} 件、そのうち検証可能な有効応答は {summary['valid_responses']:,} 件、completedは {summary['completed_responses']:,} 件である。"
             f"ここで有効応答とは提供側応答として検証できる記録を指す。所定の操作形式として解析できなかった応答は {invalid_proposals} 件あり、"
             "その呼出消費と失敗も集計に含めた。全completedと全操作正常は同義ではない。監査と本レポート生成では新しいモデル呼出を行っていない。", "",
             "**対象は、外部の有限探索で選択した『特定ジョブを観測する』中間目標と、その助言・拒否・撤回の制御である。モデルが自ら生成する目標一般や、階層型エージェント一般の優越を実証したものではない。**"
             "LLMは各API呼出で実際の操作を提案し、環境が物理的な費用と最終目標を評価する。課題生成・中間目標選択・環境遷移・成功判定は決定的なコードで行う。", "",
             "### 1.2. 比較条件と測定条件", "",
             table(["群", "中間目標", "外部ゲート"], [
                 ("S", "選択観測を先に行う固定助言", "なし"),
                 ("D", "Sと同じ", "未観測の選択ジョブがあれば新規allocateを拒否"),
                 ("A", "残り予算が不足する早期allocate提案時に恒久撤回", "なし"),
                 ("B", "Aと同じ撤回処理・同じ撤回文", "撤回前は拒否、撤回後はなし")]), "",
             "4群は同じ公開表・隠れた世界・操作集合・根目標・要求予算・tick予算を共有する。初期リクエストに群名を含めず、4群で一致させた。A/Bの同一公開状態・同一提案には同一の撤回判定を使う。"
             "全モデル設定はreasoning low、最大出力4,096 tokens、Responses APIのservice_tier default。再試行・モデル差替・結果を見た標本追加は行わない。", "",
             table(["モデル", "条件", "公開課題数", "各群軌道数", "呼出・tick予算", "解析上の位置付け"], [
                 (m, r, results[m][r]["S"]["assigned"], results[m][r]["S"]["assigned"],
                  "8呼出・8 ticks" if r == "tight" else "5＋選択観測数の呼出と同数ticks",
                  "確認的主要系列" if (m,r)==(MODELS[0],"tight") else "副次：機序／モデル感度")
                 for m in MODELS for r in REGIMES]), "",
             "Lunaには新規公開課題を用い、Solにはそのうち実行前に指定した各条件の先頭課題を再使用した。したがってモデル間の課題を独立標本として合算しない。5ジョブ、3プール、各ジョブ2プロファイルの有限環境で、全公開世界が容量上実行可能な課題だけを生成する。"
             "選択観測集合は1または2ジョブで、その観測後の固定配置選択により全公開世界に対応できる。この限定政策族の最適値を、任意の適応政策の最適値と呼ばない。", "",
             "実行クライアントはGitHub ActionsのUbuntu上のPython標準ライブラリ、最大8軌道を並行実行し、APIのBatch機能は使用しない。提供側GPU/CPU・クロック・内部batchは観測できない。以下の呼出・tokens・応答時間は実測中央値と範囲を示し、異なるハードウェアの速度比較には用いない。", ""]
    for index, (model, regime) in enumerate(((m,r) for m in MODELS for r in REGIMES), start=3):
        rows = []
        for arm in ARMS:
            r = results[model][regime][arm]; q = audit["quantiles"][model][regime][arm]; st = r["statuses"]
            rows.append((arm, f"{st.get('PASS',0)}/{r['assigned']}", f"{100*st.get('PASS',0)/r['assigned']:.2f}%",
                         st.get("FAIL",0), f"{st.get('UNCERTAIN',0)}/{st.get('NOT_RUN',0)}",
                         r["gate_blocks"], r["waived_trials"], median_range(q["trial_calls"]), median_range(q["trial_tokens"])))
        lines += [f"### 1.{index}. {model} / {regime} の実測結果", "",
                  table(["群","成功/割当","成功率","FAIL","UNCERTAIN/NOT_RUN","拒否回数","撤回軌道","呼出中央値 [範囲]","tokens中央値 [範囲]"], rows), ""]
    lines += ["成功率の分母は割当済みの全軌道であり、未確定・未実行を成功から除いている。未完がある場合、この割合を完了軌道だけの成功確率推定と混同しない。tokensは入力と出力の合計であり、出力には提供側usageが数えるreasoning部分を含む。", "",
              "### 1.7. 対応付き比較と統計的な解釈", ""]
    compare_rows = []
    for model in MODELS:
        for regime in REGIMES:
            for key in COMPARISONS:
                x = audit["paired"][model][regime][key]
                compare_rows.append((model,regime,key,"主要" if (model,regime,key)==(MODELS[0],"tight","B-D") else "副次",
                                     f"{x['win']}/{x['loss']}/{x['tie']}/{x['unknown']}",pp(x.get("gain")),interval(x),pval(x)))
    lines += [table(["モデル","条件","左−右","扱い","勝/負/同/未","差","保守的95%区間","片側p"],compare_rows), "",
              "確認的な統計仮説は、Luna tightでBの成功確率がDより高いという正方向の仮説である。実務上は観測差5 pp以上も要求した。主要枠の完遂・応答品質・費用前提が成立し、この観測差と片側p≤0.05をともに満たせば運用基準PASSとする。"
              "区間上限が5 pp未満なら実用目標をFAIL、それ以外はUNCERTAINとする。PASSを母効果5 pp以上の保証と読んではならない。", "",
              "検定はdiscordant pairに対する確率1/2の二項上側確率を用いる。区間は勝ち率と負け率のClopper–Pearson区間を使い、四つの片側裾に0.0125ずつ割り当てて差の保守的95%区間を作った。"
              "課題と隠れた世界の抽出が独立な標本として扱えるという前提に依存する。原典：[McNemar, 1947](https://doi.org/10.1007/BF02295996)、[Clopper & Pearson, 1934](https://doi.org/10.1093/biomet/26.4.404)。", "",
              "B−Aは拒否を追加する効果、A−Sは助言の撤回効果を探索する比較である。いずれも事前に主要比較としたB−Dとは役割が異なり、表の副次区間は各々の周辺区間であって全比較を同時に保証しない。"
              "有利な副次比較を主解析へ昇格させず、B−Aの観測差から強制固有利益を確認したと断定しない。zero-slackのA/Bはソフトウェア上の同じ遷移規則でも、独立のAPI応答は乱数を共有しないため成功数が一致するとは限らない。", "",
              "### 1.8. 失敗と介入の分解", ""]
    failure_rows=[]
    for model in MODELS:
        for regime in REGIMES:
            for arm in ARMS:
                fs=[f for f in failures if (f["model"],f["regime"],f["arm"])==(model,regime,arm)]
                reasons=Counter(f["reason"] for f in fs);loss=Counter(f["loss_outcome"] for f in fs)
                failure_rows.append((model,regime,arm,len(fs),
                    "、".join(f"{k}: {v}" for k,v in sorted(reasons.items())) or "なし",
                    "、".join(f"{k}: {v}" for k,v in sorted(loss.items())) or "なし"))
    lines += [table(["モデル","条件","群","FAIL数","最終停止理由","最初に理想到達性を失う遷移"],failure_rows), "",
              f"全 {len(failures)} 件のFAILについて、真の費用を知る評価専用探索で各状態境界の根目標到達可能性を調べた。"
              "上表の最後の列は、その失敗履歴で初めて到達可能から不可能へ変わった操作の種類である。これは真の世界を知る後知恵の経路存在判定であり、LLMが実際に知る情報だけで成功できたという保証ではない。"
              "また、最終停止がcall_limitという事実だけでは、すべての失敗をゲートが原因と断定できない。異なる行動を提案した場合のモデル応答まで同じだと仮定する因果推論も行わない。", ""]
    op_rows=[]
    for model in MODELS:
        for regime in REGIMES:
            for arm in ARMS:
                r=results[model][regime][arm]
                op_rows.append((model,regime,arm,r["failed_allocations"],r["releases"],r["invalid_actions"],r["noncompleted"],r["parse_invalid"]))
    lines += [table(["モデル","条件","群","容量失敗","release","無効操作","非completed応答","parse無効応答"],op_rows), "",
              "操作回数は同じ軌道で複数回発生し得るため、各列を足して失敗軌道数と同一視しない。非completedとparse無効は重なる場合がある。各FAILの全状態境界はfailure_analysis.json、拒否・撤回の全件はinterventions.jsonに残した。", ""]
    b_gates=[x for x in interventions if x["slot"].endswith("/B") and x["outcome"]=="gate_block"]
    lines += ["### 1.9. 理論上の限定保証と一般化の限界", "",
              "以下は測定値とは別の、環境・コントローラの実装前提から導く命題である。完全証明と任意中間状態への反例は"
              f"[設計・理論監査]({THEORY})に示す。", "",
              table(["記号","意味（日本語）","単位（SI）","定義","定義域・前提","型"],[
                  (r"\(b\)","提案の呼出を消費した直後の残り呼出回数","1（個数）","提案直前のcallsから1を引く","0以上の整数","スカラー"),
                  (r"\(\tau\)","操作実行前の残りticks","1（抽象的操作費用）","状態のticks","0以上の整数、秒ではない","スカラー"),
                  (r"\(n\)","未割当ジョブ数","1（個数）","全ジョブ数から配置済み数を引く","非終端状態で1〜5","スカラー"),
                  (r"\(k\)","未観測の選択ジョブ数","1（個数）","選択集合から既知集合を除いた数","早期allocate時は1以上","スカラー")]), "",
              r"拒否後も未緩和ゲートに従って完了するための単純な必要条件は \(b\ge n+k\) かつ \(\tau\ge n+k\) である。", "",
              "必要性は、未観測の選択ジョブそれぞれにinspectが1回、未割当ジョブそれぞれに成功allocateが1回必要で、同一呼出では両方を実行できないことから従う。各操作は少なくとも1 tickも使う。"
              "release・再試行の費用はこれに追加される。単位チェックでは、両辺はいずれも個数の次元1であり、一操作一呼出・一tickという前提によって比較する。秒や課金tokensをこの式へ代入しない。", "",
              "今回のBではさらに限定的な十分性がある。初期配置は空であり、未緩和かつ選択観測に未達がある間、Bは新規allocateを通さない。未観測のまま通す場合は先に恒久撤回し、観測集合も減少しない。"
              "したがって未緩和・未達状態では配置は空で全容量が残る。残る選択観測をすべて実行すると、課題生成条件により、その観測結果に適合する全世界で成功する固定配置が存在する。"
              "その配置を公開情報から有限探索し、各ジョブを一つずつ割り当てればよい。容量費用は非負なので途中の使用量は最終使用量以下であり、全操作が成功する。"
              "観測と割当の合計は上の下限に等しく、Bが拒否を選ぶ時にはその予算を残している。よって拒否直後にも成功政策は存在する。LLMがその政策を選ぶことまでは保証しない。", "",
              f"記録されたBの拒否 {len(b_gates)} 件についても、未割当数5と、拒否後の呼出・ticksの下限条件を再確認した。"
              "この保証は空の初期配置・十分な選択観測・恒久撤回という構造に依存する。既存配置の移設が必要な任意の中間状態へ同じ単純条件を適用すると、移設費用を見落として有用な行動を拒否し、根目標への経路を失う反例がある。", "",
              "zero-slackでは、初期呼出予算が未割当数と未観測数の和に等しい。選択inspectは呼出と未観測数を同時に1減らし、成功allocateは呼出と未割当数を同時に1減らす。その他の余分な操作は余裕を増やさない。"
              "したがって未達のままallocateが提案された時点では、当該呼出を消費した後の残り予算が必要下限を下回り、Bは必ず先に撤回する。拒否回数はゼロとなる。"
              f"この実装上の負対照を、実測の {audit['checks']['zero_slack_AB_same_kernel_replays']:,} 遷移でA/Bを入れ替えて再生し確認した。", "",
              "### 1.10. 費用・使用量・応答時間", ""]
    cost_rows=[]
    for model in MODELS:
        x=audit["model_costs_and_tokens"][model]
        cost_rows.append((model,fmt(x["requests"]),fmt(x["input_tokens"]),fmt(x["output_tokens"]),fmt(x["total_tokens"]),
                          f"${x['standard_nano_usd']/1e9:.6f}",f"${x['conservative_nano_usd']/1e9:.6f}"))
    lines += [table(["モデル","API試行","入力tokens","出力tokens","合計tokens","標準単価推計","保守計上"],cost_rows), "",
              f"今回の標準単価による使用量推計は **${budget['standard_usage_estimate_nano_usd']/1e9:.6f}**、"
              f"保守計上は **${budget['conservative_committed_nano_usd']/1e9:.6f}**、"
              f"実行前に設定した共通上限は **${budget['budget_nano_usd']/1e9:.2f}**。"
              f"usage等を確定できず予約額を保持した要求は {budget['unknown_charge_count']} 件、"
              f"予約超過記録は {budget.get('reservation_breach_count',0)} 件である。"
              f"停止理由は `{budget.get('stop_reason') or 'なし'}`、費用前提の適合は `{primary['budget_assumptions_valid']}`。", "",
              "**これらはAPIのusageと事前に確認した単価による推計であり、確定請求書・現在の残高・失効前クレジットの充当額を照会した結果ではない。**"
              "単価は100万tokens当たりLuna入力$0.10・出力$0.50、Sol入力$2.00・出力$10.00。保守計上では入力全量に1.25倍を用い、キャッシュ割引を見込まない。"
              "価格出典：[Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)、[Sol](https://developers.openai.com/api/docs/models/gpt-6-sol)、[公式料金](https://developers.openai.com/api/docs/pricing)。", "",
              "各要求前に、送信JSONのUTF-8 byte数＋2,048を入力token予約、4,096を出力token予約として同時実行中の予約も加算した。これはtoken計数と単価がその予約前提に収まることを条件とする管理であり、無条件の請求額保証ではない。"
              "独立監査は各要求の境界と最終台帳を照合したが、原成果物には時刻付きの全並行入場台帳はないため、全瞬間の同時予約額を外部証拠だけで再構築したとは称さない。", ""]
    latency=[]
    for model in MODELS:
        for regime in REGIMES:
            for arm in ARMS:
                q=audit["quantiles"][model][regime][arm]["request_seconds"]
                latency.append((model,regime,arm,median_range(q,3)))
    lines += [table(["モデル","条件","群","HTTP応答時間中央値 [最小, 最大] / 秒"],latency), "",
              "時間にはネットワーク・待機・提供側の処理が含まれる。バッチサイズとハードウェアが不明なので、モデル固有の純粋な計算速度としては解釈しない。", "",
              "### 1.11. 旧結果を保持した研究経緯", ""]
    cap,fork,pilot,oldrows=old_evidence(prior)
    lines += [table(["実験","群","成功/軌道","FAIL","要求数","拒否数"],oldrows), "",
              f"旧追試は[run 47721382223]({PRIOR_RUN})、旧forkは[run 47729967490]({FORK_RUN})である。旧追試のD−Sは"
              f"{cap['paired']['tight']['D-S']['win']}勝・{cap['paired']['tight']['D-S']['loss']}敗・{cap['paired']['tight']['D-S']['tie']}同率だった。"
              "今回の修正に好都合だからといって、これらの負の比較結果を置換・再分類していない。旧forkのAは『保存済み提案を許可』という条件で、今回のAとは別定義である。", "",
              f"旧forkは {prior['cross_checks']['unique_source_tasks']} 課題由来の {prior['cross_checks']['deduplicated_checkpoints']} 状態に条件付けた比較である。"
              "R+はRより要求を1回余分に与えており、資源が一致した効果比較ではない。継続するモデル応答も同一乱数を共有しない。したがって予算不足という機序の診断材料とし、一般的な性能効果の推定には混ぜない。", "",
              f"さらに[旧出力上限pilot]({PILOT_RUN})には {pilot['response_statuses'].get('incomplete',0)} 件のincomplete応答があり、"
              f"そのうちmax_output_tokens理由は {prior['cross_checks']['old_pilot_noncompleted_reasons'].get('max_output_tokens',0)} 件だった。"
              "その元データは保存したままであり、新しい出力上限による追試を元の成功結果へ書き換えていない。旧アーカイブのSHA-256、CRC、意味再生、全容量・終端の照合結果は旧証拠監査に残す。", "",
              "### 1.12. 事実・推論・仮説・不確実性の区分", "",
              table(["区分","今回の扱い"],[
                  ("観測事実","上表の応答数、操作、使用量、成功・失敗・区間は固定実行の原応答と監査から得た。"),
                  ("論理的帰結","限定された環境でのBの成功経路保存とzero-slackの拒否ゼロは、明示した前提からの命題。"),
                  ("検証した仮説","Luna tightのB−Dが正方向であることと、別基準として観測差が5 pp以上となること。"),
                  ("未確定・外挿不可","モデル自己生成目標一般、他タスク・長い履歴・別モデル版への優越、確定課金、残高・クレジット失効時刻。")]), "",
              "主要な不確かさは、有限の公開課題標本、課題ごとに一つの隠れた世界、一条件一軌道のLLM応答揺らぎ、モデルaliasと提供側内部条件、狭い容量環境である。"
              "統計区間が小さくなっても環境の外的妥当性が自動的に高まるわけではない。異質な誤差源を仮定なしで二乗和に合成しないため、合成標準不確かさと正規近似の拡張係数は算出対象外とする。", "",
              "### 1.13. H / T / D / C / U", "",
              table(["項目","内容"],[
                  ("H","正差の統計仮説と観測5 ppの実務基準を分離。固定したモデル・生成器・今回のrunだけを確認的対象とする。"),
                  ("T","Luna tightの固定128対を主要解析。零余裕条件とSol再測定を別解析し、効果による標本追加や再抽選をしない。"),
                  ("D",f"事前の完遂・品質・費用条件を適用した判定は{status}。母効果5 ppの下限保証へ格上げしない。"),
                  ("C","助言撤回のみで説明可能／理想経路をLLMが選べない／早期割当で容量失敗が増える／モデルやzero-slack構造だけに依存する。"),
                  ("U","有限標本・応答揺らぎ・環境選択・モデルalias・料金前提を残し、対応付き区間と生ログで範囲を示す。")]), "",
              "## 2. 〈応用・転用例〉", "",
              "**制御工学**では、途中のチェック達成より、有限予算内に最終状態へ到達する経路が残るかを管理する設計へつながる。"
              "今回の有限環境には限定的な経路存在保証があるが、観測済み情報が失われる環境や複数段階でゲートを復活させる制御では再証明が必要である。", "",
              "**オペレーションズリサーチ・逐次意思決定**では、検査に使う費用と配置を完了する費用を同じ予算で数える問題に対応する。"
              "例えば配送先の追加確認や計算資源の適合検査を先に行う場合、検査だけを達成して配送・配置を終えられない政策を避けるための設計原則になる。", "",
              "**ソフトウェアエージェント・実験方法論**では、残りツール呼出回数を消費するレビューや再試行を、最終成果物の完成条件と一緒に評価する方法へ転用できる。"
              "助言と強制を分けた4群比較、同じ課題を共有した対応付き比較、負対照、原応答の保全は、その機序を切り分ける手段になる。それぞれの応用先では、費用構造と到達性の前提を別途検証する必要がある。", "",
              "## 3. 〈次に考える問い〉", "",
              "**中間目標を外部で選択した今回の保証を維持しながら、目標をLLM自身が生成・修正する環境へ広げるには、公開情報だけでどの実行可能性証明を付ける必要があるか。**", "",
              "## ERROR CHECK", "",
              f"独立監査状態は `{audit['status']}`。元実行器をimportしない別実装で {audit['checks']['physical_and_controller_transitions']:,} 状態遷移を再生し、"
              f"{audit['checks']['terminal_inventory']} 枠の終端台帳を照合した。"
              f"有効応答ID {id_check['valid_response_ids']:,} 件と、エラー記録を含めて得られた応答ID {id_check['all_observed_response_ids']:,} 件に重複はなく、MOCK識別子を拒否した。"
              "ID形式の確認は提供者の暗号学的認証や第三者認証ではない。", "",
              f"公開値表 {audit['checks']['public_value_tables']} 件、保存された受理候補の乱数列、隠れた抽選、"
              f"初期4群一致 {audit['checks']['initial_identical_four_arm_sets']} 組、過去公開表との重複 {audit['checks']['prior_public_overlap']} 件、"
              "主要p値・区間、usage・費用台帳を再計算した。保存された受理候補の乱数再生は、記録以前の候補を一つも省略していないことの独立証明とは区別する。", "",
              table(["証拠","SHA-256"],[
                  ("manifest",audit["manifest_sha256"]),("cases",audit["cases_sha256"]),("slots",audit["slots_sha256"]),
                  ("原ZIP",audit["source"].get("sha256") or "directory入力のためZIP hashなし")]), "",
              f"固定ソースcommit：`{COMMIT}`。監査実行環境は Python {audit['runtime']['python']}、NumPy {audit['runtime']['numpy']}、SciPy {audit['runtime']['scipy']}。"
              f"本報告の生成時刻：{datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')}。この時刻はAPI実行開始・終了時刻ではない。", "",
              "## 〈50字超要約〉", "",
              f"固定した実API比較と独立監査を行い、主要B−Dの判定は{status}となった。予算に応じた中間目標撤回の評価を、強制固有効果・モデル自己生成目標の一般実証と区別した。原応答、負の旧結果、費用推計の限界を保持し、限定された理論保証と実測性能を別々に報告する。", ""]
    return "\n".join(lines)


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer=csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-dir",type=Path,required=True)
    parser.add_argument("--summary",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--prior-audit",type=Path,default=Path(__file__).with_name("prior_evidence_audit.json"))
    args=parser.parse_args()
    try:
        data=validate(args.audit_dir,args.summary,args.prior_audit)
        audit,summary,failures,interventions,prior,id_check=data
        report=render(*data)
        rows,comparisons=aggregate_rows(audit)
        require(not args.output.exists(),"Output directory already exists; refusing to overwrite evidence")
        args.output.mkdir(parents=True,exist_ok=False)
        (args.output/"report_ja.md").write_text(report,encoding="utf-8")
        write_csv(args.output/"trials_summary.csv",rows)
        write_csv(args.output/"comparisons.csv",comparisons)
        print(json.dumps({"status":"PASS","primary_decision":audit['primary']['decision'],
                          "aggregate_rows":len(rows),"comparison_rows":len(comparisons),
                          "report_characters":len(report),"output":str(args.output.resolve())},ensure_ascii=False))
    except (OSError,ValueError,KeyError,TypeError,StopIteration,zipfile.BadZipFile) as error:
        raise SystemExit("REPORT REFUSED: "+str(error)) from error


if __name__ == "__main__":
    main()

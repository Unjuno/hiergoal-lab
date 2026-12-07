#!/usr/bin/env python3
"""Prepend audited live results to four repository overviews, preserving old bytes.

Reads saved sources and a PASS independent audit. No API calls or GitHub writes.
MOCK_ONLY is rejected before output creation. Existing source files are never edited.
"""
import argparse
import hashlib
import json
import math
import posixpath
from pathlib import Path, PurePosixPath

FILES = ("README.md", "docs/research_status_ja.md", "docs/research_report_ja.md",
         "experiments/goal-progression/README.md")
MODELS = ("gpt-6-luna", "gpt-6-sol")
REGIMES = ("tight", "zero_slack")
ARMS = ("S", "D", "A", "B")
HASHES = {"manifest_sha256": "c7bfbe43354fce361529c492d43a9fc1a40f204e52599681b85d4f3c01965c20",
          "cases_sha256": "6a23f0e5147faa8206974683168963e03d20e33a221bb781b548c2670b77946d",
          "slots_sha256": "e891e1088aa8e1fcf54a33c5847bfa656ccbe148d472d12b9eda15a4d7248d84"}
RESULT_DIR = "experiments/goal-progression/live-budget-aware-gate-v0.1/run-47764296532-attempt-1"
ANALYSIS_DIR = "experiments/goal-progression/budget-aware-analysis-v0.1"
RUN_URL = "https://github.com/Unjuno/hiergoal-lab/actions/runs/47764296532"
SOURCE_COMMIT = "87f40503dd34ce2e59a2d89e1c146a9274eb930e"
MARKER = "budget-aware-gate-v0.1:47764296532"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def validate(path):
    raw = path.read_bytes()
    audit = json.loads(raw)
    require(audit.get("status") == "PASS", "Independent audit must be PASS; MOCK_ONLY is rejected")
    require(audit.get("new_model_calls") == 0, "Unexpected audit-side model calls")
    for key, expected in HASHES.items():
        require(audit.get(key) == expected, "Frozen hash differs: " + key)
    checks = audit["checks"]
    require(checks["all_slots"] == checks["terminal_inventory"] == 896, "Final slot inventory must contain 896 slots")
    require(checks["unique_valid_response_ids"] > 0 and
            checks["unique_valid_response_ids"] == checks["physical_and_controller_transitions"],
            "Verified response IDs and replayed transitions are required")
    require(checks["independent_primary_p_and_CI"] == checks["budget_accounting"] == "PASS",
            "Independent statistical and budget checks are required")
    require(checks["prior_public_overlap"] == 0, "Prior public-table overlap must be checked")
    require(sum(audit["trial_statuses"].values()) == checks["all_slots"], "Trial status totals differ")
    require(sum(audit["response_statuses"].values()) == checks["unique_valid_response_ids"], "Response status totals differ")
    budget = audit["budget"]
    require(sum(x["requests"] for x in audit["model_costs_and_tokens"].values()) == budget["requests_admitted"],
            "API attempt totals differ")
    require(checks["unique_valid_response_ids"] <= budget["requests_admitted"], "Too many response IDs")
    for model in MODELS:
        for regime in REGIMES:
            expected = (128 if regime == "tight" else 64) if model == MODELS[0] else 16
            for arm in ARMS:
                row = audit["results"][model][regime][arm]
                require(row["assigned"] == sum(row["statuses"].values()) == expected, "Per-arm inventory differs")
            require(audit["results"][model]["zero_slack"]["B"]["gate_blocks"] == 0,
                    "Zero-slack B rejection invariant failed")
    primary = audit["primary"]
    c = primary["contrast"]
    require(sum(c[k] for k in ("win", "loss", "tie", "unknown")) == 128, "Primary paired sample differs")
    expected_decision = "UNCERTAIN"
    if primary["complete"] and primary["quality_gate"] and primary["budget_assumptions_valid"]:
        require(not c["unknown"], "Completed primary has unknown pairs")
        require(abs(c["gain"] - (c["win"]-c["loss"])/128) < 1e-12, "Paired gain mismatch")
        require(math.isfinite(c["one_sided_exact_p"]) and 0 <= c["one_sided_exact_p"] <= 1, "Invalid p value")
        if c["gain"] >= .05 and c["one_sided_exact_p"] <= .05:
            expected_decision = "PASS"
        elif c["individual_conservative_95_interval"][1] < .05:
            expected_decision = "FAIL"
    require(primary["decision"] == expected_decision, "Prespecified decision mismatch")
    return audit, digest(raw)


def link_from(path, target):
    return posixpath.relpath(target, start=str(PurePosixPath(path).parent))


def ci_text(c):
    ci = c.get("individual_conservative_95_interval")
    return "unresolved" if ci is None else f"[{100*ci[0]:+.2f}, {100*ci[1]:+.2f}] pp"


def effect(c):
    return "unresolved" if "gain" not in c else f"{100*c['gain']:+.2f} pp"


def p_text(c):
    return "unresolved" if "one_sided_exact_p" not in c else f"{c['one_sided_exact_p']:.6g}"


def table(headers, rows):
    def cell(x):
        return str(x).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(map(cell, headers)) + " |",
                      "| " + " | ".join("---" for _ in headers) + " |"] +
                     ["| " + " | ".join(map(cell, row)) + " |" for row in rows])


def cohort_rows(audit):
    rows=[]
    for model in MODELS:
        for regime in REGIMES:
            rr=audit["results"][model][regime]
            successes=[f"{rr[a]['statuses'].get('PASS',0)}/{rr[a]['assigned']}" for a in ARMS]
            unresolved=sum(rr[a]["statuses"].get("UNCERTAIN",0)+rr[a]["statuses"].get("NOT_RUN",0) for a in ARMS)
            rows.append((model,regime,*successes,unresolved))
    return rows


def prefix(audit, path):
    en = path == "README.md"
    primary = audit["primary"]
    contrast = primary["contrast"]
    budget = audit["budget"]
    statuses = audit["trial_statuses"]
    terminal = statuses.get("PASS",0)+statuses.get("FAIL",0)
    assigned = audit["checks"]["all_slots"]
    requests = budget["requests_admitted"]
    responses = audit["checks"]["unique_valid_response_ids"]
    tokens = audit["usage"]["total_tokens"]
    standard = budget["standard_usage_estimate_nano_usd"]/1e9
    conservative = budget["conservative_committed_nano_usd"]/1e9
    decision = primary["decision"]
    report = link_from(path,RESULT_DIR+"/report_ja.md")
    evidence = link_from(path,RESULT_DIR+"/evidence.zip")
    results = link_from(path,RESULT_DIR)
    analysis = link_from(path,ANALYSIS_DIR+"/README_ja.md")
    theory = link_from(path,"docs/budget_aware_gate_theory_ja.md")
    if en:
        why = {
            "PASS": "The positive-difference test and the observed five-percentage-point practical criterion passed. This does not establish a population lower confidence bound of five points.",
            "FAIL": "The conservative upper confidence bound is below the prespecified five-percentage-point practical target. This does not rule out every smaller benefit or every other environment.",
            "UNCERTAIN": "The prespecified criteria do not settle the primary result; incomplete execution, response quality, budget assumptions and statistical uncertainty are retained rather than recoded as success."
        }[decision]
        body=["## Latest budget-aware comparison — 2026-12-07 JST", "",
              f"**Prespecified primary decision: {decision}.** {why}", "",
              f"The new [real-API run]({RUN_URL}) recorded **{requests:,} API attempts, {responses:,} independently replayed valid responses and {tokens:,} tokens**. "
              f"The final inventory contains {assigned} assigned trajectories: {terminal} terminal PASS/FAIL, "
              f"{statuses.get('UNCERTAIN',0)} UNCERTAIN and {statuses.get('NOT_RUN',0)} NOT_RUN. "
              "Integrity replay is PASS; that is distinct from the scientific decision above.", "",
              f"The sole confirmatory contrast, **Luna / tight / B−D**, has observed difference **{effect(contrast)}**, "
              f"conservative 95% interval **{ci_text(contrast)}**, and one-sided exact McNemar **p = {p_text(contrast)}**. "
              f"Wins/losses/ties/unresolved: {contrast['win']}/{contrast['loss']}/{contrast['tie']}/{contrast['unknown']}.", "",
              table(["Model","Regime","S: fixed advice","D: fixed gate","A: budget advice","B: budget gate","Unresolved slots"],cohort_rows(audit)), "",
              "Counts are root successes / assigned trajectories. Luna uses fresh tasks; Sol remeasures a frozen subset, so models and regimes are not pooled. "
              "All conditions use the Responses API, low reasoning, a 4,096-output-token cap and up to eight concurrent trajectories. Provider hardware, clock and internal batch are unobserved.", "",
              f"Usage-based standard-price estimate: **${standard:.6f}**; conservative accounting: **${conservative:.6f}**. "
              "These are estimates from recorded usage, not invoices, account balance, or confirmation that expiring credits were applied.", "",
              "**Scope:** the intermediate observation goals in this study were selected by an external finite search. "
              "This is not a new demonstration of model-generated goals or of general HierGoal superiority. "
              "B−A and the model/stress analyses remain descriptive; they do not establish a general benefit from enforcement. "
              "The earlier negative replication, incomplete pilot responses, and conditional checkpoint results remain part of the evidence.", "",
              f"[Full Japanese report]({report}) · [Raw evidence ZIP]({evidence}) · [Results and audit]({results}) · "
              f"[Reproduction instructions]({analysis}) · [Scoped theory and limits]({theory})", "",
              "**Historical record below:** the dated findings and research directions retained below describe their original experiments. "
              "They are preserved verbatim and are not retrospectively rescored by the new comparison."]
    else:
        why = {
            "PASS": "正差の検定と観測差5ポイント以上という運用基準を満たした。母効果の95%下限が5ポイント以上であるという保証ではない。",
            "FAIL": "保守的95%区間の上限が事前の5ポイント実用目標を下回った。小さな利益の不存在や全環境での無効性を意味しない。",
            "UNCERTAIN": "事前の基準では主要結論が確定しなかった。未完・応答品質・費用前提・統計的不確かさを残し、成功へ置き換えない。"
        }[decision]
        body=["## 2026-12-07 JST追加：予算を考慮した中間目標の比較", "",
              f"**主要判定は {decision}。** {why}", "",
              f"[今回の実API run]({RUN_URL})は **{requests:,}要求、独立再生した有効応答{responses:,}件、{tokens:,} tokens** を記録した。"
              f"全{assigned}割当の台帳を保持し、PASS/FAILまで終端したものは{terminal}、UNCERTAINは{statuses.get('UNCERTAIN',0)}、NOT_RUNは{statuses.get('NOT_RUN',0)}。"
              "記録の独立整合性監査はPASSであり、研究の主要判定とは別である。", "",
              f"唯一の確認的比較 **Luna / tight / B−D** は観測差 **{effect(contrast)}**、保守的95%区間 **{ci_text(contrast)}**、"
              f"片側exact McNemar **p={p_text(contrast)}**。勝ち・負け・同率・未確定は"
              f"{contrast['win']}・{contrast['loss']}・{contrast['tie']}・{contrast['unknown']}対だった。", "",
              table(["モデル","条件","S固定助言","D固定ゲート","A予算撤回助言","B予算撤回ゲート","未確定＋未実行"],cohort_rows(audit)), "",
              "表は根目標成功数／割当数。Lunaは新しい公開課題、Solは事前指定した同じ課題の一部を再測定し、モデルや条件を合算しない。"
              "測定はResponses API、reasoning low、最大出力4,096 tokens、最大8軌道並列。提供側HW・クロック・内部batchは未観測である。", "",
              f"今回のusageからの標準単価推計は **${standard:.6f}**、保守計上は **${conservative:.6f}**。"
              "確定請求額、残高、失効予定クレジットの充当確認ではない。", "",
              "**適用範囲：今回の観測中間目標は外部の有限探索で選択しており、モデル自己生成goal一般の実証ではない。HierGoal一般の優越へ拡張しない。**"
              "B−Aは強制そのものの効果を探索する副次比較であり、記述的な差を強制固有利益の確認へ格上げしない。"
              "空の初期配置と十分な選択観測という限定条件では、Bが拒否した後にも理想的な成功経路が残るが、LLMがその経路を選ぶ保証ではない。", "",
              f"[完全な追加研究報告]({report})・[原証拠ZIP]({evidence})・[集計と独立監査]({results})・"
              f"[API追加なしの再現手順]({analysis})・[限定保証の完全証明と反例]({theory})。", "",
              "**以下は過去時点の記録である。** 旧replicationのFAIL、旧pilotのincomplete、条件付きforkやcheckpointの結果と当時の研究方向を原文のまま保持する。"
              "今回の追加比較によって遡及的に採点し直したり、過去の負の結果を置換したりしない。"]
    return "\n\n<!-- " + MARKER + ":start -->\n\n" + "\n".join(body) + "\n\n<!-- " + MARKER + ":end -->\n\n"


def insert_after_title(original, addition):
    original.decode("utf-8")
    require(original.startswith(b"# "), "Expected a top-level title as first line")
    cut = original.find(b"\n") + 1
    require(cut > 0, "Missing title newline")
    require(MARKER.encode() not in original, "This run's overview is already present; refusing duplicate insertion")
    added = addition.encode("utf-8")
    revised = original[:cut] + added + original[cut:]
    require(revised[:cut] + revised[cut+len(added):] == original, "Original bytes were changed")
    return revised, cut, len(added)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit",type=Path,required=True)
    p.add_argument("--sources",type=Path,default=Path(__file__).with_name("overview_sources"))
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    try:
        audit,audit_hash=validate(args.audit)
        require(not args.output.exists(), "Output directory already exists; source and previous revisions must be preserved")
        outputs=[]
        for path in FILES:
            original=(args.sources/path).read_bytes()
            revised,offset,added=insert_after_title(original,prefix(audit,path))
            outputs.append((path,revised,{"path":path,"original_sha256":digest(original),
                "updated_sha256":digest(revised),"original_bytes":len(original),"updated_bytes":len(revised),
                "insertion_offset_bytes":offset,"inserted_bytes":added,"original_bytes_preserved":True}))
        args.output.mkdir(parents=True,exist_ok=False)
        for path,revised,_ in outputs:
            target=args.output/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(revised)
        receipt={"status":"PASS","new_model_calls":0,"github_writes":0,
                 "independent_audit_sha256":audit_hash,"primary_decision":audit["primary"]["decision"],
                 "run_url":RUN_URL,"fixed_source_commit":SOURCE_COMMIT,"files":[x[2] for x in outputs]}
        (args.output/"overview_update_manifest.json").write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        print(json.dumps({"status":"PASS","updated_files":len(outputs),"primary_decision":audit["primary"]["decision"],
                          "output":str(args.output.resolve()),"old_bytes_preserved":True},ensure_ascii=False))
    except (OSError,ValueError,KeyError,TypeError) as error:
        raise SystemExit("OVERVIEW UPDATE REFUSED: "+str(error)) from error


if __name__=="__main__":
    main()

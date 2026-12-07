#!/usr/bin/env python3
"""Add the independently audited self-goal result without changing historical bytes.

This script performs no inference and no network writes. Its source directory must
contain the four prior documents and their exact source_manifest.json.
"""
import argparse
import hashlib
import json
import math
import posixpath
from pathlib import Path

FILES = ('README.md', 'docs/research_status_ja.md', 'docs/research_report_ja.md',
         'experiments/goal-progression/README.md')
MANIFEST = 'af81e5095090953dbbda10bb6f0550a674fd6a56e8e0738b8e65b3ab2652c399'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def agree(left, right):
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(agree(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(agree(a, b) for a, b in zip(left, right))
    if isinstance(left, float) or isinstance(right, float):
        return isinstance(left, (int, float)) and isinstance(right, (int, float)) and math.isclose(left, right, rel_tol=1e-12, abs_tol=1e-12)
    return left == right


def relation(target, source):
    return posixpath.relpath(target, posixpath.dirname(source) or '.')


def display_contrasts(summary):
    lines = ['| 比較 | 勝ち / 負け / 同率 / 未確定 | 観測差 pp | 同時保守区間 pp | 片側 exact p | 判定 |',
             '|---|---:|---:|---|---:|---|']
    for key in ('B-A', 'B-F'):
        item = summary['confirmatory']['contrasts'][key]
        c = item['contrast']
        counts = ' / '.join(str(c.get(k, 0)) for k in ('win', 'loss', 'tie', 'unknown'))
        if 'gain' in c:
            lo, hi = c['conservative_interval']
            metrics = f"{100*c['gain']:+.3f} | [{100*lo:+.3f}, {100*hi:+.3f}] | {c['one_sided_exact_p']:.7g}"
        else:
            metrics = '未確定 | 未確定 | 未確定'
        lines.append(f"| {key} | {counts} | {metrics} | {item['decision']} |")
    return '\n'.join(lines)


def block(source, summary, audit, run_id, head, mock):
    result_dir = f'experiments/goal-progression/live-selfgoal-selective-v0.1/run-{run_id}-attempt-1'
    exp_dir = 'experiments/goal-progression/selfgoal-selective-v0.1'
    report = relation(result_dir + '/report_ja.md', source)
    interpretation_note = relation(result_dir + '/interpretation_ja.md', source)
    data = relation(result_dir, source)
    protocol = relation(exp_dir + '/protocol_ja.md', source)
    theory = relation(exp_dir + '/theory_scope_ja.md', source)
    reproducible = relation('experiments/goal-progression/selfgoal-analysis-v0.1/README_ja.md', source)
    decision = summary['confirmatory']['decision']
    budget = summary['budget']
    planning = summary['planning']
    initial = planning['by_phase']['initial']
    first = initial['categories']['nonempty-certified']
    revised = planning['adopted_from'].get('feedback', 0)
    terminal = sum(summary['statuses'].get(k, 0) for k in ('PASS', 'FAIL'))
    unresolved = summary['statuses'].get('UNCERTAIN', 0)
    missing = summary['statuses'].get('NOT_RUN', 0)
    label = '**MOCK_ONLY：装置確認専用。実LLMの測定結果ではない。**\n\n' if mock else ''
    if decision == 'PASS':
        interpretation = '両主要比較が事前の正差検定と観測差5ポイント以上の運用基準を満たした。母効果の下限が5ポイント以上だという保証ではない。'
    elif decision == 'FAIL':
        interpretation = '少なくとも一つの主要比較で、同時保守区間の上限が事前の実用目標5ポイントを下回った。全領域で効果がないという判定ではない。'
    else:
        interpretation = '事前の両対照に対する実用改善条件は確定しなかった。非有意を同等性や効果ゼロと読み替えず、未確定・品質・費用の条件と区間を保持する。'
    lines = [label + f'## 2026-12-07 JST追加：実LLMの自己選択目標と選択的強制',
             '', f'**今回の事前登録主要判定：{decision}。** {interpretation}',
             '', f'[実API run {run_id}](https://github.com/Unjuno/hiergoal-lab/actions/runs/{run_id})は、'
             f"{summary['actual_attempts']:,}実要求、IDを確認した{summary['valid_responses']:,}件のAPI応答、"
             f"{summary['usage']['total_tokens']:,} tokensを記録した。新しい512課題、F/A/Bの全1,536枠を保持し、"
             f'終端PASS/FAILは{terminal:,}、UNCERTAINは{unresolved:,}、NOT_RUNは{missing:,}。'
             f"独立整合性監査は{audit['status']}であり、科学的な主要判定とは別である。"
             f"実行出力の形式不適合はF {summary['results']['all']['F']['parse_invalid']}件、"
             f"A {summary['results']['all']['A']['parse_invalid']}件、"
             f"B {summary['results']['all']['B']['parse_invalid']}件を保持している。API応答の取得と有効行動は区別する。",
             '', '| 方式 | 根目標成功 / 割当 | FAIL | UNCERTAIN / NOT_RUN | ゲート拒否数 | 目標撤回軌道 |',
             '|---|---:|---:|---:|---:|---:|']
    labels = {'F': 'F：自由実行', 'A': 'A：認定目標を助言', 'B': 'B：同じ助言＋選択的強制'}
    for arm in ('F', 'A', 'B'):
        r = summary['results']['all'][arm]
        s = r['statuses']
        lines.append(f"| {labels[arm]} | {s.get('PASS',0)}/{r['assigned']} | {s.get('FAIL',0)} | "
                     f"{s.get('UNCERTAIN',0)} / {s.get('NOT_RUN',0)} | {r['gate_blocks']} | {r['waived_trials']} |")
    lines += ['', display_contrasts(summary), '',
              '**B−Aは同じ目標・認定・助言・撤回・生成費に拒否を追加する効果、B−Fは生成費を含む方法全体の比較である。** '
              '二つの主要比較を各片側0.025で評価し、二効果の区間は標本モデルのもとで同時に少なくとも95%の被覆を持つ。'
              'PASSに用いる検定と保守区間は互いの反転ではない。', '',
              '最終採用目標が空の場合、A/Bは同じ政策であるが、独立に生成されるAPI応答の実現は異なり得る。'
              '全体の観測差の符号だけを、拒否による害や個別の救済に帰属させない。'
              f'空・非空の部分群、実際の拒否ケース、修正診断の記述集計は[結果の解釈に関する補足]({interpretation_note})に示す。', '',
              f"今回の中間目標は実LLMが0〜2ジョブのinspect集合として提出した。初回の非空認定は{first}/{initial['responses']}応答、"
              f"公開feedback後の採用は{revised}課題、最終的な非空採用は{planning['adopted_nonempty']}/512課題。"
              '空のabstainと不認定からの退避は成功した目標生成に数えない。外部の公開証明器は提出集合の32世界への十分性を検査するが、'
              '最適集合へ差し替えない。診断用controlの目標は実行へ採用しない。', '',
              '測定条件：gpt-6-luna、Responses API、reasoning low、service_tier default、最大出力4,096 tokens、最大8並列。'
              '各方式は合計10論理呼出・8物理ticks。Fは10回を行動に使え、A/Bは実際の目標生成1〜2回をそこから差し引く。'
              '実tokens・USD・証明器CPU費が同一という意味ではない。提供側HW・クロック・内部batchは未観測。', '',
              f"追加の実usageからの標準単価推計は **${budget['standard_usage_estimate_usd']:.6f}**、"
              f"保守計上は **${budget['conservative_committed_usd']:.6f}**。"
              '共有plannerを一度だけ数える研究実費と、A/Bそれぞれへ帰属するstandalone政策費を区別する。'
              'これらは確定請求額・残高・失効クレジットの充当確認ではない。', '',
              '**適用範囲：5ジョブの公開有限配置環境、固定50/50混合、今回のモデルと予算に限定する。** '
              '自由な自然言語の目標木や、任意領域でのHierGoal一般の優越へ拡張しない。'
              '以前の外部選択目標によるB−DのPASS、他のFAIL・未完記録・条件付き成立例を変更せず残す。', '',
              f'[完全報告]({report})・[結果の解釈]({interpretation_note})・[元証拠・集計・独立監査]({data})・[API追加なしの再現手順]({reproducible})・'
              f'[凍結プロトコル]({protocol})・[限定保証・反例・変数表・完全証明]({theory})。', '',
              f'実行source commit: `{head}`。', '',
              '**以下は過去時点の記録である。** 過去の条件・判定・研究方向を原文のまま保持し、今回の結果で遡及的に再採点しない。']
    return '\n'.join(lines) + '\n'


def build(args):
    summary = json.loads(args.summary.read_text())
    audit = json.loads(args.audit.read_text())
    assert summary['manifest_sha256'] == audit['manifest_sha256'] == MANIFEST
    mock = audit['status'] == 'MOCK_ONLY'
    assert audit['status'] == 'PASS' or (mock and args.allow_mock)
    assert agree(summary['confirmatory'], audit['primary'])
    assert agree(summary['results'], audit['results'])
    assert agree(summary['planning'], audit['planning'])
    identity = json.loads((args.sources / 'source_manifest.json').read_text())
    args.output.mkdir(parents=True, exist_ok=False)
    receipt = {'source_commit': '1e00ff95e26e142d40a87ec74479db6ac308dc1c',
               'run_id': args.run_id, 'live_head': args.head, 'mock_only': mock, 'files': {}}
    for name in FILES:
        old = (args.sources / name).read_bytes()
        assert sha(old) == identity[name]['sha256']
        title, separator, rest = old.partition(b'\n')
        assert title.startswith(b'# ') and separator
        marker = f'selfgoal-selective-v0.1:{args.run_id}'
        assert marker.encode() not in old
        addition = ('\n\n<!-- ' + marker + ':start -->\n\n' +
                    block(name, summary, audit, args.run_id, args.head, mock) +
                    '\n<!-- ' + marker + ':end -->\n\n').encode()
        result = title + separator + addition + rest
        assert result.replace(addition, b'', 1) == old
        path = args.output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(result)
        receipt['files'][name] = {'before_sha256': sha(old), 'after_sha256': sha(result),
                                 'historical_bytes_preserved': True, 'bytes': len(result)}
    (args.output / 'overview_update_manifest.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps({'status':'MOCK_ONLY' if mock else 'PASS', 'output':str(args.output), 'files':len(FILES)}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sources', type=Path, required=True)
    p.add_argument('--summary', type=Path, required=True)
    p.add_argument('--audit', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--run-id', type=int, required=True)
    p.add_argument('--head', required=True)
    p.add_argument('--allow-mock', action='store_true')
    build(p.parse_args())

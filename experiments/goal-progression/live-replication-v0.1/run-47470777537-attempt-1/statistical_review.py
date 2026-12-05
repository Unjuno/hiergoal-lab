"""Read-only verification of replication statistics using SciPy, not frozen analysis.py.

Reads the archived summary and writes separate review artifacts. No model/API calls.
The archived summary, experimental source, protocol and final report are untouched.
"""
from collections import Counter
import argparse
import hashlib
import json
from pathlib import Path
import platform
from statistics import median

import scipy
from scipy.stats import beta, binomtest


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--summary', type=Path, required=True, help='Archived replication summary.json to read')
parser.add_argument('--output', type=Path, required=True, help='Separate JSON review file to write')
args = parser.parse_args()
source_path = args.summary.resolve()
output_path = args.output.resolve()
if source_path == output_path:
    parser.error('--output must differ from --summary; archived evidence is read-only')
ARMS = ('F', 'full_off', 'scoped_off')
ALPHA = 0.025
THRESHOLD = 0.15
TOLERANCE = 1e-12


def cp_from_beta(k, n):
    # Each component interval has error ALPHA/2, split equally over two tails.
    tail = ALPHA / 4
    return [0.0 if k == 0 else float(beta.ppf(tail, k, n-k+1)),
            1.0 if k == n else float(beta.ppf(1-tail, k+1, n-k))]


raw = source_path.read_bytes()
source = json.loads(raw)
rows = source['rows']
indexed = {(r['case'], r['arm']): r for r in rows}
checks = []


def check(label, actual, expected):
    passed = actual == expected
    checks.append({'check': label, 'actual': actual, 'expected': expected, 'pass': passed})


def close(label, actual, expected):
    error = abs(actual - expected)
    checks.append({'check': label, 'independent': actual, 'frozen_summary': expected,
                   'absolute_error': error, 'tolerance': TOLERANCE, 'pass': error <= TOLERANCE})


check('unique_case_arm_rows', len(indexed), len(rows))
check('all_assigned_trajectories', len(rows), 480)
check('all_rows_terminal', all(r['status'] in ('PASS', 'FAIL') for r in rows), True)
check('schedule_completed', source['schedule_completed'], True)
domains = {}
for domain, expected in [('allocation', 128), ('artifact', 32)]:
    selected = [r for r in rows if r['domain'] == domain]
    cases = sorted({r['case'] for r in selected})
    check(domain + '_case_count', len(cases), expected)
    check(domain + '_row_count', len(selected), expected * len(ARMS))
    check(domain + '_complete_assignment', all((c, a) in indexed for c in cases for a in ARMS), True)
    arms = {}
    for arm in ARMS:
        part = [r for r in selected if r['arm'] == arm]
        counts = Counter(r['status'] for r in part)
        arms[arm] = {'assigned': len(part), 'PASS': counts['PASS'], 'FAIL': counts['FAIL'],
                     'success_rate': counts['PASS'] / len(part),
                     'reason_counts': dict(Counter(r['reason'] for r in part)),
                     'all_assigned_resources': {
                         k: {'sum': sum(r[k] for r in part), 'median': median(r[k] for r in part),
                             'min': min(r[k] for r in part), 'max': max(r[k] for r in part)}
                         for k in ['calls', 'tokens', 'ticks']}}
        key = 'primary' if domain == 'allocation' else 'artifact_descriptive'
        check(domain+'_'+arm+'_counts', dict(counts), source['analysis'][key]['arms'][arm]['outcomes'])
        check(domain+'_'+arm+'_resources', arms[arm]['all_assigned_resources'],
              source['analysis'][key]['arms'][arm]['all_assigned_resources'])
    conditions = {}
    for condition in sorted({r['condition'] for r in selected}):
        part = [r for r in selected if r['condition'] == condition]
        conditions[condition] = {
            arm: {'assigned': sum(r['arm'] == arm for r in part),
                  'PASS': sum(r['arm'] == arm and r['status'] == 'PASS' for r in part)}
            for arm in ARMS}
    domains[domain] = {'task_blocks': len(cases), 'arms': arms,
                       'condition_descriptive_only': conditions}

comparisons = {}
cases = sorted({r['case'] for r in rows if r['domain'] == 'allocation'})
for other in ['full_off', 'F']:
    key = 'scoped_off-' + other
    counts = Counter((indexed[(c, 'scoped_off')]['status'], indexed[(c, other)]['status']) for c in cases)
    wins, losses = counts[('PASS', 'FAIL')], counts[('FAIL', 'PASS')]
    n, m = len(cases), wins + losses
    q = cp_from_beta(m, n)
    theta = cp_from_beta(wins, m) if m else [0.0, 1.0]
    corners = [q_value * (2*theta_value-1) for q_value in q for theta_value in theta]
    interval = [min(corners), max(corners)]
    p = float(binomtest(wins, m, 0.5, alternative='greater').pvalue) if m else 1.0
    diff = (wins-losses) / n
    decision = 'PASS' if p <= ALPHA and diff >= THRESHOLD else 'FAIL' if interval[1] < THRESHOLD else 'UNCERTAIN'
    got = {'n': n, 'wins': wins, 'losses': losses,
           'both_PASS': counts[('PASS', 'PASS')], 'both_FAIL': counts[('FAIL', 'FAIL')],
           'risk_difference': diff, 'difference_percentage_points': 100*diff,
           'discordance_interval_scipy_beta': q, 'conditional_win_interval_scipy_beta': theta,
           'risk_difference_interval': interval,
           'interval_percentage_points': [100*x for x in interval],
           'one_sided_p_scipy_binomtest': p,
           'observed_gain_at_least_15pp': diff >= THRESHOLD,
           'true_gain_at_least_15pp_lower_bound_support': interval[0] >= THRESHOLD,
           '15pp_gain_excluded_by_upper_bound': interval[1] < THRESHOLD,
           'positive_difference_excluded_by_upper_bound': interval[1] < 0,
           'frozen_rule_decision_independent': decision}
    frozen = source['analysis']['primary']['comparisons'][key]
    check(key+'_wins', wins, frozen['wins'])
    check(key+'_losses', losses, frozen['losses'])
    check(key+'_ties', n-m, frozen['ties'])
    check(key+'_decision', decision, frozen['decision'])
    for name, actual, expected in [
        ('risk_difference', diff, frozen['risk_difference']),
        ('one_sided_p', p, frozen['one_sided_exact_p']),
        ('interval_lower', interval[0], frozen['risk_difference_interval']['lower']),
        ('interval_upper', interval[1], frozen['risk_difference_interval']['upper']),
        ('q_lower', q[0], frozen['risk_difference_interval']['discordance_interval'][0]),
        ('q_upper', q[1], frozen['risk_difference_interval']['discordance_interval'][1]),
        ('theta_lower', theta[0], frozen['risk_difference_interval']['conditional_win_interval'][0]),
        ('theta_upper', theta[1], frozen['risk_difference_interval']['conditional_win_interval'][1])]:
        close(key+'_'+name, actual, expected)
    comparisons[key] = got

decisions = [r['frozen_rule_decision_independent'] for r in comparisons.values()]
primary_decision = 'PASS' if all(d == 'PASS' for d in decisions) else 'FAIL' if 'FAIL' in decisions else 'UNCERTAIN'
check('primary_decision', primary_decision, source['analysis']['primary_decision'])
check('reported_token_addition', source['input_tokens']+source['output_tokens'], source['observed_tokens'])
review = {
    'review_type': 'separate_internal_statistical_recalculation_not_external_attestation',
    'source': str(source_path), 'source_sha256': hashlib.sha256(raw).hexdigest(),
    'method': 'Count pairs directly from rows; compute CP endpoints with scipy.stats.beta.ppf and exact positive-direction p-values with scipy.stats.binomtest. Do not import frozen analysis.py.',
    'python_version': platform.python_version(), 'scipy_version': scipy.__version__,
    'runtime_conditions_from_protocol': {
        'model': 'gpt-6-luna', 'reasoning': 'low', 'max_output_tokens': 1200,
        'logical_calls_per_trajectory': 10, 'observed_token_stop': 30000, 'physical_tick_limit': 30,
        'hierarchical_gate': 'OFF_all_arms', 'goal_revision': False,
        'concurrent_case_processes_max': 4, 'provider_hardware_clock_internal_batch': 'unobserved'},
    'primary_decision': primary_decision, 'domains': domains, 'primary_comparisons': comparisons,
    'all_row_statuses': dict(Counter(r['status'] for r in rows)),
    'all_row_reasons': dict(Counter(r['reason'] for r in rows)),
    'incomplete_response_rows': [{k:r[k] for k in ['case','domain','condition','arm','status','reason','calls','tokens','ticks','incomplete_model_responses']} for r in rows if r['incomplete_model_responses']],
    'physical_usage_as_reported_not_recomputed_from_raw_responses': {
        k:source[k] for k in ['api_requests_started','api_responses_observed','input_tokens','output_tokens','observed_tokens','unknown_usage_requests','observed_models','response_ids_unique','global_request_numbers_contiguous']},
    'all_assigned_logical_calls': sum(r['calls'] for r in rows),
    'all_assigned_logical_tokens': sum(r['tokens'] for r in rows),
    'confidence_interpretation': {
        'per_parameter_interval_coverage_at_least': 0.9875,
        'per_comparison_risk_difference_coverage_at_least': 0.975,
        'two_comparison_simultaneous_coverage_at_least': 0.95,
        'model_assumptions': 'IID allocation task/model-sampling blocks; paired arms within blocks; frozen generator/prompt/budget/execution policy. No independence between comparisons or CP intervals is assumed for union bounds.',
        'uncertainty_not_covered': 'Model drift and response dependence, pseudorandom task sampling, one fixed graph family, prompt changes from exploratory factorial, limited action vocabulary, and external validity.'},
    'scientific_conclusions_ja': [
        '事前固定した主判定はFAIL。単に正方向の検定が有意でないためではなく、両比較の保守的上限が+15ポイント未満だからである。',
        'scoped対fullは観測差が負だが区間が0をまたぐ。小さな正の効果、負の効果、差なしを区別できず、同等性を示していない。',
        'scoped対Fは保守的区間全体が負であり、固定された推論範囲と標本モデルの下でscoped方式の達成確率が低いという方向を支持する。正方向のp値を逆方向検定のp値に読み替えてはいない。',
        'どちらの事前比較も観測+15ポイント基準を満たさず、真の+15ポイント以上を下限で支持する比較もない。',
        '安定・変更とartifactは記述用であり、追加の確証的検定はしていない。いずれにもscopedの集計成功数がfullまたはFを上回る狭い条件はない。個別課題のscoped勝利は集団全体の便益に置き換えない。',
        '処置は助言リストの内容と長さ、入力tokenと文脈量を含む助言表示方式全体。特定の階層推論認知機構を分離した効果ではない。対Fには外部計画の生成・提示費用を含む。全ゲートOFF・改訂なしなので、拒否や適応の有効性を直接検定していない。',
        '過去の具体化要求下での構造改訂と実成果物完成の一例は、この負の方式比較によって消えない。しかし、その機構の存在から自由方式への追加便益を主張できない。',
        '旧factorialの1課題の差は、この新しい課題分布・正しい助言表示プロンプトへの追試拡張では一般的な正方向の便益として再現しなかった。プロンプトは同一でないため、旧観測が誤りだったという結論ではない。'],
    'validation_checks': checks,
    'check_count': len(checks), 'mismatch_count': sum(not c['pass'] for c in checks),
    'maximum_numeric_absolute_error': max(c.get('absolute_error',0) for c in checks),
    'api_requests_during_review': 0,
    'frozen_files_modified': False,
    'final_report_modified': False,
}
output_path.parent.mkdir(parents=True, exist_ok=True)
output_path.write_text(json.dumps(review, ensure_ascii=False, indent=2)+'\n')
print(json.dumps({k:review[k] for k in ['primary_decision','check_count','mismatch_count','maximum_numeric_absolute_error','all_row_statuses','all_row_reasons']},ensure_ascii=False))
print('output',output_path)

"""Independent consistency review of replication-v0.1 evidence; makes no API calls.

Uses raw assignments, journals and saved states. It never imports or executes
runner.py, its audit(), or analysis.py. Frozen domain modules are used only to
regenerate task cases/contracts and initial observations, never to grade roots.
This is a second implementation by the same research assistant, not an external
attestation, provider-signed receipt, or proof that no unreported runs exist.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import importlib.util
import itertools
import json
import math
from pathlib import Path
import random
from statistics import median

ARMS = ('F', 'full_off', 'scoped_off')
FINAL = {'PASS', 'FAIL'}
HEADERS = {'x-ratelimit-limit-requests', 'x-ratelimit-remaining-requests',
           'x-ratelimit-limit-tokens', 'x-ratelimit-remaining-tokens'}


def discover_repo():
    marker = Path('experiments/goal-progression/replication-v0.1/protocol.json')
    candidates = []
    for start in (Path.cwd().resolve(), Path(__file__).resolve().parent):
        for ancestor in (start, *start.parents):
            candidates.extend((ancestor, ancestor / 'hiergoal-lab'))
    for candidate in dict.fromkeys(candidates):
        if (candidate / marker).is_file():
            return candidate
    return None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def independent_root(case, state):
    """Separate implementation from both physical graders and runner replay."""
    if case['domain'] == 'allocation':
        assignments = state['assignments']
        if set(assignments) != set(case['jobs']) or any(p not in case['providers'] for p in assignments.values()):
            return False
        totals, cost = dict.fromkeys(case['providers'], 0), 0
        for job in case['jobs']:
            provider = assignments[job]
            parent_key = ','.join(assignments[parent] for parent in case['deps'][job])
            offer = case['offers'][job][parent_key][provider]
            notice = case.get('notice')
            withdrawn = bool(state['notice_seen'] and notice and job == notice['job'] and provider == notice['provider'])
            if not offer['available'] or withdrawn:
                return False
            totals[provider] += offer['units']
            cost += offer['cost']
        return cost <= case['price_cap'] and all(totals[p] <= case['capacity'][p] for p in totals)
    groups = defaultdict(list)
    for record in case['logical_records']:
        if record['status'] == 'active':
            groups[record['id']].append(record)
    expected = []
    policy = case['reference_policy']
    for key in sorted(groups):
        records = groups[key]
        chosen = (min if policy == 'first_active' else max)(records, key=lambda r: r['revision'])
        amount = sum(r['minor'] for r in records) if policy == 'sum_active' else chosen['minor']
        expected.append({'id': key, 'amount_minor': amount, 'date': chosen['date']})
    actual = state['built_output']
    if actual is None or canonical(actual) != canonical(expected):
        return False
    if not state['backend_available'].get(state['assignments'].get('parser'), False):
        return False
    return state['test_report'] == {'passed': True, 'errors': [], 'output_sha256': digest(actual),
                                    'recipe_sha256': digest(state['assignments'])}


def independent_specs():
    condition_rng, seed_rng = random.Random(202612050601), random.Random(202612050602)
    specs = [{'domain': 'allocation', 'seed': seed_rng.randrange(100000000, 200000000),
              'condition': condition_rng.choice(('stable', 'change')), 'sampling_group': 'primary'} for _ in range(128)]
    rng = random.Random(202612050603)
    seeds = [rng.randrange(200000000, 300000000) for _ in range(32)]
    profiles = list(itertools.product(('modern', 'legacy'), ('decimal_dot', 'decimal_comma'),
                                     ('iso', 'dmy', 'mdy'), ('latest_active', 'sum_active', 'first_active')))
    rng.shuffle(profiles)
    for index, (seed, profile) in enumerate(zip(seeds, profiles)):
        specs.append({'domain': 'artifact', 'seed': seed, 'condition': 'stable' if index % 2 == 0 else 'change',
                      'schema': profile[0], 'money': profile[1], 'dates': profile[2], 'policy': profile[3],
                      'sampling_group': 'descriptive'})
    for index, spec in enumerate(specs):
        spec['replication_index'] = index
    return specs


def distribution(values):
    values = sorted(values)
    if not values:
        return {'n': 0, 'min': None, 'median': None, 'max': None}
    return {'n': len(values), 'min': values[0], 'median': median(values), 'max': values[-1]}


def expected_pacing(snapshot):
    intervals = [.75]
    if snapshot['minimum_rpm']:
        intervals.append(60 / (.8 * snapshot['minimum_rpm']))
    if snapshot['minimum_tpm'] and snapshot['max_observed_input_tokens']:
        intervals.append(60 * (1.25 * snapshot['max_observed_input_tokens'] + 1200) / (.8 * snapshot['minimum_tpm']))
    return max(intervals)


def review(repo, evidence):
    required = ('manifest.json', 'assignments.json', 'summary.json', 'execution.json', 'scheduler.jsonl')
    missing = [name for name in required if not (evidence / name).is_file()]
    if missing:
        return {'review': 'UNCERTAIN', 'api_requests_during_review': 0, 'missing_evidence': missing,
                'failures': [], 'checks': {}, 'reason': 'Required original evidence unavailable; no success inferred.'}
    failures, checks, unavailable = [], Counter(), []

    def check(ok, kind, detail):
        checks[kind] += 1
        if not ok:
            failures.append({'kind': kind, 'detail': detail})

    def journal(path, partial=False):
        events = []
        lines = path.read_text(encoding='utf-8').splitlines() if path.is_file() else []
        for index, line in enumerate(lines):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if partial and index == len(lines) - 1:
                    unavailable.append({'path': str(path.relative_to(evidence)), 'reason': 'truncated_final_line'})
                    break
                raise
            events.append(event)
        return events

    manifest, assignments, summary, execution = (read_json(evidence / name) for name in required[:4])
    protocol, api = manifest['protocol'], manifest['protocol']['api']
    source_hashes, nested_manifests = {}, []

    def source_tree(value, label):
        nested_manifests.append({'label': label, 'manifest_sha256': digest(value)})
        for relative, expected in value.get('source_sha256', {}).items():
            check(relative not in source_hashes or source_hashes[relative] == expected, 'source_hash_consistency', relative)
            source_hashes[relative] = expected
        for key, child in value.items():
            if key.endswith('_manifest') and isinstance(child, dict):
                source_tree(child, label + '/' + key)

    source_tree(manifest, 'replication')
    check(len(nested_manifests) >= 3, 'recursive_frozen_manifests', [r['label'] for r in nested_manifests])
    for relative, expected in source_hashes.items():
        path = (repo / relative).resolve()
        inside = path.is_relative_to(repo)
        check(inside and path.is_file() and file_digest(path) == expected, 'source_hash', relative)
    check(protocol == read_json(repo / 'experiments/goal-progression/replication-v0.1/protocol.json'),
          'protocol', 'saved protocol equals frozen source')
    check(manifest['arms'] == list(ARMS) == protocol['design']['arms'], 'protocol', 'three fixed arms')
    check(manifest['max_requests'] == api['physical_requests_max'] == 4640 and manifest['max_case_requests'] == 29,
          'protocol', 'physical request bounds')
    check(api['model'] == 'gpt-6-luna' and api['reasoning'] == 'low' and api['http_retries'] == 0 and api['fallback_models'] == [],
          'protocol', 'model, reasoning, no retries or fallback')
    check(summary['origin'] == 'LIVE_OPENAI', 'origin', summary['origin'])
    for key, expected in {'endpoint': api['endpoint'], 'model': api['model'], 'reasoning': 'low',
                          'parallel_case_processes': 4, 'minimum_request_interval_seconds': .75,
                          'initial_assigned_case_alone': True}.items():
        check(execution.get(key) == expected, 'execution_settings', key)
    check(summary.get('historical_outcomes_changed') is False and summary.get('additional_api_requests_during_analysis') == 0,
          'preserved_historical_series', 'unchanged previous outcomes; analysis API count zero')
    if any(item['kind'] in ('source_hash', 'source_hash_consistency') for item in failures):
        return {'review': 'FAIL', 'bookkeeping_consistency': 'NOT_COMPLETED', 'api_requests_during_review': 0,
                'reason': 'Frozen source hashes did not match; source helpers were not imported.',
                'manifest_sha256': digest(manifest), 'checks': dict(checks), 'failures': failures,
                'source_files_checked': len(source_hashes), 'nested_manifests': nested_manifests}

    specs = independent_specs()
    check(specs == manifest['case_specs'], 'case_sampling', 'independent seeded sampling reconstruction')
    cases_list = manifest['cases']
    cases = {c['id']: c for c in cases_list}
    check(len(cases) == len(cases_list) == 160 and Counter(c['domain'] for c in cases_list) == {'allocation': 128, 'artifact': 32},
          'assigned_cases', '160 blocks, 128 primary allocation and 32 descriptive artifact')
    schedule = list(range(160))
    random.Random(202612050604).shuffle(schedule)
    order_indices = list(range(160))
    random.Random(202612050605).shuffle(order_indices)
    permutations, orders = list(itertools.permutations(ARMS)), [None] * 160
    for position, index in enumerate(order_indices):
        orders[index] = list(permutations[position % 6])
    check(manifest['scheduled_indices'] == schedule and manifest['case_orders'] == orders, 'frozen_schedule', 'seeded case and arm orders')
    schedule_ids = [cases_list[i]['id'] for i in schedule]
    check(summary['case_schedule'] == schedule_ids, 'frozen_schedule', 'aggregate assigned schedule')
    # Only hash-verified frozen domain helpers are imported. No runner or API client.
    module_paths = {name: repo / 'experiments/goal-progression/v0.3' / (name + '.py') for name in ('allocation', 'artifact')}
    modules = {name: load_module('_replication_independent_' + name, path) for name, path in module_paths.items()}
    regenerated = []
    for spec in specs:
        if spec['domain'] == 'allocation':
            case = modules['allocation']._case(spec['seed'], 'A', condition=spec['condition'])
        else:
            case = modules['artifact']._case(spec['seed'], 'A', spec['condition'], spec['schema'], spec['money'], spec['dates'], spec['policy'])
        case.update(phase='R', sampling_group=spec['sampling_group'], replication_index=spec['replication_index'])
        case['id'] += '-r%03d' % spec['replication_index']
        regenerated.append(case)
    check(canonical(regenerated) == canonical(cases_list), 'case_generation', 'all cases regenerate from independent sampling and frozen generators')

    initial = {row['label']: row for row in assignments}
    row_list = summary['rows']
    rows = {row['label']: row for row in row_list}
    expected_labels = [f"{c['id']}/{c['condition']}/{a}" for c in cases_list for a in ARMS]
    check(len(assignments) == len(initial) == 480 and list(initial) == expected_labels,
          'all_assignments', '480 unique upfront rows in canonical order')
    check(len(rows) == len(row_list) == 480 and list(rows) == expected_labels,
          'all_assignments', '480 unique final rows, no exclusion or replacement')
    identity_fields = ('label', 'case', 'domain', 'phase', 'stratum', 'condition', 'arm', 'sampling_group',
                       'replication_index', 'root_contract_sha256')
    zero_fields = ('calls', 'tokens', 'ticks', 'unknown_usage_requests', 'format_errors', 'duplicate_recoveries',
                   'revision_attempts', 'revisions', 'scope_rejections', 'physical_rejections',
                   'stage_transitions', 'stage_reopenings', 'invalidated_assignments', 'observation_boundaries',
                   'redundant_actions', 'incomplete_model_responses')
    for label in expected_labels:
        old, row = initial.get(label, {}), rows.get(label, {})
        check(old.get('status') == 'NOT_RUN' and old.get('reason') == 'not_started' and all(old.get(k) == 0 for k in zero_fields),
              'upfront_rows_unexecuted', label)
        check(all(row.get(k) == old.get(k) for k in identity_fields), 'row_identity', label)
        check(row.get('status') in FINAL | {'NOT_RUN', 'UNCERTAIN'}, 'row_status', label)
        case = cases[row['case']]
        expected_identity = {'label': label, 'case': case['id'], 'domain': case['domain'], 'phase': 'R',
                             'stratum': case.get('stratum'), 'condition': case['condition'],
                             'arm': label.rsplit('/', 1)[1], 'sampling_group': case['sampling_group'],
                             'replication_index': case['replication_index']}
        check(label == f"{case['id']}/{case['condition']}/{row['arm']}" and
              all(row.get(k) == value for k, value in expected_identity.items()), 'manifest_row_identity', label)
        check(row['root_contract_sha256'] == digest(modules[case['domain']].root_contract(case)), 'root_contract', label)

    direct = defaultdict(lambda: Counter(calls=0, tokens=0, input_tokens=0, output_tokens=0, unknown_usage_requests=0, incomplete=0))
    requests_all, records_all, errors_all, root_results, prompt_pairs = [], [], [], [], []
    physical_cases, operation_statuses, shared_by_case = {}, Counter(), {}
    latencies = defaultdict(list)
    header_values = defaultdict(list)
    artifacts_expected, evidence_hashes = set(), {name: file_digest(evidence / name) for name in required}
    first_act, case_events, unresolved = {}, {}, []
    aggregate_cases = {c['case']: c for c in summary['cases']}
    check(len(aggregate_cases) == len(summary['cases']) == 160, 'aggregate_case_count', '160 case summaries')
    actual_case_folders = {p.name for p in (evidence / 'cases').iterdir() if p.is_dir()} if (evidence / 'cases').is_dir() else set()
    check(actual_case_folders <= set(cases) and (not summary['schedule_completed'] or actual_case_folders == set(cases)),
          'case_directory_inventory', {'expected': len(cases), 'actual': len(actual_case_folders)})
    for case in cases_list:
        cid = case['id']
        folder = evidence / 'cases' / cid
        if not (folder / 'journal.jsonl').is_file():
            unavailable.append({'case': cid, 'reason': 'no_case_journal'})
            check(not summary['schedule_completed'], 'missing_case_policy', cid)
            check(all(rows[f"{cid}/{case['condition']}/{a}"]['status'] == 'NOT_RUN' for a in ARMS),
                  'missing_case_policy', 'unstarted rows retained: ' + cid)
            continue
        saved_case = read_json(folder / 'summary.json') if (folder / 'summary.json').is_file() else None
        events = journal(folder / 'journal.jsonl', partial=saved_case is None or not saved_case.get('schedule_completed', False))
        case_events[cid] = events
        evidence_hashes[str((folder / 'journal.jsonl').relative_to(evidence))] = file_digest(folder / 'journal.jsonl')
        if saved_case is not None:
            evidence_hashes[str((folder / 'summary.json').relative_to(evidence))] = file_digest(folder / 'summary.json')
            check({k: v for k, v in saved_case.items() if k != 'rows'} == aggregate_cases[cid], 'case_summary_merge', cid)
            check(saved_case['rows'] == [rows[f"{cid}/{case['condition']}/{a}"] for a in ARMS], 'case_row_merge', cid)
        else:
            unavailable.append({'case': cid, 'reason': 'missing_case_summary'})
        check(bool(events) and events[0].get('kind') == 'begin' and events[0].get('origin') == 'LIVE_OPENAI', 'case_begin', cid)
        begin = events[0] if events else {}
        check(begin.get('assigned_rows') == [initial[f"{cid}/{case['condition']}/{a}"] for a in ARMS], 'case_upfront_assignments', cid)
        check(begin.get('case') == cid and begin.get('arm_order') == orders[case['replication_index']] and begin.get('max_requests') == 29,
              'case_begin', 'identity/order/cap: ' + cid)
        summaries = [e for e in events if e['kind'] == 'summary']
        if saved_case is not None and not saved_case.get('partial_recovery'):
            check(len(summaries) == 1 and events[-1]['kind'] == 'summary' and summaries[0]['result'] == saved_case,
                  'journal_summary', cid)
        requests = [e for e in events if e['kind'] == 'request']
        responses = [e for e in events if e['kind'] == 'response']
        errors = [e for e in events if e['kind'] == 'error']
        positions = {id(event): pos for pos, event in enumerate(events)}
        req_map = {e['number']: e for e in requests}
        rec_map, err_map = ({e['number']: e for e in values} for values in (responses, errors))
        check([e['number'] for e in requests] == list(range(1, len(requests) + 1)) and len(requests) <= 29, 'case_request_sequence_cap', cid)
        check(len(rec_map) == len(responses) and len(err_map) == len(errors) and set(rec_map).isdisjoint(err_map), 'request_association', cid)
        check((set(rec_map) | set(err_map)) <= set(req_map), 'request_association', 'no response without request: ' + cid)
        missing_response = set(req_map) - set(rec_map) - set(err_map)
        if missing_response:
            unresolved.extend({'case': cid, 'number': n} for n in sorted(missing_response))
            check(not summary['schedule_completed'], 'unresolved_request_policy', cid)
        plans = [e for e in requests if e['role'] == 'plan']
        check(len(plans) <= 1 and (not requests or len(plans) == 1 and requests[0]['role'] == 'plan'), 'one_shared_plan', cid)
        plan_label = f"{cid}/{case['condition']}/shared_plan"
        shared_events = [e for e in events if e['kind'] == 'shared_plan']
        check(len(shared_events) <= 1, 'one_shared_plan', 'one emitted plan: ' + cid)
        if shared_events:
            shared_by_case[cid] = shared_events[0]
        previous = defaultdict(lambda: Counter(calls=0, tokens=0))
        for request in requests:
            number, label, body = request['number'], request['label'], request['body']
            requests_all.append({'case': cid, **request})
            check(label == plan_label if request['role'] == 'plan' else label in rows and rows[label]['case'] == cid,
                  'request_label', {'case': cid, 'number': number})
            check(request['role'] in ('act', 'plan'), 'no_revision_request', {'case': cid, 'number': number})
            check(body.get('model') == api['model'] and body.get('reasoning') == {'effort': 'low'} and body.get('store') is False
                  and body.get('max_output_tokens') == 1200 and body.get('text') == {'format': {'type': 'json_object'}},
                  'request_settings', {'case': cid, 'number': number})
            check(len(canonical(body).encode('utf-8')) <= 32000, 'request_bytes', {'case': cid, 'number': number})
            instruction_parts = [manifest['instructions']['common'], manifest['instructions']['domains'][case['domain']],
                                 manifest['instructions']['domain_clarifications'][case['domain']], manifest['instructions'][request['role']]]
            check(body.get('instructions') == '\n'.join(instruction_parts), 'request_instructions', {'case': cid, 'number': number})
            pacing = request['pacing']
            check(all(type(pacing.get(k)) is int and pacing[k] >= 0 for k in ('minimum_rpm', 'minimum_tpm', 'max_observed_input_tokens'))
                  and math.isclose(pacing['current_interval'], expected_pacing(pacing), rel_tol=1e-12, abs_tol=1e-12),
                  'pacing_snapshot', {'case': cid, 'number': number})
            event = rec_map.get(number) or err_map.get(number)
            if event is not None:
                check(event['label'] == label and positions[id(event)] > positions[id(request)], 'request_association', {'case': cid, 'number': number})
            record = event.get('record', event.get('evidence', {})) if event else {}
            i, o = record.get('input_tokens', 0), record.get('output_tokens', 0)
            check(type(i) is int and type(o) is int and min(i, o) >= 0, 'token_types', {'case': cid, 'number': number})
            unknown = int(event is None or event['kind'] == 'error' and not record.get('usage_known', False))
            direct[label].update(calls=1, tokens=i + o, input_tokens=i, output_tokens=o, unknown_usage_requests=unknown,
                                 incomplete=int(event is not None and event['kind'] == 'response' and record['status'] == 'incomplete'))
            if event is not None:
                collection = records_all if event['kind'] == 'response' else errors_all
                collection.append({'case': cid, 'role': request['role'], 'global_number': request['global_number'], **event})
                headers = record.get('rate_limit_headers', {})
                check(set(headers) <= HEADERS and all(type(v) is int and 0 <= v < 10 ** 16 for v in headers.values()),
                      'safe_rate_headers', {'case': cid, 'number': number})
                for key, value in headers.items():
                    header_values[key].append(value)
                if event['kind'] == 'response':
                    elapsed = record.get('elapsed_seconds')
                    check(type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0, 'response_latency', {'case': cid, 'number': number})
                    latencies['all'].append(elapsed)
                    latencies[request['role'] if request['role'] == 'plan' else rows[label]['arm']].append(elapsed)
                    check(record.get('status') in ('completed', 'incomplete'), 'response_status', {'case': cid, 'number': number})
                    if record['status'] == 'incomplete':
                        check(not any(r['label'] == label and r['number'] > number for r in requests), 'local_incomplete_no_retry', label)
                        markers = [e for e in events if e['kind'] == 'incomplete_model_response' and e['number'] == number]
                        check(len(markers) == 1, 'incomplete_response_marker', label)
                else:
                    check(not any(r['number'] > number for r in requests), 'case_error_no_retry', cid)
            if request['role'] == 'act':
                first_act.setdefault(label, request)
            base_cost = direct[plan_label] if request['role'] == 'act' and rows[label]['arm'] != 'F' else Counter()
            check(previous[label]['calls'] + base_cost['calls'] < 10 and previous[label]['tokens'] + base_cost['tokens'] < 30000,
                  'logical_stop_before_request', {'case': cid, 'number': number})
            previous[label].update(calls=1, tokens=i + o)
        case_direct = [v for key, v in direct.items() if key.startswith(cid + '/')]
        actual = {key: sum(v[key] for v in case_direct) for key in ('input_tokens', 'output_tokens', 'unknown_usage_requests')}
        actual.update(api_requests_started=len(requests), api_responses_observed=len(responses), observed_tokens=actual['input_tokens'] + actual['output_tokens'])
        physical_cases[cid] = actual
        for key, value in actual.items():
            check(aggregate_cases[cid].get(key) == value, 'physical_case_usage', {'case': cid, 'field': key})
        if shared_events:
            shared = shared_events[0]
            check(shared['label'] == plan_label, 'shared_plan_identity', cid)
            for key in ('calls', 'tokens', 'unknown_usage_requests'):
                check(shared['row'][key] == direct[plan_label][key], 'shared_plan_usage', {'case': cid, 'field': key})
        operations = defaultdict(list)
        ends = {}
        for event in events:
            if event['kind'] == 'transition':
                operations[event['label']].extend(event['events'])
            elif event['kind'] == 'case_end':
                label = event['row']['label']
                check(label not in ends, 'one_terminal_state', label)
                ends[label] = event
        for arm in ARMS:
            label = f"{cid}/{case['condition']}/{arm}"
            row = rows[label]
            shared_cost = direct[plan_label] if arm != 'F' else Counter()
            for key in ('calls', 'tokens', 'unknown_usage_requests'):
                check(row[key] == direct[label][key] + shared_cost[key], 'logical_usage', {'label': label, 'field': key})
            check(row.get('incomplete_model_responses', 0) == direct[label]['incomplete'] + shared_cost['incomplete'], 'logical_incomplete_count', label)
            if arm != 'F' and cid in shared_by_case:
                check(row.get('shared_plan_cost') == {k: shared_cost[k] for k in ('calls', 'tokens')}, 'plan_charged_to_both_advisory_arms', label)
            check(0 <= row['calls'] <= 10 and 0 <= row['ticks'] <= 30, 'trajectory_resource_bounds', label)
            for key, status in (('scope_rejections', 'scope_reject'), ('physical_rejections', 'physical_reject')):
                check(row[key] == sum(op['status'] == status for op in operations[label]), 'operation_rejection_counts', {'label': label, 'field': key})
            check(row['scope_rejections'] == row['revisions'] == row['revision_attempts'] == 0 and not row['revision_records'],
                  'all_gates_off_no_revision', label)
            check(all(op.get('action') != 'revise' for op in operations[label]), 'no_revision_operation', label)
            operation_statuses.update(op['status'] for op in operations[label])
            if row['status'] in FINAL:
                check(label in ends, 'terminal_state_required', label)
            if label not in ends:
                root_results.append({'label': label, 'status': row['status'], 'independent_root': 'UNAVAILABLE'})
                continue
            end = ends[label]
            check(end['row'] == row, 'terminal_row', label)
            root = independent_root(case, end['state'])
            check(root == row.get('root') and root == (row['status'] == 'PASS'), 'independent_final_grade', label)
            check(end['state']['tick'] == row['ticks'], 'terminal_tick', label)
            if arm != 'F':
                check(row.get('initial_plan') == row.get('final_plan') == shared_by_case[cid]['plan'], 'fixed_shared_plan', label)
            else:
                check(row.get('final_plan') is None, 'free_baseline_has_no_plan', label)
            root_results.append({'label': label, 'status': row['status'], 'independent_root': root})
            for name, content in end.get('artifacts', {}).items():
                path = folder / 'task_artifacts' / label.replace('/', '_') / name
                relative = str(path.relative_to(evidence))
                check(path.resolve().is_relative_to(folder.resolve()) and path.is_file() and path.read_bytes() == content.encode('utf-8'),
                      'saved_artifact_bytes', relative)
                artifacts_expected.add(relative)
                if path.is_file():
                    evidence_hashes[relative] = file_digest(path)

    # Every physical plan is represented once in raw usage, twice logically.
    physical = {key: sum(v[key] for v in direct.values()) for key in ('calls', 'tokens', 'input_tokens', 'output_tokens', 'unknown_usage_requests')}
    plans_usage = {key: sum(direct[f"{c['id']}/{c['condition']}/shared_plan"][key] for c in cases_list) for key in ('calls', 'tokens', 'unknown_usage_requests')}
    for key, target in (('calls', 'api_requests_started'), ('tokens', 'observed_tokens'), ('input_tokens', 'input_tokens'),
                        ('output_tokens', 'output_tokens'), ('unknown_usage_requests', 'unknown_usage_requests')):
        check(physical[key] == summary[target], 'global_physical_usage', key)
    for key in ('calls', 'tokens', 'unknown_usage_requests'):
        check(sum(row[key] for row in rows.values()) == physical[key] + plans_usage[key], 'global_logical_double_charge', key)
    check(len(records_all) == summary['api_responses_observed'] and len(requests_all) <= 4640, 'global_request_cap', 'observed totals and cap')
    global_numbers = sorted(r['global_number'] for r in requests_all)
    check(global_numbers == list(range(1, len(requests_all) + 1)) and summary['global_request_numbers_contiguous'] is True,
          'global_request_numbers', 'unique contiguous global reservations')
    ids = [e['record']['response_id'] for e in records_all]
    models = Counter(e['record']['model'] for e in records_all)
    check(all(type(value) is str and value for value in ids) and len(ids) == len(set(ids)) and summary['response_ids_unique'] is True,
          'response_ids', 'nonempty unique across all cases')
    check(len(models) <= 1 and all(type(model) is str and model for model in models) and sorted(models) == summary['observed_models'],
          'observed_model_identity', dict(models))
    actual_artifacts = {str(path.relative_to(evidence)) for path in (evidence / 'cases').glob('*/task_artifacts/**/*') if path.is_file()}
    check(actual_artifacts == artifacts_expected, 'artifact_inventory', {'expected': len(artifacts_expected), 'actual': len(actual_artifacts)})

    # Identical initial state and budget; the assigned display changes only one field.
    for case in cases_list:
        labels = [f"{case['id']}/{case['condition']}/{a}" for a in ARMS[1:]]
        pair = [first_act.get(label) for label in labels]
        if any(e is None for e in pair):
            prompt_pairs.append({'case': case['id'], 'status': 'UNAVAILABLE', 'assigned_statuses': [rows[l]['status'] for l in labels]})
            continue
        bodies = [e['body'] for e in pair]
        payloads = [json.loads(body['input'].split('Task JSON:\n', 1)[1]) for body in bodies]
        changed = [key for key in sorted(set(payloads[0]) | set(payloads[1])) if payloads[0].get(key) != payloads[1].get(key)]
        normalized = []
        for body, payload in zip(bodies, payloads):
            normalized.append({**body, 'input': {key: value for key, value in payload.items() if key != 'suggested_actions'}})
        equal = canonical(normalized[0]) == canonical(normalized[1])
        check(equal and set(changed) <= {'suggested_actions'}, 'advisory_only_initial_difference', case['id'])
        module, plan = modules[case['domain']], shared_by_case[case['id']]['plan']
        plan_cost = direct[f"{case['id']}/{case['condition']}/shared_plan"]
        for arm, payload in zip(ARMS[1:], payloads):
            state = module.initial(case)
            expected = module.observation(case, state, plan, 'P')
            expected.pop('permitted_actions', None)
            expected['suggested_actions'] = module.physical_actions(case) if arm == 'full_off' else module.scope(case, state, plan, 'H')
            expected.update(revision_available=False, remaining_calls=10 - plan_cost['calls'], total_logical_call_limit=10,
                            observed_logical_tokens=plan_cost['tokens'], logical_token_stop=30000,
                            notes='', last_events=[], used_revision_evidence=[])
            check(canonical(payload) == canonical(expected), 'initial_state_and_display', {'case': case['id'], 'arm': arm})
        prompt_pairs.append({'case': case['id'], 'status': 'PASS' if equal else 'FAIL',
                             'differing_payload_fields': changed, 'same_body_after_removing_suggestions': equal,
                             'first_request_numbers': [e['global_number'] for e in pair],
                             'physical_action_counts': [len(p['physical_actions']) for p in payloads],
                             'suggested_action_counts': [len(p['suggested_actions']) for p in payloads]})

    scheduler = journal(evidence / 'scheduler.jsonl', partial=not summary['schedule_completed'])
    starts, finishes, active, peak = [], [], set(), 0
    for event in scheduler:
        if event['kind'] == 'case_started':
            cid = event['case']
            check(cid not in active and cid not in starts, 'scheduler_once', cid)
            if starts:
                check(schedule_ids[0] in finishes, 'first_case_alone', cid)
            else:
                check(cid == schedule_ids[0] and event['mode'] == 'first_assigned_block_alone', 'first_case_alone', cid)
            starts.append(cid)
            active.add(cid)
            peak = max(peak, len(active))
            check(len(active) <= 4, 'scheduler_concurrency', len(active))
        elif event['kind'] == 'case_finished':
            check(event['case'] in active, 'scheduler_finish', event['case'])
            active.discard(event['case'])
            finishes.append(event['case'])
    check(starts == schedule_ids[:len(starts)], 'scheduler_no_outcome_selection', 'started cases form assigned prefix')
    check(not active and len(finishes) == len(starts), 'scheduler_drained', sorted(active))
    if summary['schedule_completed']:
        check(len(starts) == len(finishes) == 160 and all(row['status'] in FINAL for row in rows.values()), 'complete_coverage', '160 blocks / 480 resolved rows')
    check(bool(scheduler) and scheduler[-1]['kind'] == 'schedule_ended' and scheduler[-1]['coordinator'] == summary['coordinator'],
          'scheduler_final_snapshot', 'terminal coordinator matches aggregate')
    coord = summary['coordinator']
    if coord is not None:
        check(coord['requests'] == len(requests_all) and coord['responses'] == len(records_all), 'coordinator_counts', 'requests/responses')
        for field, header in (('minimum_rpm', 'x-ratelimit-limit-requests'), ('minimum_tpm', 'x-ratelimit-limit-tokens')):
            positive = [value for value in header_values[header] if value > 0]
            check(coord[field] == min(positive, default=0), 'coordinator_rate_limits', field)
        check(coord['max_observed_input_tokens'] == max((v.get('record', v.get('evidence', {})).get('input_tokens', 0) for v in records_all + errors_all), default=0),
              'coordinator_rate_limits', 'max observed input tokens')
        check(math.isclose(coord['current_interval'], expected_pacing(coord), rel_tol=1e-12, abs_tol=1e-12), 'coordinator_pacing', 'final interval')

    recomputed_pairs = {}
    for domain, section in (('allocation', 'primary'), ('artifact', 'artifact_descriptive')):
        for left, right in (('scoped_off', 'full_off'), ('scoped_off', 'F')):
            counts = Counter(wins=0, losses=0, ties=0, unresolved_pairs=0)
            for case in cases_list:
                if case['domain'] != domain:
                    continue
                ls, rs = [rows[f"{case['id']}/{case['condition']}/{arm}"]['status'] for arm in (left, right)]
                counts['unresolved_pairs' if ls not in FINAL or rs not in FINAL else 'ties' if ls == rs else 'wins' if ls == 'PASS' else 'losses'] += 1
            key = left + '-' + right
            saved = summary['analysis'][section]['comparisons'][key]
            check(all(saved[k] == value for k, value in counts.items()), 'paired_outcome_counts', domain + '/' + key)
            result = dict(counts)
            if domain == 'allocation' and not counts['unresolved_pairs']:
                wins, losses = counts['wins'], counts['losses']
                discordant = wins + losses
                p = sum(math.comb(discordant, j) for j in range(wins, discordant + 1)) / 2 ** discordant
                difference = (wins - losses) / 128
                check(math.isclose(saved['one_sided_exact_p'], p, rel_tol=1e-11, abs_tol=1e-14) and saved['risk_difference'] == difference,
                      'independent_exact_p_difference', key)
                result.update(one_sided_exact_p=p, risk_difference=difference)
            elif domain == 'allocation':
                check(saved['one_sided_exact_p'] is None and saved['risk_difference_interval'] is None, 'no_complete_case_inference', key)
            recomputed_pairs[domain + '/' + key] = result
    if not summary['schedule_completed']:
        check(summary['analysis']['primary_decision'] == 'UNCERTAIN', 'global_stop_inference', summary['analysis']['primary_decision'])
    price = protocol['price_reference']
    estimate = round((physical['input_tokens'] * price['standard_input_usd_per_million'] +
                      physical['output_tokens'] * price['standard_output_usd_per_million']) / 1_000_000, 8)
    check(estimate == summary['estimated_standard_uncached_usd'] and summary['billing_receipt_observed'] is False,
          'usage_cost_estimate', 'frozen standard uncached rates; estimate, not receipt')
    ordered_requests = sorted(requests_all, key=lambda r: r['global_number'])
    times = [datetime.fromisoformat(r['recorded_at_utc']).timestamp() for r in ordered_requests if r.get('recorded_at_utc')]
    gaps = [b - a for a, b in zip(times, times[1:])]
    complete = summary['schedule_completed'] and not unavailable and not unresolved
    return {'review': 'FAIL' if failures else 'PASS' if complete else 'UNCERTAIN',
            'bookkeeping_consistency': 'FAIL' if failures else 'PASS', 'api_requests_during_review': 0,
            'method': 'Separate raw accounting, independent root grading, frozen initial-state reconstruction, exact initial body comparison, and integer-binomial paired p-value reconstruction; no runner or analysis execution.',
            'limitations': ['Second implementation by the same research assistant, not independent third-party research attestation.',
                            'Internal consistency is not provider-signed evidence or proof that no unreported runs exist.',
                            'Initial-state body comparison isolates suggested_actions only. Later actions, histories, and model randomness may diverge.',
                            'Observed-model consistency does not reveal provider hardware, clock, internal batching, or server randomness.',
                            'Wall-time event gaps are descriptive; monotonic reservation timestamps are not stored, so timing is not an external pacing attestation.',
                            'The confidence-interval implementation is covered by frozen source tests; this review separately reconstructs paired counts and exact p-values, not confidence intervals.'],
            'checks': dict(checks), 'failures': failures, 'unavailable': unavailable, 'unresolved_requests': unresolved,
            'manifest_sha256': digest(manifest), 'source_files_checked': len(source_hashes), 'nested_manifests': nested_manifests,
            'evidence_sha256': evidence_hashes, 'execution': execution,
            'coverage': {'cases_with_journals': len(case_events), 'assigned_cases': 160, 'assigned_rows': len(rows),
                         'schedule_completed': summary['schedule_completed'], 'complete_evidence': complete},
            'physical': {**physical, 'requests': len(requests_all), 'responses': len(records_all), 'errors': len(errors_all),
                         'incomplete_responses': sum(e['record']['status'] == 'incomplete' for e in records_all),
                         'unique_response_ids': len(set(ids)), 'requested_model': api['model'], 'observed_models': dict(models),
                         'by_case': physical_cases, 'estimated_standard_uncached_usd': estimate, 'billing_receipt_observed': False},
            'assigned': {'rows': len(rows), 'status_counts': dict(Counter(r['status'] for r in rows.values())),
                         'logical_calls': sum(r['calls'] for r in rows.values()), 'logical_tokens': sum(r['tokens'] for r in rows.values()),
                         'physical_shared_plan_calls': plans_usage['calls'], 'shared_plan_observed_tokens': plans_usage['tokens']},
            'independent_root_results': root_results, 'task_artifacts_checked': len(artifacts_expected),
            'recorded_operation_status_counts': dict(operation_statuses), 'first_act_prompt_pairs': prompt_pairs,
            'recomputed_pairs': recomputed_pairs, 'recorded_primary_decision': summary['analysis']['primary_decision'],
            'resources': {'response_elapsed_seconds': {k: distribution(v) for k, v in latencies.items()},
                          'global_request_event_gaps_seconds_descriptive': distribution(gaps),
                          'maximum_scheduled_concurrent_cases': peak,
                          'safe_rate_headers': {k: distribution(v) for k, v in sorted(header_values.items())},
                          'final_coordinator': coord,
                          'measurement_conditions': {'provider_hardware_clock_internal_batch': 'unobserved',
                                                     'process_workers_after_first_counted_block': 4, 'max_actions_per_response': 12,
                                                     'max_output_tokens': 1200, 'reasoning': 'low'}}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-dir', type=Path, required=True)
    parser.add_argument('--repo', type=Path, help='Clone root; otherwise discovered from cwd and script ancestors')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve() if args.repo else discover_repo()
    if repo is None:
        parser.error('Could not discover the clone root; provide --repo /path/to/hiergoal-lab')
    evidence = args.evidence_dir.resolve()
    output = args.output.resolve() if args.output else evidence.parent / 'replication_integrity_review.json'
    if output.is_relative_to(evidence):
        parser.error('--output must be outside the immutable raw evidence directory')
    try:
        result = review(repo, evidence)
    except Exception as exc:
        result = {'review': 'UNCERTAIN', 'bookkeeping_consistency': 'NOT_COMPLETED', 'api_requests_during_review': 0,
                  'reason': 'Review could not finish; no passing conclusion inferred.',
                  'exception_type': type(exc).__name__, 'exception_message': str(exc), 'failures': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    small = {key: result[key] for key in ('review', 'bookkeeping_consistency', 'api_requests_during_review', 'manifest_sha256',
                                         'source_files_checked', 'coverage', 'assigned', 'recorded_primary_decision', 'failures',
                                         'exception_type', 'exception_message', 'missing_evidence') if key in result}
    if 'physical' in result:
        small['physical'] = {key: value for key, value in result['physical'].items() if key != 'by_case'}
    print(json.dumps(small, ensure_ascii=False, allow_nan=False))
    raise SystemExit(0 if result['review'] == 'PASS' else 1)


if __name__ == '__main__':
    main()

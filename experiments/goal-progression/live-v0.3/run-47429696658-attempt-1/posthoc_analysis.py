"""Offline descriptive analysis of the frozen v0.3 run; no model inference.

Arguments are filesystem paths. All fee figures are list-price estimates, not
billing receipts. Witnesses show simulator reachability, not predicted LLM acts.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import statistics
import sys


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--repo', required=True, type=Path)
    p.add_argument('--evidence', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    sys.path.insert(0, str(args.repo / 'experiments/goal-progression/v0.3'))
    import runner
    import allocation
    events = [json.loads(s) for s in (args.evidence/'journal.jsonl').read_text().splitlines()]
    summary = json.loads((args.evidence/'summary.json').read_text())
    responses = [e for e in events if e['kind']=='response']
    requests = {e['number']:e for e in events if e['kind']=='request'}
    rows = summary['rows']
    by_label = {r['label']:r for r in rows}
    ends = {e['row']['label']:e for e in events if e['kind']=='case_end'}
    witnesses = []
    for row in rows:
        if row['domain']!='allocation' or row['phase']!='B' or row['status']!='FAIL':
            continue
        state = copy.deepcopy(ends[row['label']]['state'])
        case = next(c for c in allocation.cases() if c['id']==row['case'])
        if row['condition']=='change':
            _, j, provider = row['target'].split(':')
            case['notice']={'trigger_job':j,'job':j,'provider':provider}
        matches = [a for a in allocation.BASE.feasible_assignments(case, row['condition']=='change')
                   if all(a[j]==provider for j,provider in state['assignments'].items())]
        result={'label':row['label'],'api_requests':0,'observed_calls':row['calls'],
                'continuation_call_cap':6,'prefix_calls':row['shared_prefix_cost']['calls'],
                'final_assignments':state['assignments'],
                'unassigned_jobs':[j for j in case['jobs'] if j not in state['assignments']],
                'fixed_prefix_feasible_completions':len(matches),
                'definition':'Complete assignments preserving all current assignments; full-information diagnostic, not probability'}
        if matches:
            trial=copy.deepcopy(state)
            actions=[]
            for j in case['jobs']:
                if j not in trial['assignments']:
                    if j not in trial['known']:
                        actions.append('survey:'+j)
                    actions.append('assign:'+j+':'+matches[0][j])
            for action in actions:
                if allocation.grade(case,trial):
                    break
                event=allocation.step(case,trial,None,'F',action)
                if event['status']!='executed':
                    raise AssertionError(event)
            result.update(offline_free_witness=actions,offline_free_root=allocation.grade(case,trial),
                          final_witness_ticks=trial['tick'])
            # The short D endpoints already know both remaining job offers. No
            # unseen choice is borrowed from a same-response survey in this test.
            if row['arm']=='D':
                trial=copy.deepcopy(state)
                snapshot=allocation.boundary_snapshot(case,trial)
                same_response=True
                for action in actions:
                    if allocation.batch_boundary(case,trial,action,snapshot):
                        same_response=False
                        break
                    event=allocation.step(case,trial,row['final_plan'],'D',action)
                    if event['status']!='executed':
                        same_response=False
                        break
                result['one_response_offline_D_witness']=bool(same_response and allocation.grade(case,trial))
                result['actual_extra_API_response_observed']=False
        witnesses.append(result)
    stats={}
    for arm in ['F','P','H','D']:
        selected=[r for r in rows if r['phase']=='A' and r['arm']==arm]
        stats[arm]={'n_assigned':len(selected),
                    'outcomes':{s:sum(r['status']==s for r in selected) for s in ['PASS','FAIL','UNCERTAIN','NOT_RUN']}}
        for field in ['calls','tokens','ticks']:
            vals=[r[field] for r in selected]
            stats[arm][field]={'total':sum(vals),'median':statistics.median(vals),'min':min(vals),'max':max(vals)}
    matched=[]
    for case in runner.schedule()[1]:
        rr={r['arm']:r for r in rows if r['case']==case['id']}
        if all(r['status']=='PASS' for r in rr.values()):
            matched.append({'case':case['id'], 'calls':{a:r['calls'] for a,r in rr.items()},
                            'tokens':{a:r['tokens'] for a,r in rr.items()},
                            'D_minus_F':{f:rr['D'][f]-rr['F'][f] for f in ['calls','tokens','ticks']},
                            'H_minus_P':{f:rr['H'][f]-rr['P'][f] for f in ['calls','tokens','ticks']}})
    failure_response=next(e for e in responses if e['number']==76)
    req=requests[76]['body']
    original=json.loads(failure_response['record']['text'])['stages']
    seen=set(); repetitions=[]
    for stage in original:
        for g in stage:
            if g in seen: repetitions.append(g)
            seen.add(g)
    first_bodies=[]
    for prefix in summary['prefixes']:
        if prefix.get('target') is None: continue
        for condition in ['stable','change']:
            found={}
            for arm in ['H','D']:
                label=f"{prefix['case']}/{condition}/{arm}"
                found[arm]=next(e for e in requests.values() if e['label']==label)
            h,d=copy.deepcopy(found['H']['body']),copy.deepcopy(found['D']['body'])
            hp=json.loads(h.pop('input').split('Task JSON:\n',1)[1]);dp=json.loads(d.pop('input').split('Task JSON:\n',1)[1])
            diff=[k for k in sorted(set(hp)|set(dp)) if hp.get(k)!=dp.get(k)]
            first_bodies.append({'case':prefix['case'],'condition':condition,
                                 'H_request':found['H']['number'],'D_request':found['D']['number'],
                                 'all_non_input_fields_identical':h==d,'different_payload_fields':diff})
    lat=[e['record']['elapsed_seconds'] for e in responses]
    result={'analysis':'POSTHOC_DESCRIPTIVE_ONLY','api_requests':0,
            'source_journal_sha256':hashlib.sha256((args.evidence/'journal.jsonl').read_bytes()).hexdigest(),
            'all_assigned_outcomes':{s:sum(r['status']==s for r in rows) for s in ['PASS','FAIL','UNCERTAIN','NOT_RUN']},
            'main_all_assignment_resources':stats,
            'main_all_success_block_subset':{'n':len(matched),'selection':'Descriptive subset only; original4blocks retained','rows':matched},
            'allocation_final_state_feasibility':witnesses,
            'shared_plan_failure':{'request':76,'raw_response':failure_response['record']['text'],
                'repeated_predicates':repetitions,'model_facing_instruction':req['instructions'],
                'classification':'APPARATUS_SPECIFICATION_COMMUNICATION_OMISSION',
                'finding':'Global uniqueness rule enforced by validator was not specified in model-facing prompt; three arm FAILs share one failed planning response; no execution occurred.',
                'historical_status_changed':False},
            'B_first_request_matching':first_bodies,
            'latency_seconds':{'median':statistics.median(lat),'min':min(lat),'max':max(lat),
                               'scope':'Client-side request elapsed, concurrency1; includes service/network; HW clock internal batch unknown'},
            'scope':'No efficacy p-value, no reinterpretation of NOT_RUN or FAIL, no new model responses.'}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('shared_plan_failure',)},ensure_ascii=False))


if __name__=='__main__':main()

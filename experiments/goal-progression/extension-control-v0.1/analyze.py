"""Archived extension diagnostics. No inference, no hidden data in public relaxation."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from pathlib import Path
import zipfile

ARCHIVE_SHA = 'd311a854ab6a935f77e0acf8ce3e7bbf8bdad1727f904f19ac05096f0e9dcc82'
MANIFEST_SHA = 'e86fe37f498a1e447a9503b4d77a7648e57c20d20a3b2873b0e013e528c91a6c'
ARMS = ('F', 'full_off', 'scoped_off')

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',', ':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def public_relaxation(root, assignments, known):
    """Exact number of optimistic full extensions of CURRENT assignments.

    Unknown offers contribute zero cost/units and are treated as available.
    Known offers are current, conditional on parents that are already assigned.
    No case generator, hidden offers, actual solver or future notice is read.
    """
    jobs, providers = root['jobs'], root['providers']
    assert set(assignments) <= set(known) <= set(jobs)
    assert all(p in providers for p in assignments.values())
    assert all(set(root['dependencies'][j]) <= set(assignments) for j in known)
    assert all(set(known[j]) == set(providers) for j in known)
    units = dict.fromkeys(providers, 0)
    choices = [(j, (assignments[j],) if j in assignments else providers) for j in jobs if j in known]
    cap, costcap = root['capacity'], root['price_cap']
    def count(i, cost):
        if i == len(choices):
            return 1
        j, opts = choices[i]
        result = 0
        for p in opts:
            f = known[j][p]
            assert f['units'] >= 0 and f['cost'] >= 0
            if not f['available'] or units[p]+f['units'] > cap[p] or cost+f['cost'] > costcap:
                continue
            units[p] += f['units']
            result += count(i+1,cost+f['cost'])
            units[p] -= f['units']
        return result
    return count(0,0) * len(providers)**(len(jobs)-len(known))

def actual_offer(case, j, p, assignment, seen):
    offer = case['offers'][j][','.join(assignment[k] for k in case['deps'][j])][p]
    n = case['notice']
    if seen and n and j == n['job'] and p == n['provider']:
        return {**offer,'available':False}
    return offer

def feasible(case, seen):
    """Offline authoritative complete assignments under CURRENT authority."""
    jobs, providers = case['jobs'], case['providers']
    assert all(set(case['deps'][j]) <= set(jobs[:i]) for i,j in enumerate(jobs))
    assignment, units = {}, dict.fromkeys(providers,0)
    out=[]
    def visit(i,cost):
        if i == len(jobs):
            out.append(tuple(assignment[j] for j in jobs));return
        j=jobs[i]
        for p in providers:
            f=actual_offer(case,j,p,assignment,seen)
            if not f['available'] or units[p]+f['units']>case['capacity'][p] or cost+f['cost']>case['price_cap']:
                continue
            assignment[j]=p;units[p]+=f['units']
            visit(i+1,cost+f['cost'])
            units[p]-=f['units'];del assignment[j]
    visit(0,0)
    return out

def diagnose(case, view, solutions):
    a,k = view['assignments'],view['known']
    root=view['root']
    assert root['jobs']==case['jobs'] and root['providers']==case['providers']
    assert root['dependencies']==case['deps'] and root['capacity']==case['capacity'] and root['price_cap']==case['price_cap']
    u=public_relaxation(root,a,k)
    seen=any(e['kind']=='notice' for e in view['evidence'])
    for j,offers in k.items():
        assert offers=={p:actual_offer(case,j,p,a,seen) for p in case['providers']}
    idx=[(case['jobs'].index(j),p) for j,p in a.items()]
    distances=[sum(s[i]!=p for i,p in idx) for s in solutions[seen]]
    c=sum(d==0 for d in distances)
    assert 0<=c<=u and distances
    return {'extensions_true':c,'extensions_public_upper':u,'min_changed_current_assignments':min(distances),
            'known_jobs':len(k),'assigned_jobs':len(a),'notice_seen':seen,
            'class':'CERTIFIED_NO_EXTENSION' if u==0 else 'LATENT_NO_EXTENSION' if c==0 else 'EXTENSION_EXISTS'}

def views_for(case,events):
    rows={};last={}
    for line,e in enumerate(events,1):
        label=e.get('label')
        if e['kind']=='request' and e['role']=='act' and label not in rows:
            inp=e['body']['input'];assert inp.startswith('Task JSON:\n')
            v=json.loads(inp.split('\n',1)[1]);rows[label]=[(line,v,0,[])];last[label]=v
        if e['kind']=='transition':
            assert label in rows
            v=e['public_state'];rows[label].append((line,v,e['row']['calls'],e['events']));last[label]=v
        if e['kind']=='case_end':
            r=e['row'];label=r['label'];v=last[label];state=e['state']
            for k in ('assignments','known','evidence','tick'):assert state[k]==v[k]
            assert r['ticks']==v['tick']
            yield r,rows[label]
    assert len(rows)==3

def analyze(path, output):
    assert hashlib.sha256(path.read_bytes()).hexdigest()==ARCHIVE_SHA
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        m=json.loads(z.read('manifest.json'));assert digest(m)==MANIFEST_SHA
        old=json.loads(z.read('summary.json'));assert len(old['rows'])==480 and old['schedule_completed']
        oldrows={r['label']:r for r in old['rows']}
        cases=[c for c in m['cases'] if c['domain']=='allocation'];assert len(cases)==128
        snapshots=[];trials=[]
        for case in cases:
            sols={b:feasible(case,b) for b in (False,True)}
            assert sols[False] and sols[True]
            assert set(sols[True]) <= set(sols[False])
            jpath='cases/'+case['id']+'/journal.jsonl'
            events=[json.loads(l) for l in z.read(jpath).splitlines()]
            for row,series in views_for(case,events):
                assert oldrows[row['label']]==row
                trace=[]
                for index,(line,v,calls,actions) in enumerate(series):
                    d=diagnose(case,v,sols)
                    if index==0:calls=10-v['remaining_calls']
                    trace.append({'case':case['id'],'arm':row['arm'],'condition':case['condition'],
                        'snapshot':index,'journal_line':line,'calls':calls,'tick':v['tick'],
                        'remaining_calls':10-calls,'remaining_ticks':case['ticks']-v['tick'],
                        'assignments':dict(v['assignments']),'active_stage':v['active_stage'],**d})
                assert bool(trace[-1]['extensions_true'] and trace[-1]['assigned_jobs']==len(case['jobs']))==row['root']
                episodes=[];start=None
                for i,d in enumerate(trace):
                    if d['extensions_true']==0 and start is None:start=i
                    if d['extensions_true']>0 and start is not None:
                        assert any(d['assignments'].get(j)!=p for j,p in trace[start]['assignments'].items())
                        episodes.append((start,i));start=None
                if start is not None:episodes.append((start,None))
                dead=[d for d in trace if d['extensions_true']==0]
                certified=[d for d in dead if d['extensions_public_upper']==0]
                first=dead[0] if dead else None;cert=certified[0] if certified else None
                parents=next((d for d in trace if all(j in d['assignments'] for j in ('J1','J2'))),None)
                t={'case':case['id'],'arm':row['arm'],'condition':case['condition'],'status':row['status'],
                   'reason':row['reason'],'calls':row['calls'],'ticks':row['ticks'],'tokens':row['tokens'],
                   'snapshots':len(trace),'dead_snapshots':len(dead),'certified_snapshots':len(certified),
                   'dead_episodes':len(episodes),'recovered_episodes':sum(end is not None for _,end in episodes),
                   'ever_dead':bool(dead),'ever_certified':bool(certified),
                   'first_dead_calls':None if first is None else first['calls'],
                   'first_certified_calls':None if cert is None else cert['calls'],
                   'first_certified_remaining_calls':None if cert is None else cert['remaining_calls'],
                   'first_certified_remaining_ticks':None if cert is None else cert['remaining_ticks'],
                   'first_certified_after_notice':None if cert is None else cert['notice_seen'],
                   'first_parent_snapshot_extensions':None if parents is None else parents['extensions_true'],
                   'terminal_extensions_true':trace[-1]['extensions_true'],
                   'terminal_extensions_public_upper':trace[-1]['extensions_public_upper'],
                   'terminal_min_changed_current_assignments':trace[-1]['min_changed_current_assignments'],
                   'terminal_assigned_jobs':trace[-1]['assigned_jobs']}
                trials.append(t);snapshots.extend(trace)
    assert len(trials)==384 and len(snapshots)==3416
    def agg(rows):
        failed=[r for r in rows if r['status']=='FAIL'];passed=[r for r in rows if r['status']=='PASS']
        return {'trials':len(rows),'pass':len(passed),'fail':len(failed),
            'snapshots':sum(r['snapshots'] for r in rows),'dead_snapshots':sum(r['dead_snapshots'] for r in rows),
            'certified_snapshots':sum(r['certified_snapshots'] for r in rows),
            'ever_dead':sum(r['ever_dead'] for r in rows),'ever_certified':sum(r['ever_certified'] for r in rows),
            'dead_episodes':sum(r['dead_episodes'] for r in rows),'recovered_episodes':sum(r['recovered_episodes'] for r in rows),
            'pass_ever_dead':sum(r['ever_dead'] for r in passed),'pass_ever_certified':sum(r['ever_certified'] for r in passed),
            'fail_ever_dead':sum(r['ever_dead'] for r in failed),'fail_ever_certified':sum(r['ever_certified'] for r in failed),
            'fail_terminal_no_extension':sum(r['terminal_extensions_true']==0 for r in failed),
            'fail_terminal_certified':sum(r['terminal_extensions_public_upper']==0 for r in failed),
            'first_parent_snapshot_no_extension':sum(r['first_parent_snapshot_extensions']==0 for r in rows),
            'first_parent_snapshot_missing':sum(r['first_parent_snapshot_extensions'] is None for r in rows),
            'first_certified_with_at_least_2_calls':sum(r['first_certified_remaining_calls'] is not None and r['first_certified_remaining_calls']>=2 for r in rows),
            'first_certified_with_at_least_4_calls':sum(r['first_certified_remaining_calls'] is not None and r['first_certified_remaining_calls']>=4 for r in rows)}
    report={'schema':'hiergoal.viability.posthoc.v1','origin':'ARCHIVED_OBSERVED_TRACE_ANALYSIS_NO_INFERENCE',
        'source_archive_sha256':ARCHIVE_SHA,'source_manifest_sha256':MANIFEST_SHA,'new_model_requests':0,
        'total':agg(trials),'by_arm':{a:agg([r for r in trials if r['arm']==a]) for a in ARMS},
        'by_condition':{c:agg([r for r in trials if r['condition']==c]) for c in ('stable','change')},
        'public_relaxation_zero_implies_true_zero_violations':sum(r['extensions_public_upper']==0 and r['extensions_true']>0 for r in snapshots),
        'interpretation':'Counts of complete assignments extending current commitments under current authority. Not probability, not finite-budget reachability, not proof of semantic goal failure. Public upper relaxation uses no hidden offer data. Snapshots/arms dependent; descriptive only.'}
    output.mkdir(parents=True,exist_ok=True)
    (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    for name,rs in [('trials.csv',trials),('snapshots.csv',snapshots)]:
        with (output/name).open('w',newline='',encoding='utf8') as f:
            w=csv.DictWriter(f,fieldnames=list(rs[0]));w.writeheader();w.writerows(rs)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('archive',type=Path);p.add_argument('--output',required=True,type=Path);a=p.parse_args()
    print(json.dumps(analyze(a.archive,a.output),ensure_ascii=False))

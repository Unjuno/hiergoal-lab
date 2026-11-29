"""Exact finite enumeration; no model, no HTTP. All assigned cells retained."""
from collections import defaultdict, deque
import argparse, copy, csv, itertools, json, platform, sys, time
from fractions import Fraction as F
from pathlib import Path
from lab import *
if not __debug__: raise RuntimeError("Do not disable audit assertions")

def independent_grade(w):
    # Reconstruct validity from the saved receipt graph, bottom up, independently
    # of World.valid and the compressed transition.
    s=w.snapshot(); flags=[]
    for i,r in enumerate(s['receipts']):
        parents=w.task.deps[i]
        flags.append(bool(r is not None and ((not parents and r['epoch']==s['epoch'] and not r['inputs']) or
            (parents and all(flags[j] for j in parents) and list(r['inputs'])==[s['receipts'][j]['revision'] for j in parents]))))
    return sum(1<<i for i,v in enumerate(flags) if v)

def enumerate_states(t,arm):
    w=World(t,arm); q=deque([w]); seen={abstract(w)}; count=0; shortest=None; invalid_witness=None; paths={abstract(w):[]}; blocked=0
    while q:
        w=q.popleft(); s=abstract(w); hist=paths[s]
        assert independent_grade(w)==s.valid
        if s.outcome!='running':
            if s.outcome=='success' and shortest is None: shortest=hist
            if s.outcome=='invalid_release' and invalid_witness is None: invalid_witness=hist
            continue
        for a in t.actions:
            c=copy.deepcopy(w); ev=c.step(a); st,m=transition(t,arm,s,a); count+=1
            assert abstract(c)==st,(t,arm,s,a,st,abstract(c))
            assert independent_grade(c)==st.valid
            assert (int(ev['kind']=='blocked'),int(ev['invalid_build']),int(ev['redundant_build']),int(ev['kind']=='adapted'))==m
            assert c.task.root_hash==t.root_hash
            if ev['kind']=='blocked':
                blocked+=1; assert c.receipts==w.receipts and c.legacy_built==w.legacy_built and c.waived==w.waived
            if st not in seen: seen.add(st);paths[st]=hist+[a];q.append(c)
    return {'task_id':t.id,'arm':arm,'states':len(seen),'transitions_checked':count,'blocked_transitions':blocked,'shortest_success':shortest,'invalid_release_witness':invalid_witness}

def exact(t,arm,policy,eps):
    states={S():F(1)}; totals=[F(0)]*5; terminal=defaultdict(F)
    # These expectations include blocked actions and unsuccessful trials.
    while states:
        nxt=defaultdict(F)
        for s,p in states.items():
            if s.outcome!='running': terminal[s.outcome]+=p; continue
            for a,pa in distribution(t,arm,s,policy,eps):
                if not pa: continue
                ns,m=transition(t,arm,s,a); mass=p*pa; nxt[ns]+=mass
                totals[0]+=mass
                for i,x in enumerate(m,1): totals[i]+=mass*x
        states=nxt
    assert sum(terminal.values())==1
    return {'success':terminal['success'],'invalid_release':terminal['invalid_release'],'budget_failure':terminal['budget'],'ticks':totals[0],'blocked':totals[1],'invalid_builds':totals[2],'redundant_builds':totals[3],'waivers':totals[4]}

def oracle_value(t,arm):
    # Reachability gives the best possible deterministic success (0 or 1).
    @lru_cache(None)
    def v(s):
        if s.outcome!='running': return int(s.outcome=='success')
        return max(v(transition(t,arm,s,a)[0]) for a in t.actions)
    return v(S())

def fstr(v): return str(v) if isinstance(v,F) else v

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);a=p.parse_args(); out=a.output; out.mkdir(parents=True,exist_ok=False); start=time.monotonic();cfg=PROTOCOL['offline']; reach=[]; rows=[]; inclusion=0
    for graph,sc in itertools.product(cfg['graphs'],cfg['scenarios']):
        print('Reachability:',graph,sc,flush=True)
        t=small(graph,sc,cfg['reachability_budget']); rr=[enumerate_states(t,arm) for arm in cfg['arms']]; reach+=rr
        shortest={r['arm']:len(r['shortest_success']) if r['shortest_success'] else None for r in rr}
        assert shortest['A'] is not None
        for arm in ('C','E','D'):
            assert shortest[arm] is None or shortest['A']<=shortest[arm]
        assert all(r['invalid_release_witness'] is None for r in rr if r['arm'] in ('C','E','D'))
        for b in cfg['budgets']:
            t=small(graph,sc,b); opt={arm:oracle_value(t,arm) for arm in cfg['arms']}
            assert opt['A']>=max(opt.values());inclusion+=4
            for policy,noise,arm in itertools.product(cfg['policies'],cfg['noise'],cfg['arms']):
                vals=exact(t,arm,policy,F(noise)); assert vals['success']<=opt[arm]
                if arm in ('C','E','D'): assert vals['invalid_release']==0
                rows.append({'graph':graph,'scenario':sc,'budget':b,'policy':policy,'noise':noise,'arm':arm,'optimal':opt[arm],**vals})
    assert len(rows)==len(cfg['graphs'])*len(cfg['scenarios'])*len(cfg['budgets'])*len(cfg['policies'])*len(cfg['noise'])*len(cfg['arms'])
    save(out/'exact.json',[{k:fstr(v) for k,v in r.items()} for r in rows]);save(out/'reachability.json',reach)
    with (out/'cells.csv').open('w',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=list(rows[0]));w.writeheader();w.writerows({k:float(v) if isinstance(v,F) else v for k,v in r.items()} for r in rows)
    comps=[]
    # All cells equally weighted only as finite design diagnostics, never population estimates.
    for policy,noise in itertools.product(cfg['policies'],cfg['noise']):
        subset=[r for r in rows if r['policy']==policy and r['noise']==noise]; groups=defaultdict(dict)
        for r in subset: groups[(r['graph'],r['scenario'],r['budget'])][r['arm']]=r
        for hi,lo in [('B','A'),('C','B'),('C','E'),('E','A'),('D','C'),('D','A')]:
            diffs=[g[hi]['success']-g[lo]['success'] for g in groups.values()];fatal=[g[hi]['invalid_release']-g[lo]['invalid_release'] for g in groups.values()]
            comps.append({'policy':policy,'noise':noise,'contrast':hi+'-'+lo,'cells':len(diffs),'higher':sum(x>0 for x in diffs),'ties':sum(x==0 for x in diffs),'lower':sum(x<0 for x in diffs),'mean_success_pp':float(sum(diffs)/len(diffs)*100),'mean_invalid_release_pp':float(sum(fatal)/len(fatal)*100)})
    save(out/'comparisons.json',comps)
    summary={'apparatus':'PASS','llm_efficacy':'UNCERTAIN','api_requests':0,'exact_cells':len(rows),'reachability_cases':len(reach),'abstract_states_summed':sum(x['states'] for x in reach),'transition_checks':sum(x['transitions_checked'] for x in reach),'optimal_inclusion_checks':inclusion,'elapsed_seconds':time.monotonic()-start,'python':sys.version,'platform':platform.platform(),'processor':platform.processor(),'protocol_sha256':filehash(ROOT/'protocol.json'),'note':'abstract-state representative cross-check; not exhaustive distinct raw histories or independent policy validation'}
    save(out/'summary.json',summary); print(canonical(summary),flush=True)
if __name__=='__main__': main()

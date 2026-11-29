"""Post-run numerical check. Backward recursion versus frozen forward propagation.
Shares the transition and proposal contracts; not an independent model or new data.
"""
from functools import lru_cache
from fractions import Fraction as F
import json,itertools,time
from pathlib import Path
from lab import *
if not __debug__: raise RuntimeError('audit assertions required')
KEYS=('success','invalid_release','budget_failure','ticks','blocked','invalid_builds','redundant_builds','waivers')
def backward(t,arm,policy,eps):
    @lru_cache(None)
    def go(s):
        if s.outcome!='running':return tuple(F(int(s.outcome==x)) for x in ('success','invalid_release','budget'))+(F(0),)*5
        out=[F(0)]*8
        p=proposal(t,arm,s,policy)
        for a in t.actions:
            weight=(1-eps if a==p else F(0))+eps/F(len(t.actions))
            if not weight:continue
            ns,m=transition(t,arm,s,a)
            future=go(ns)
            for i,increment in enumerate((0,0,0,1,*m)):
                out[i]+=weight*(future[i]+increment)
        return tuple(out)
    return go(S())

def main():
    out=ROOT/'results/v0.3';rows=json.loads((out/'exact.json').read_text());cfg=PROTOCOL['offline'];n=0;start=time.monotonic()
    expected=set(itertools.product(cfg['graphs'],cfg['scenarios'],cfg['budgets'],cfg['policies'],cfg['noise'],cfg['arms']))
    for r in rows:
        k=tuple(r[x] for x in ('graph','scenario','budget','policy','noise','arm'));assert k in expected;expected.remove(k)
        t=small(*k[:3]);v=backward(t,k[-1],k[3],F(k[4]));assert v==tuple(F(r[x]) for x in KEYS),(k,v,r);n+=1
    assert not expected
    g={}
    for r in rows:g.setdefault(tuple(r[x] for x in ('graph','scenario','budget','policy','noise')), {})[r['arm']]=r
    normal=[v for k,v in g.items() if k[1] in ('stable','update')]
    assert len(normal)==72
    for v in normal:assert F(v['C']['success'])==F(v['E']['success'])
    out={'status':'PASS','exact_cells_checked':n,'scalar_metrics_per_cell':8,'exact_scalar_checks':n*8,'normal_C_E_success_ties':len(normal),'elapsed_seconds':time.monotonic()-start,'method':'backward recurrence shares frozen transition and proposal; production receipt projection verified separately','api_requests':0}
    print(canonical(out));save(ROOT/'results/audit.json',out)
if __name__=='__main__':main()

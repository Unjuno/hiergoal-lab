"""Separate vectorized complete-product check; no imports from primary analyzer."""
import argparse, csv, hashlib, itertools, json, zipfile
from pathlib import Path
import numpy as np
parser=argparse.ArgumentParser()
parser.add_argument('archive',type=Path)
parser.add_argument('results',type=Path)
args=parser.parse_args()
archive=args.archive
base=args.results
assert hashlib.sha256(archive.read_bytes()).hexdigest()=='d311a854ab6a935f77e0acf8ce3e7bbf8bdad1727f904f19ac05096f0e9dcc82'
rows=list(csv.DictReader((base/'snapshots.csv').open()))
by={}
for r in rows:by.setdefault(r['case'],[]).append(r)
checks=0
with zipfile.ZipFile(archive) as z:
    m=json.loads(z.read('manifest.json'))
    for case in m['cases']:
        if case['domain']!='allocation':continue
        jobs=case['jobs'];ps=case['providers'];idx={j:i for i,j in enumerate(jobs)}
        grid=np.array(list(itertools.product(range(len(ps)),repeat=len(jobs))),dtype=np.int8)
        n=len(grid);valid=np.ones(n,dtype=bool);cost=np.zeros(n,dtype=int);u=np.zeros((n,len(ps)),dtype=int)
        for j in jobs:
            i=idx[j]
            for ctx,offers in case['offers'][j].items():
                deps=case['deps'][j]
                ctx_indices=[ps.index(p) for p in ctx.split(',')] if ctx else []
                mask=np.ones(n,dtype=bool)
                for p,v in zip(deps,ctx_indices):mask &= grid[:,idx[p]]==v
                for pi,p in enumerate(ps):
                    sel=mask&(grid[:,i]==pi);f=offers[p]
                    valid[sel]&=f['available'];cost[sel]+=f['cost'];u[sel,pi]+=f['units']
        valid &= (cost<=case['price_cap']) & np.all(u<=np.array([case['capacity'][p] for p in ps]),axis=1)
        after=valid.copy();notice=case['notice']
        if notice:after &= grid[:,idx[notice['job']]]!=ps.index(notice['provider'])
        events=[json.loads(l) for l in z.read('cases/'+case['id']+'/journal.jsonl').splitlines()]
        for r in by[case['id']]:
            event=events[int(r['journal_line'])-1]
            v=event['public_state'] if event['kind']=='transition' else json.loads(event['body']['input'].split('\n',1)[1])
            x,k=v['assignments'],v['known'];dist=np.zeros(n,dtype=int)
            for j,p in x.items():dist+=grid[:,idx[j]]!=ps.index(p)
            kept=dist==0;truth=after if any(e['kind']=='notice' for e in v['evidence']) else valid
            public=kept.copy();cost2=np.zeros(n,dtype=int);u2=np.zeros((n,len(ps)),dtype=int)
            for j,offers in k.items():
                for pi,p in enumerate(ps):
                    sel=grid[:,idx[j]]==pi;f=offers[p]
                    public[sel]&=f['available'];cost2[sel]+=f['cost'];u2[sel,pi]+=f['units']
            public &= (cost2<=case['price_cap']) & np.all(u2<=np.array([case['capacity'][p] for p in ps]),axis=1)
            assert np.count_nonzero(truth&kept)==int(r['extensions_true'])
            assert np.count_nonzero(public)==int(r['extensions_public_upper'])
            assert int(dist[truth].min())==int(r['min_changed_current_assignments'])
            assert not np.any(truth&kept&~public)
            checks+=1
assert checks==3416
report={'method':'Separate NumPy full Cartesian product (3^8 assignments per case), no import of primary DFS analysis','snapshots':checks,'scalar_checks':3*checks,'set_containment_checks':checks,'mismatches':0,'new_api_requests':0,'numpy_version':np.__version__}
(base/'independent_check.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))

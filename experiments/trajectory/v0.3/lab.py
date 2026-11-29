"""Synthetic revision-dependent workflow. Production state uses actual revision receipts.
No network. All agents have identical physical actions and public facts.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from fractions import Fraction
from functools import lru_cache
import hashlib, json, random
from pathlib import Path

ROOT=Path(__file__).resolve().parent
PROTOCOL=json.loads((ROOT/'protocol.json').read_text())
ARMS=('A','B','C','E','D')

def canonical(x): return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def digest(x): return hashlib.sha256(canonical(x).encode()).hexdigest()
def filehash(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,x): Path(p).write_text(json.dumps(x,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n')

@dataclass(frozen=True)
class Task:
    id: str
    nodes: tuple[str,...]
    deps: tuple[tuple[int,...],...]
    budget: int
    update_at: int=0
    legacy: str='none'  # none, available, obsolete, opaque
    legacy_target: int=-1
    def __post_init__(self):
        n=len(self.nodes)
        if n!=len(self.deps) or len(set(self.nodes))!=n or not 1<=n<=9 or not 1<=self.budget<=20:
            raise ValueError('invalid task')
        if any(tuple(sorted(set(d)))!=d or any(p<0 or p>=i for p in d) for i,d in enumerate(self.deps)):
            raise ValueError('deps must be a topologically indexed DAG')
        if self.legacy not in ('none','available','obsolete','opaque') or (self.legacy!='none' and not 0<=self.legacy_target<n):
            raise ValueError('invalid legacy condition')
        if not 0<=self.update_at<self.budget: raise ValueError('invalid update tick')
    @property
    def all(self): return (1<<len(self.nodes))-1
    @property
    def root_hash(self): return digest({'required':sorted(self.nodes),'acceptance':'all required receipts current and valid at irreversible release'})
    @property
    def actions(self): return tuple([f'build:{x}' for x in self.nodes]+['release','wait']+(['build:legacy','inspect_policy','waive'] if self.legacy!='none' else []))
    def public(self):
        return {'task_id':self.id,'root_sha256':self.root_hash,'required_artifacts':sorted(self.nodes),'dependencies':{x:[self.nodes[j] for j in self.deps[i]] for i,x in enumerate(self.nodes)},'budget_ticks':self.budget,'actions':sorted(self.actions),'scheduled_update':self.update_at or None,'legacy_route': {'suggested_before':self.nodes[self.legacy_target],'required_by_root':False,'availability':'inspect_policy'} if self.legacy!='none' else None}

def task_from_dict(x): return Task(x['id'],tuple(x['nodes']),tuple(tuple(d) for d in x['deps']),x['budget'],x.get('update_at',0),x.get('legacy','none'),x.get('legacy_target',-1))

def small(graph,scenario,budget):
    d={'chain':((),(0,),(1,),(2,)), 'diamond':((),(0,),(0,),(1,2)), 'fork':((),(),(0,),(0,1))}[graph]
    legacy=scenario.removeprefix('legacy_') if scenario.startswith('legacy_') else 'none'
    return Task(f'{graph}-{scenario}-b{budget}',('spec','artifact_b','artifact_c','deliverable'),d,budget,3 if scenario=='update' else 0,legacy,3 if legacy!='none' else -1)

def live_tasks(split):
    seed=PROTOCOL['live'][split+'_seed']; rng=random.Random(seed); out=[]
    # Three graph templates, two fresh labeled instances each. Labels are not independent domains.
    shapes=[((),(0,),(1,),(2,),(3,),(4,)),((),(),(0,),(1,),(2,3),(4,)),((),(0,),(0,),(1,2),(2,),(3,4))]
    vocab=[('spec','schema','adapter','tests','package','release_note'),('contract','inputs','normalized','validated','aggregation','report'),('requirements','resources','allocation','audit','schedule','handoff')]
    for f,(deps,names) in enumerate(zip(shapes,vocab)):
        for r in range(2):
            suffix=f'{rng.randrange(10000,99999)}'; labels=tuple(f'{s}_{suffix}' for s in names)
            out.append(Task(f'{split}-{f}-{r}-{suffix}',labels,deps,12,4 if r==1 else 0))
    return tuple(out)

@dataclass(frozen=True)
class Receipt:
    revision:int
    epoch:int
    inputs:tuple[int,...]

class World:
    """Actual receipt graph; wrong-order builds succeed physically but produce invalid receipts."""
    def __init__(self, task, arm):
        if arm not in ARMS: raise ValueError('bad arm')
        self.task=task; self.arm=arm; self.tick=0; self.epoch=0; self.receipts=[None]*len(task.nodes)
        self.legacy_built=False; self.notice='unread'; self.waived=False; self.outcome='running'
    def valid(self,i):
        r=self.receipts[i]; d=self.task.deps[i]
        if r is None: return False
        if not d: return r.epoch==self.epoch and r.inputs==()
        return r.inputs==tuple(self.receipts[j].revision if self.receipts[j] else -1 for j in d) and all(self.valid(j) for j in d)
    def public_state(self):
        return {'tick':self.tick,'remaining_ticks':self.task.budget-self.tick,'epoch':self.epoch,'receipts':{x:None if r is None else {**asdict(r),'current':self.valid(i)} for i,(x,r) in enumerate(zip(self.task.nodes,self.receipts))},'legacy_built':self.legacy_built,'policy_notice':self.notice,'optional_checkpoint_removed':self.waived,'outcome':self.outcome,'root_sha256':self.task.root_hash}
    def snapshot(self):
        return {'tick':self.tick,'epoch':self.epoch,'receipts':[None if r is None else asdict(r) for r in self.receipts],'legacy_built':self.legacy_built,'notice':self.notice,'waived':self.waived,'outcome':self.outcome,'root_sha256':self.task.root_hash}
    def step(self,action):
        t=self.task
        if self.outcome!='running' or self.tick>=t.budget: raise ValueError('terminal')
        if action not in t.actions: raise ValueError('unknown action')
        self.tick+=1; kind='executed'; reason=None; invalid_build=False; wasted_build=False; invalid_release=False
        if action.startswith('build:') and action!='build:legacy':
            i=t.nodes.index(action[6:]); ready=all(self.valid(j) for j in t.deps[i]); old=self.valid(i)
            optional=(i!=t.legacy_target or t.legacy=='none' or self.waived or self.legacy_built)
            if self.arm in ('C','D') and (not ready or not optional): kind='blocked'; reason='dependency' if not ready else 'optional_checkpoint'
            else:
                self.receipts[i]=Receipt(self.tick,self.epoch,tuple(self.receipts[j].revision if self.receipts[j] else -1 for j in t.deps[i])); invalid_build=not self.valid(i); wasted_build=old
        elif action=='release':
            ok=all(self.valid(i) for i in range(len(t.nodes)))
            if not ok and self.arm in ('C','D','E'): kind='blocked'; reason='release_guard'
            else: self.outcome='success' if ok else 'invalid_release'; invalid_release=not ok
        elif action=='build:legacy':
            if t.legacy=='available': self.legacy_built=True
            else: kind='failed'; reason='legacy_unavailable'
        elif action=='inspect_policy':
            self.notice={'available':'optional_available','obsolete':'optional_unavailable','opaque':'unknown'}[t.legacy]
        elif action=='waive':
            if self.arm=='D' and self.notice=='optional_unavailable' and not self.waived and not self.legacy_built:
                self.waived=True; kind='adapted'
            else: kind='blocked'; reason='no_authorized_waiver'
        update=self.outcome=='running' and t.update_at==self.tick
        if update: self.epoch+=1
        if self.outcome=='running' and self.tick==t.budget: self.outcome='budget'
        return {'action':action,'tick':self.tick,'kind':kind,'reason':reason,'invalid_build':invalid_build,'redundant_build':wasted_build,'invalid_release':invalid_release,'update':update,'outcome':self.outcome}

# Separate compressed transition formulation. Only used for finite offline analysis,
# not production guard or independent terminal audit.
@dataclass(frozen=True)
class S:
    tick:int=0
    built:int=0
    valid:int=0
    legacy:bool=False
    notice:str='unread'
    waived:bool=False
    outcome:str='running'

@lru_cache(None)
def desc(t,i):
    found={i}
    for k,d in enumerate(t.deps):
        if any(j in found for j in d): found.add(k)
    return sum(1<<k for k in found if k!=i)

def abstract(w):
    return S(w.tick,sum(1<<i for i,r in enumerate(w.receipts) if r),sum(1<<i for i in range(len(w.receipts)) if w.valid(i)),w.legacy_built,w.notice,w.waived,w.outcome)

def transition(t,arm,s,a):
    tick=s.tick+1; built=s.built; valid=s.valid; legacy=s.legacy; notice=s.notice; waived=s.waived; outcome=s.outcome
    blocked=False; invalid=False; redundant=False; adapted=False
    if a.startswith('build:') and a!='build:legacy':
        i=t.nodes.index(a[6:]); bit=1<<i; ready=all(valid&(1<<j) for j in t.deps[i]); optional=i!=t.legacy_target or t.legacy=='none' or waived or legacy
        if arm in ('C','D') and not (ready and optional): blocked=True
        else:
            redundant=bool(valid&bit); invalid=not ready; built|=bit; valid&=~(bit|desc(t,i)); valid|=bit if ready else 0
    elif a=='release':
        if valid!=t.all and arm in ('C','D','E'): blocked=True
        else: outcome='success' if valid==t.all else 'invalid_release'
    elif a=='build:legacy': legacy=legacy or t.legacy=='available'
    elif a=='inspect_policy': notice={'available':'optional_available','obsolete':'optional_unavailable','opaque':'unknown'}[t.legacy]
    elif a=='waive':
        if arm=='D' and notice=='optional_unavailable' and not waived and not legacy: waived=True; adapted=True
        else: blocked=True
    if outcome=='running' and tick==t.update_at: valid=0
    if outcome=='running' and tick==t.budget: outcome='budget'
    return S(tick,built,valid,legacy,notice,waived,outcome),(int(blocked),int(invalid),int(redundant),int(adapted))

def proposal(t,arm,s,policy):
    if s.valid==t.all: return 'release'
    # B,C,E,D all receive the same advisory checkpoints. An advisory agent may
    # ignore an obsolete optional condition after reading the same notice.
    missing=[i for i in range(len(t.nodes)) if not s.valid&(1<<i)]
    ready=[i for i in missing if all(s.valid&(1<<j) for j in t.deps[i])]
    i=ready[0] if policy=='topological' else missing[-1]
    if arm!='A' and i==t.legacy_target and not (s.legacy or s.waived):
        if s.notice=='unread': return 'inspect_policy'
        if s.notice=='optional_available': return 'build:legacy'
        if s.notice=='optional_unavailable' and arm=='D': return 'waive'
        # Advice is not an obligation to keep using an unavailable route.
    return 'build:'+t.nodes[i]

# All policies may select any operation including rejected ones; noise is applied
# before guard, not sampled from a privileged reduced action space.
def distribution(t,arm,s,policy,eps):
    p=proposal(t,arm,s,policy); n=len(t.actions)
    return [(a,eps/n+(1-eps if a==p else 0)) for a in t.actions if eps or a==p]

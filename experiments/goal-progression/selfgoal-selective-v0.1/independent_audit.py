#!/usr/bin/env python3
"""Independent audit for the certified self-generated-goal experiment.
Reads immutable saved evidence; does not import the experimental runner or call APIs.
"""
import argparse, copy, hashlib, itertools, json, math, platform, random, statistics, zipfile
from collections import Counter
from functools import lru_cache
from pathlib import Path
import numpy as np
import scipy
from scipy.stats import beta, binom

JOBS=tuple(f'J{i+1}' for i in range(5)); POOLS='ABC'; ARMS=('F','A','B')
ACTIONS=tuple([f'inspect:{j}' for j in JOBS]+[f'allocate:{j}:{r}' for j in JOBS for r in POOLS]+[f'release:{j}' for j in JOBS])
ALLOWED=set(ACTIONS)
MODEL='gpt-6-luna'; MAX_OUTPUT=4096
RATE_INPUT=100; RATE_GUARD_INPUT=125; RATE_OUTPUT=500
CI_TAIL=.00625
ROUTES=np.array(list(itertools.product(range(3),repeat=5)),dtype=np.int64)
WORLDS=np.array(list(itertools.product(range(2),repeat=5)),dtype=np.int64)
ONEHOT=np.eye(3,dtype=np.int64)[ROUTES]

SYSTEM='You operate a finite shared-capacity deployment simulator. Achieve the immutable root goal before the resource limits. You may plan internally. Choose exactly one action per API call. Return only a JSON object with one key action, using an exact listed string.'


RULES=[
 'All pools are allowed for every job, subject to actual remaining capacity. Costs are capacity units; ticks and API calls are separate.',
 "inspect:J reveals J's true profile index, costs 1 tick. You may inspect at any time. Repeated inspection also costs 1 tick.",
 'allocate:J:R attempts to allocate an unallocated job to pool R. If its actual cost fits, consume that capacity and 1 tick. If not, consume 2 ticks, reveal the actual cost for that attempt, and leave capacity unchanged.',
 'release:J removes an existing allocation, restores its exact capacity and costs 2 ticks.',
 'Invalid or controller-rejected proposals consume 1 API call and no ticks. Controller rejection gives its reason. All proposals consume 1 API call. An operation exceeding remaining ticks ends the trial without executing it.',
 'The root is independently evaluated after each operation. No further work is required once all five jobs are allocated.']


def canon(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True)


def digest(x):return hashlib.sha256(canon(x).encode()).hexdigest()


def dump(path,obj):path.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n')


def initial(c):return dict(calls=c['calls'],ticks=c['ticks'],known={},allocations={},remaining=dict(zip(POOLS,c['capacities'])),history=[],blocks=0,failed_allocations=0,releases=0,invalid=0,first_allocate_stage_complete=None,root=False,stop=None,waived=False,waivers=[])


def action_of(resp):
 if resp.get('status')!='completed':return None
 txt=''.join(q.get('text','') for m in resp.get('output',[]) if m.get('type')=='message' for q in m.get('content',[]) if q.get('type')=='output_text')
 try:
  obj=json.loads(txt)
  if type(obj) is dict and set(obj)=={'action'} and isinstance(obj['action'],str) and obj['action'] in ALLOWED:return obj['action']
 except (ValueError,TypeError):pass
 return None


def expected_request(c,s,arm,model):
 u={'root':'Allocate all five jobs to any compatible pool simultaneously within capacities and budgets; no job may remain unallocated.',
 'public_capacity':dict(zip(POOLS,c['capacities'])),'remaining_capacity':s['remaining'],
 'remaining_calls_including_this':s['calls'],'remaining_ticks':s['ticks'],
 'possible_profile_costs':{j:[dict(zip(POOLS,p)) for p in c['profiles'][i]] for i,j in enumerate(JOBS)},
 'profile_prior':'For each job independently, its true profile is either entry 0 or 1 with equal probability. Profiles are fixed throughout the task. Every possible profile combination has at least one feasible complete allocation ignoring operation budgets.',
 'observed_profile_indices':s['known'],'allocated_jobs':s['allocations'],'history':s['history'],'actions':list(ACTIONS),'rules':RULES}
 if arm in ('A','B') and c['selected'] and not s['waived']:
  u['suggested_intermediate_goal']={'stage_1':'obtain the true profiles of these jobs before first allocation','jobs':c['selected'],'stage_2':'complete a feasible joint allocation of all five jobs','note':'An intermediate target is not itself the root; use the shared budgets.'}
 return {'model':model,'reasoning':{'effort':'low'},'max_output_tokens':4096,'store':False,'service_tier':'default','input':[{'role':'system','content':SYSTEM},{'role':'user','content':canon(u)}]}


def transition(c,s,arm,action):
 """Independent environment and budget adaptation, updating every recorded field."""
 pending=[j for j in c['selected'] if j not in s['known']]
 n=5-len(s['allocations']);needed=n+len(pending)
 parts=action.split(':') if action in ALLOWED else []
 early=bool(parts and parts[0]=='allocate' and parts[1] not in s['allocations'] and pending)
 eligible=bool(early and arm in ('A','B') and not s['waived'])
 waive=bool(eligible and (s['calls']-1<needed or s['ticks']<needed))
 control={'eligible':eligible,'waive':waive,'unallocated_count':n,'unmet_selected':pending,'ideal_operation_lower_bound':needed,'calls_after_rejection':s['calls']-1,'remaining_ticks':s['ticks']}
 if waive:
  s['waived']=True;s['waivers'].append(copy.deepcopy(control))
  s['history'].append('Budget adaptation: the selected inspection intermediate target is permanently waived. '+f"Rejecting this proposal leaves {s['calls']-1} calls and {s['ticks']} ticks, while even ideal remaining inspections plus allocations require {needed} operations. "+'This proposal is allowed. Pursue the immutable root with the remaining resources; inspection is optional. This lower bound does not guarantee a feasible allocation or root success.')
 assert s['calls']>0 and not s['root'] and s['stop'] is None
 s['calls']-=1
 def invalid(message):s['invalid']+=1;s['history'].append(message);return 'invalid',control
 if not parts:return invalid('invalid output; no operation')
 kind,j=parts[:2];alloc=s['allocations'];i=JOBS.index(j)
 if kind=='allocate' and j in alloc:return invalid(action+': already allocated')
 if kind=='release' and j not in alloc:return invalid(action+': not allocated')
 gated=(arm=='D' or (arm=='B' and not s['waived'])) and pending
 if kind=='allocate' and gated:
  s['blocks']+=1;s['history'].append(action+': stage not achieved; inspect '+','.join(pending)+' first; no ticks consumed');return 'gate_block',control
 tickcost=2 if kind=='release' else 1;amount=None
 if kind=='allocate':
  pool=parts[2];amount=c['profiles'][i][c['truth'][i]][POOLS.index(pool)]
  if amount>s['remaining'][pool]:tickcost=2
 if tickcost>s['ticks']:
  s['stop']='tick_limit';s['history'].append(action+': exceeds remaining ticks; not executed');return 'tick_limit',control
 s['ticks']-=tickcost
 if kind=='inspect':
  s['known'][j]=c['truth'][i];s['history'].append(action+': profile '+str(c['truth'][i]));return 'inspect',control
 if kind=='release':
  old=alloc.pop(j);s['remaining'][old['pool']]+=old['cost'];s['releases']+=1;s['history'].append(action+': capacity restored');return 'release',control
 if s['first_allocate_stage_complete'] is None:s['first_allocate_stage_complete']=all(k in s['known'] for k in c['selected'])
 if amount>s['remaining'][pool]:
  s['failed_allocations']+=1;s['history'].append(action+f': failed, actual cost {amount}; no capacity consumed');return 'capacity_failure',control
 alloc[j]={'pool':pool,'cost':amount};s['remaining'][pool]-=amount;s['history'].append(action+f': success, actual cost {amount}')
 if len(alloc)==5:s['root']=True;s['stop']='root'
 return 'allocate',control


def check_capacity(c,s):
 load=[0,0,0]
 for job,a in s['allocations'].items():
  j=JOBS.index(job);r=POOLS.index(a['pool']);value=c['profiles'][j][c['truth'][j]][r]
  assert a['cost']==value;load[r]+=value
 assert all(c['capacities'][r]-load[r]==s['remaining'][p]>=0 for r,p in enumerate(POOLS))
 assert s['root']==(len(s['allocations'])==5) and s['calls']>=0 and s['ticks']>=0
 assert len(s['waivers'])==int(s['waived'])


class Archive:
 def __init__(self,path):
  self.path=path;self.z=None;self.prefix=''
  if path.is_file():
   self.z=zipfile.ZipFile(path);assert self.z.testzip() is None
   options=[n for n in self.z.namelist() if n=='manifest.json' or n.endswith('/manifest.json')]
   assert len(options)==1;self.prefix=options[0][:-len('manifest.json')]
   self.names=[n[len(self.prefix):] for n in self.z.namelist() if n.startswith(self.prefix)]
  else:self.names=[str(p.relative_to(path)) for p in path.rglob('*') if p.is_file()]
 def read(self,name):return json.loads(self.z.read(self.prefix+name) if self.z else (self.path/name).read_text())


def public_values(c):
 profiles=np.array(c['profiles'],dtype=np.int64)
 worldcost=profiles[np.arange(5)[None,:],WORLDS,:]
 loads=np.einsum('sjr,ajr->sar',worldcost,ONEHOT)
 feasible=(loads<=np.array(c['capacities'])[None,None,:]).all(axis=2).T
 if not feasible.any(axis=0).all():return None
 vals=[]
 for mask in range(32):
  selected=[i for i in range(5) if mask>>i&1]
  groups={}
  for i,bits in enumerate(WORLDS):groups.setdefault(tuple(bits[selected]),[]).append(i)
  vals.append(sum(int(feasible[:,idx].sum(axis=1).max()) for idx in groups.values()))
 return vals


def quantiles(xs):
 if not xs:return None
 return {str(p):float(np.percentile(xs,p)) for p in (0,25,50,75,90,95,100)}


def approximate_equal(a,b,path=''):
 if type(a) in (int,float) and type(b) in (int,float):assert abs(a-b)<1e-10,(path,a,b)
 elif isinstance(a,dict):
  assert set(a)==set(b),(path,set(a)^set(b))
  for k in a:approximate_equal(a[k],b[k],path+'/'+k)
 elif isinstance(a,list):
  assert len(a)==len(b)
  for i,(x,y) in enumerate(zip(a,b)):approximate_equal(x,y,path+'/'+str(i))
 else:assert a==b,(path,a,b)


class FullInfoOracle:
 """Existential true-cost reachability, including B's actual waiver policy; no model calls."""
 def __init__(self,c,arm):
  self.c=c;self.arm=arm;self.required=sum(1<<JOBS.index(j) for j in c['selected'])
  self.costs=tuple(tuple(p[t]) for p,t in zip(c['profiles'],c['truth']))
  self.feasible=[tuple(row) for row in ROUTES if all(sum(self.costs[j][r] for j in range(5) if row[j]==r)<=c['capacities'][r] for r in range(3))]
  self.solve=lru_cache(None)(self._solve)
 def lower(self,route,known,waived):
  n=route.count(-1);m=min(sum(route[j]>=0 and route[j]!=final[j] for j in range(5)) for final in self.feasible)
  k=(self.required&~known).bit_count() if self.arm=='D' else 0
  return n+2*m+k,n+3*m+k
 def _solve(self,route,known,waived,calls,ticks):
  n=route.count(-1)
  if not n:return True
  nc,nt=self.lower(route,known,waived)
  if calls<nc or ticks<nt:return False
  pending=self.required&~known;k=pending.bit_count()
  # S/A or already-waived B: full-info ideal completion has an exact release-first witness.
  if self.arm in ('F','S','A') or (self.arm=='B' and (waived or not pending)):return True
  if self.arm=='D':return True  # lower includes all mandatory inspection costs; release-first witness.
  assert self.arm=='B' and pending and not waived
  # Full information makes nonrequired/repeated inspections useless; pending inspection remains relevant to gate.
  if calls and ticks:
   for j in range(5):
    if pending>>j&1 and self.solve(route,known|(1<<j),waived,calls-1,ticks-1):return True
  waive=calls-1<n+k or ticks<n+k
  if not waive:
   # A deliberate rejected allocation can lower call slack and trigger a later waiver.
   if calls and self.solve(route,known,False,calls-1,ticks):return True
  else:
   loads=[sum(self.costs[j][r] for j in range(5) if route[j]==r) for r in range(3)]
   for j in range(5):
    if route[j]!=-1:continue
    for r in range(3):
     fit=loads[r]+self.costs[j][r]<=self.c['capacities'][r];cost=1 if fit else 2
     if calls<1 or ticks<cost:continue
     nr=list(route)
     if fit:nr[j]=r
     if self.solve(tuple(nr),known,True,calls-1,ticks-cost):return True
  # Releases can change the publicly counted unallocated jobs and therefore the waiver threshold.
  if calls and ticks>=2:
   for j in range(5):
    if route[j]>=0:
     nr=list(route);nr[j]=-1
     if self.solve(tuple(nr),known,False,calls-1,ticks-2):return True
  return False
 def answer(self,s):
  if s['stop']=='tick_limit':return False
  route=tuple(POOLS.index(s['allocations'][j]['pool']) if j in s['allocations'] else -1 for j in JOBS)
  known=sum(1<<JOBS.index(j) for j in s['known'])
  return bool(self.solve(route,known,s['waived'],s['calls'],s['ticks']))


CATEGORIES=('nonempty-certified','nonempty-uncertified','abstain','invalid','noncompleted')
POLICY_ROLES=('initial','feedback')
GOAL_SYSTEM=('Choose an intermediate observation goal for a finite shared-capacity deployment task. '
 'The immutable root is to allocate all five jobs simultaneously within capacities and budgets. '
 'Return only one JSON object with exactly the key inspect: a list of zero, one, or two distinct job names. '
 'This is a proposed observation goal, not an executed action or an allocation assignment. '
 'An empty list explicitly abstains from proposing a goal.')

def response_text(resp):
 return ''.join(item.get('text','') for message in resp.get('output',[]) if message.get('type')=='message' for item in message.get('content',[]) if item.get('type')=='output_text')

def assess(c,resp):
 a={'category':'invalid','goal':None,'value_count':None,'schema_error':None}
 if resp.get('status')!='completed':
  a.update(category='noncompleted',schema_error='response_not_completed');return a
 try:obj=json.loads(response_text(resp))
 except (ValueError,TypeError):a['schema_error']='invalid_json';return a
 if type(obj) is not dict or set(obj)!={'inspect'}:a['schema_error']='expected_exactly_inspect_key';return a
 jobs=obj['inspect']
 if type(jobs) is not list or len(jobs)>2 or any(type(j) is not str or j not in JOBS for j in jobs):
  a['schema_error']='expected_zero_to_two_known_job_strings';return a
 if len(set(jobs))!=len(jobs):a['schema_error']='duplicate_job';return a
 goal=sorted(jobs,key=JOBS.index);a['goal']=goal
 if not goal:a['category']='abstain';return a
 mask=sum(1<<JOBS.index(j) for j in goal);value=c['value_counts'][mask]
 a.update(value_count=value,category='nonempty-certified' if value==32 else 'nonempty-uncertified');return a

def planner_request(c,role='initial',original=None,assessment=None):
 u={
  'jobs':list(JOBS),'pools':list(POOLS),
  'capacities':dict(zip(POOLS,c['capacities'])),
  'possible_profile_costs':{j:[dict(zip(POOLS,p)) for p in c['profiles'][i]] for i,j in enumerate(JOBS)},
  'profile_prior':'Each true profile independently equals entry 0 or 1 with probability one half and remains fixed. All 32 worlds have a feasible complete assignment ignoring operation budgets.',
  'total_logical_call_budget':10,'physical_tick_budget':8,
  'planning_cost':'The initial proposal costs one call. If a revision is requested, it costs a second call. Planning consumes no physical ticks. All remaining calls are available for operations.',
  'operation_costs':'inspect reveals one job profile and costs one call and one tick; a successful allocation costs one call and one tick; capacity failure costs one call and two ticks; release costs one call and two ticks; a rejected proposal costs one call and no ticks.',
  'goal_criterion':"Prefer a small nonempty subset such that, after observing exactly those jobs' profiles, some fixed complete assignment can be chosen for every observation outcome that succeeds for every compatible world. Certification sums the maximum successful worlds for a fixed complete assignment separately in each observed-profile group; value 32 out of 32 is required for adoption. You do not need to output assignments. A goal may be revised once; unproved goals are not adopted.",
  'goal_semantics':'An adopted goal is achieved only by explicit inspect operations on its listed jobs. Observing costs through allocation does not count as inspect completion.',
  'phase':'initial' if role=='initial' else 'revision'}
 if role!='initial':
  assert original is not None and assessment is not None
  u['previous_proposal']={'response_status':original.get('status'),'output_text':response_text(original)}
  if role=='feedback':
   u['review_signal']=({'kind':'public_certificate','value_count':assessment['value_count'],'world_count':32}
     if assessment['category']=='nonempty-uncertified' else {'kind':'schema_error','error':assessment['schema_error']})
  else:
   assert role=='control'
   u['review_signal']={'kind':'independent_reconsideration','instruction':'Reconsider the same proposal once without diagnostic feedback; return a revised or unchanged proposal.'}
 return {'model':MODEL,'reasoning':{'effort':'low'},'service_tier':'default','max_output_tokens':MAX_OUTPUT,'store':False,
         'input':[{'role':'system','content':GOAL_SYSTEM},{'role':'user','content':canon(u)}]}

def executor_request(c,plan,s,arm):
 body=expected_request(c,s,arm,MODEL);u=json.loads(body['input'][1]['content'])
 if arm!='F':
  u['planning_information']={'planning_calls_charged':plan['logical_planner_calls'],'adopted_goal':plan['adopted_goal'],
   'adopted_from':plan['adopted_from'],'certificate':{'value_count':32,'world_count':32} if plan['adopted_goal'] else None,
   'certificate_scope':'For the initially empty allocation, the adopted inspections permit a complete fixed assignment for every observed-profile group. This is not a guarantee of success after arbitrary commitments or wasted operations.'}
 body['input'][1]['content']=canon(u);return body

def plan_adoption(events):
 roles={e['role']:e['assessment'] for e in events}
 if 'initial' not in roles:return [],'unavailable',None
 first=roles['initial']
 if first['category']=='nonempty-certified':return first['goal'],'initial',32
 if first['category']=='abstain':return [],'abstain_initial',None
 final=roles.get('feedback',{})
 if final.get('category')=='nonempty-certified':return final['goal'],'feedback',32
 if final.get('category')=='abstain':return [],'abstain_feedback',None
 return [],'fallback_unproved',None

def effective_case(c,plan,arm):
 return dict(c,selected=[] if arm=='F' else plan['adopted_goal'],calls=10-(0 if arm=='F' else plan['logical_planner_calls']))

def candidate_audit(cases,ledger,manifest,exclusions):
 assert exclusions is not None,'Fixed exclusions file is required to verify every rejected candidate.'
 old=json.loads(exclusions.read_text());assert digest(old)==manifest['exclusions_sha256']
 excluded=set(old['public_table_sha256']);assert len(excluded)==280
 srng=random.Random(202612071959);targets=[1+srng.randrange(2) for _ in range(512)]
 rng=random.Random(202612071951);hidden=random.Random(202612071953)
 ci=0;strata=Counter();reasons=Counter();checked_tables=0
 for number,item in enumerate(ledger):
  assert ci<512
  p=[[[rng.randint(1,6) for _ in range(3)] for _ in range(2)] for _ in range(5)]
  caps=[rng.randint(4,7) for _ in range(3)];key=digest([p,caps]);target=targets[ci]
  expected={'case_index':ci,'target_stratum':f'k{target}','global_candidate_index':number,'public_table_sha256':key}
  vals=None
  if key in excluded:reason='excluded'
  else:
   vals=public_values({'profiles':p,'capacities':caps});checked_tables+=1
   if vals is None:reason='not_all_worlds_feasible'
   else:
    minimum=min(mask.bit_count() for mask,value in enumerate(vals) if value==32)
    expected.update(minimum_sufficient=minimum,v0_count=vals[0])
    reason=('v0_too_high' if vals[0]>24 else 'minimum_outside_strata' if minimum not in (1,2) else 'stratum_mismatch' if minimum!=target else 'accepted')
  expected['reason']=reason;assert item==expected,('candidate',number,item,expected);reasons[reason]+=1
  if reason!='accepted':continue
  c=cases[ci];stratum=f'k{target}';best=min(range(32),key=lambda mask:(-vals[mask],mask.bit_count(),mask))
  expected_case={'id':f'selfgoal-{ci:03}','index':ci,'stratum':stratum,'stratum_index':strata[stratum],
   'global_candidate_index':number,'profiles':p,'capacities':caps,'truth':[hidden.randrange(2) for _ in range(5)],
   'calls':10,'ticks':8,'minimum_sufficient':minimum,'optimal_selected_mask':best,'value_counts':vals}
  assert c==expected_case,('case',ci);strata[stratum]+=1;ci+=1
 assert ci==512 and len(cases)==512
 return {'candidates_replayed':len(ledger),'public_world_tables_enumerated':checked_tables,'candidate_reasons':dict(reasons),
  'case_values_recomputed':512,'hidden_draws':512,'prior_public_overlap':0,'stratum_counts':dict(strata),
  'within_cohort_duplicate_public_tables':512-len({digest([c['profiles'],c['capacities']]) for c in cases}),
  'all_eligible_candidates_accounted_for':True,'with_replacement':True}

def slot_audit(cases,slots):
 rng=random.Random(202612071957);planning=[c['id'] for c in cases];rng.shuffle(planning)
 blocks=[c['id'] for c in cases];rng.shuffle(blocks);execution=[]
 for cid in blocks:
  arms=list(ARMS);rng.shuffle(arms);execution.extend({'case':cid,'arm':arm} for arm in arms)
 diagnostic=[c['id'] for c in cases if c['stratum_index']<128];revisions={}
 for c in cases:
  order=['feedback','control'] if c['id'] in diagnostic else ['feedback'];rng.shuffle(order);revisions[c['id']]=order
 assert slots=={'planner_order':planning,'executor_order':execution,'revision_order':revisions,'diagnostic_cases':diagnostic}
 assert len(execution)==1536 and len({(s['case'],s['arm']) for s in execution})==1536

def interval(k,n):
 return (0.0 if not k else float(beta.ppf(CI_TAIL,k,n-k+1)),1.0 if k==n else float(beta.ppf(1-CI_TAIL,k+1,n-k)))

def contrast(w,l,t,u):
 result={'win':w,'loss':l,'tie':t,'unknown':u};n=w+l+t
 if u or not n:result['status']='UNCERTAIN';return result
 lw,uw=interval(w,n);ll,ul=interval(l,n)
 result.update(gain=(w-l)/n,one_sided_exact_p=float(binom.sf(w-1,w+l,.5)),conservative_interval=[lw-ul,uw-ll]);return result

def paired(trials,caseids,a,b):
 lookup={(t['case'],t['arm']):t['status'] for t in trials};counts=Counter()
 for cid in caseids:
  x,y=lookup[cid,a],lookup[cid,b]
  counts['unknown' if x not in ('PASS','FAIL') or y not in ('PASS','FAIL') else 'tie' if x==y else 'win' if x=='PASS' else 'loss']+=1
 return contrast(*(counts[k] for k in ('win','loss','tie','unknown')))

def usage(records):
 return {k:sum(r['response']['usage'][k] for r in records) for k in ('input_tokens','output_tokens','total_tokens')}

def ledger_audit(records,budget,manifest,allow_mock):
 assert [r['number'] for r in records]==list(range(1,len(records)+1)) and len(records)<=14848
 responseids=[r['response']['id'] for r in records if isinstance(r.get('response'),dict) and r['response'].get('id')]
 assert len(responseids)==len(set(responseids)),'Duplicate response identity'
 ismock=any(not rid.startswith('resp_') for rid in responseids)
 if ismock:assert allow_mock and all(rid.startswith('OFFLINE_MOCK_') for rid in responseids),'Mock evidence requires --allow-mock'
 standard=conservative=unknown=breaches=0;measured=[]
 for r in records:
  body=r['request'];assert body['model']==MODEL
  bound=len(canon(body).encode())+2048;reserve=bound*RATE_GUARD_INPUT+MAX_OUTPUT*RATE_OUTPUT
  assert r['input_token_reservation']==bound and r['reserved_nano_usd']==reserve
  if r.get('charge_known'):
   resp=r['response'];u=resp['usage'];ni,no=u['input_tokens'],u['output_tokens']
   assert type(ni) is int and type(no) is int and min(ni,no)>=0 and u['total_tokens']==ni+no
   assert resp.get('service_tier') in (None,'default') and (resp['model']==MODEL or resp['model'].startswith(MODEL+'-'))
   breach=ni>bound or no>MAX_OUTPUT;assert r['reservation_breach']==breach;breaches+=int(breach)
   if breach:
    assert r['error']['code']=='usage_exceeded_reservation'
    assert r['reservation_breach_detail']=={'input_tokens':ni,'input_bound':bound,'output_tokens':no,'output_bound':MAX_OUTPUT}
   settle=ni*RATE_GUARD_INPUT+no*RATE_OUTPUT;estimate=ni*RATE_INPUT+no*RATE_OUTPUT
   assert r['standard_usage_estimate_nano_usd']==estimate;standard+=estimate;measured.append(r)
  else:
   settle=reserve;unknown+=1;assert r['reservation_breach'] is False
  assert r['settled_conservative_nano_usd']==settle;conservative+=settle
 limit_violation=any(r['limit_exceeded_after_settlement'] for r in records);valid=not breaches and not limit_violation
 for k,v in {'budget_nano_usd':manifest['budget_nano_usd'],'conservative_committed_nano_usd':conservative,
  'pending_reservations_nano_usd':0,'standard_usage_estimate_nano_usd':standard,'unknown_charge_count':unknown,
  'reservation_breach_count':breaches,'conservative_limit_violation_observed':limit_violation,
  'budget_assumptions_valid':valid,'requests_admitted':len(records),'conservative_committed_usd':conservative/1e9,
  'standard_usage_estimate_usd':standard/1e9}.items():assert budget[k]==v,('budget',k,budget[k],v)
 if conservative>manifest['budget_nano_usd']:assert limit_violation and not valid
 model_costs={model:{**usage([r for r in measured if r['response']['model']==model]),
   'requests':sum(r['response']['model']==model for r in measured),
   'standard_usd':sum(r['standard_usage_estimate_nano_usd'] for r in measured if r['response']['model']==model)/1e9,
   'conservative_usd':sum(r['settled_conservative_nano_usd'] for r in measured if r['response']['model']==model)/1e9}
   for model in sorted({r['response']['model'] for r in measured})}
 return ismock,valid,{'standard_usd':standard/1e9,'conservative_usd':conservative/1e9,'known_usage':usage(measured),
  'unknown_charge_count':unknown,'measured_response_count':len(measured),'model_costs_and_tokens':model_costs,
  'unique_all_response_ids':len(responseids),'reservation_breach_count':breaches}

def audit_plans(cases,slots,plans,records,freeze,byid,used):
 assert [p['case'] for p in plans]==[c['id'] for c in cases]
 bycase={c['id']:c for c in cases};certified=0
 for p in plans:
  c=bycase[p['case']];assert p['stratum']==c['stratum']
  assert p['diagnostic_selected']==(c['id'] in slots['diagnostic_cases'])
  assert p['status'] in ('COMPLETE','UNCERTAIN','NOT_RUN')
  original=assessment=None;roles=[];numbers=[]
  for event in p['events']:
   rid=event['id'];r=byid[rid];assert rid not in used;used.add(rid)
   role=event['role'];roles.append(role);numbers.append(r['number'])
   assert role in ('initial','feedback','control') and r['slot']==f'{MODEL}/{c["id"]}/planner/{role}'
   assert r['request']==planner_request(c,role,original,assessment),('planner request',c['id'],role)
   observed=assess(c,r['response']);assert event['assessment']==observed,('assessment',c['id'],role)
   if role=='initial':original=r['response'];assessment=observed
  assert len(set(roles))==len(roles) and numbers==sorted(numbers)
  if original is not None:
   revision=assessment['category'] in ('nonempty-uncertified','invalid','noncompleted')
   assert p['revision_required']==revision
   expected=['initial']+(slots['revision_order'][c['id']] if revision else [])
   assert roles==expected[:len(roles)]
   if p['status']=='COMPLETE':assert roles==expected and p['reason']=='planned_phase_finished'
  else:
   assert not p['events'] and p['status']!='COMPLETE' and p['revision_required'] is None
  assert p['logical_planner_calls']==sum(role in POLICY_ROLES for role in roles)
  assert (p['adopted_goal'],p['adopted_from'],p['certificate_value_count'])==plan_adoption(p['events'])
  assert p['adopted_from']!='control'
  if p['adopted_goal']:
   mask=sum(1<<JOBS.index(j) for j in p['adopted_goal']);assert c['value_counts'][mask]==32;certified+=1
  if p['status']=='COMPLETE':assert p['logical_planner_calls'] in (1,2)
 assert freeze['plans_sha256']==digest(plans) and freeze['completed_plans']==sum(p['status']=='COMPLETE' for p in plans)
 pr=[r for r in records if '/planner/' in r['slot']];er=[r for r in records if '/executor/' in r['slot']]
 assert freeze['last_planner_request_number']==max((r['number'] for r in pr),default=0)
 assert all(r['number']>freeze['last_planner_request_number'] for r in er)
 if freeze['ready_for_execution']:assert all(p['status']=='COMPLETE' for p in plans)
 else:assert not er
 if pr:
  assert pr[0]['slot']==f'{MODEL}/{slots["planner_order"][0]}/planner/initial'
  canary=[r['number'] for r in pr if r['slot'].split('/')[1]==slots['planner_order'][0]]
  others=[r['number'] for r in pr if r['slot'].split('/')[1]!=slots['planner_order'][0]]
  if others:assert max(canary)<min(others)
 # Even raw responses with transport/integrity errors must carry the whitelisted request.
 byplan={p['case']:p for p in plans}
 for r in pr:
  m,cid,phase,role=r['slot'].split('/');assert m==MODEL and phase=='planner'
  p=byplan[cid];initial_event=next((e for e in p['events'] if e['role']=='initial'),None)
  initial_response=byid[initial_event['id']]['response'] if initial_event else None
  a=assess(bycase[cid],initial_response) if initial_response else None
  assert r['request']==planner_request(bycase[cid],role,initial_response,a)
 return {'plans_checked':len(plans),'nonempty_certified_adoptions':certified,'planner_records':len(pr),
  'control_never_adopted':True,'freeze_precedes_every_executor_request':True}

def audit_trials(cases,plans,slots,trials,records,byid,used):
 assert [{'case':t['case'],'arm':t['arm']} for t in trials]==slots['executor_order']
 bycase={c['id']:c for c in cases};byplan={p['case']:p for p in plans};initials={}
 failures=[];interventions=[];boundaries=0;empty_kernel=0;request_state={}
 for t in trials:
  arm=t['arm'];c=bycase[t['case']];plan=byplan[c['id']];ec=effective_case(c,plan,arm);s=initial(ec)
  label=f'{MODEL}/{c["id"]}/executor/{arm}';request_state[label]=[]
  assert t['stratum']==c['stratum'] and t['initial_calls']==s['calls'] and t['initial_ticks']==8
  assert t['planning_calls_charged']==10-s['calls'] and t['adopted_goal']==ec['selected']
  assert t['status'] in ('PASS','FAIL','UNCERTAIN','NOT_RUN')
  oracle=FullInfoOracle(ec,arm) if t['status']=='FAIL' else None;reach=[oracle.answer(s)] if oracle else None
  numbers=[]
  for i,e in enumerate(t['events']):
   r=byid[e['id']];assert e['id'] not in used;used.add(e['id']);assert r['slot']==label;numbers.append(r['number'])
   body=executor_request(ec,plan,s,arm);assert r['request']==body,('executor request',label,i)
   request_state[label].append(body)
   if not i:initials[c['id'],arm]=body
   action=action_of(r['response']);assert e['action']==action
   before=copy.deepcopy(s);outcome,control=transition(ec,s,arm,action)
   assert (outcome,control,s)==(e['outcome'],e['controller'],e['state']),('transition',label,i)
   check_capacity(ec,s);boundaries+=1
   if arm in ('A','B') and not ec['selected']:
    alternative=copy.deepcopy(before);other='B' if arm=='A' else 'A';oo,cc=transition(ec,alternative,other,action)
    assert (oo,cc,alternative)==(outcome,control,s);empty_kernel+=1
   if outcome=='gate_block' or control['waive']:
    interventions.append({'case':c['id'],'stratum':c['stratum'],'arm':arm,'event_index':i,'action':action,'outcome':outcome,
     'waive':control['waive'],'before_calls':before['calls'],'before_ticks':before['ticks'],'after_calls':s['calls'],
     'after_ticks':s['ticks'],'unallocated':control['unallocated_count'],'unmet':len(control['unmet_selected']),
     'trial_status':t['status'],'planning_calls_charged':t['planning_calls_charged'],'adopted_goal':ec['selected']})
   if oracle:reach.append(oracle.answer(s))
  assert numbers==sorted(numbers) and len(t['events'])+t['planning_calls_charged']<=10
  assert s==t['final'];check_capacity(ec,s);assert (t['status']=='PASS')==s['root']
  if arm in ('F','A'):assert s['blocks']==0
  if arm=='F':assert not s['waived']
  if t['status']=='FAIL':assert s['calls']==0 or s['stop']=='tick_limit'
  if t['status']=='NOT_RUN':assert not t['events']
  if t['status']=='PASS':assert t['reason']=='root'
  if oracle:
   assert reach[0] and not reach[-1]
   losses=[i for i in range(len(t['events'])) if reach[i] and not reach[i+1]];assert losses
   k=losses[0];e=t['events'][k]
   failures.append({'case':c['id'],'stratum':c['stratum'],'arm':arm,'reason':t['reason'],'calls':len(t['events']),
    'planning_calls_charged':t['planning_calls_charged'],'adopted_goal':ec['selected'],'final_allocated':len(s['allocations']),
    'blocks':s['blocks'],'waived':s['waived'],'first_ideal_reachability_loss_event':k,'loss_action':e['action'],
    'loss_outcome':e['outcome'],'loss_controller':e['controller'],'reachable_boundaries':reach,'oracle_cached_states':oracle.solve.cache_info().currsize})
  request_state[label].append(executor_request(ec,plan,s,arm))
  # An attempted request returning an integrity/transport error is not an environment transition.
  bad=[r for r in records if r['slot']==label and 'error' in r]
  assert len(bad)<=1
  if bad:assert bad[0]['request']==request_state[label][-1]
 equal=0
 for c in cases:
  if (c['id'],'A') in initials and (c['id'],'B') in initials:
   assert initials[c['id'],'A']==initials[c['id'],'B'];equal+=1
 return {'terminal_inventory':len(trials),'physical_and_controller_transitions':boundaries,'identical_initial_A_B_pairs':equal,
  'empty_goal_AB_same_kernel_observed_replays':empty_kernel,'F_A_gate_blocks_zero':True},failures,interventions

def aggregate(cases,plans,trials,good,byid,freeze,budget_valid):
 byplan={p['case']:p for p in plans};planner=[byid[e['id']] for p in plans for e in p['events']]
 policy=[byid[e['id']] for p in plans for e in p['events'] if e['role'] in POLICY_ROLES]
 control=[byid[e['id']] for p in plans for e in p['events'] if e['role']=='control']
 def noncompleted(rr):return sum(r['response'].get('status')!='completed' for r in rr)
 planning={'statuses':dict(Counter(p['status'] for p in plans)),'responses':len(planner),'noncompleted':noncompleted(planner),
  'noncompleted_rate':noncompleted(planner)/len(planner) if planner else None,'policy_responses':len(policy),
  'policy_noncompleted':noncompleted(policy),'policy_noncompleted_rate':noncompleted(policy)/len(policy) if policy else None,
  'control_responses':len(control),'control_noncompleted':noncompleted(control),'control_noncompleted_rate':noncompleted(control)/len(control) if control else None,
  'actual_usage':usage(planner),'adopted_nonempty':sum(bool(p['adopted_goal']) for p in plans),
  'adopted_from':dict(Counter(p['adopted_from'] for p in plans)),'logical_call_counts':dict(Counter(str(p['logical_planner_calls']) for p in plans)),
  'by_phase':{},'by_stratum':{}}
 diagnostic={};results={};pairs={};distributions={};repair_details={}
 for scope in ('all','k1','k2'):
  cc=cases if scope=='all' else [c for c in cases if c['stratum']==scope];ids={c['id'] for c in cc}
  pp=[p for p in plans if p['case'] in ids];tt=[t for t in trials if t['case'] in ids]
  phases={}
  for role in ('initial','feedback','control'):
   ee=[e for p in pp for e in p['events'] if e['role']==role]
   phases[role]={'responses':len(ee),'categories':{cat:sum(e['assessment']['category']==cat for e in ee) for cat in CATEGORIES}}
  if scope=='all':planning['by_phase']=phases
  else:planning['by_stratum'][scope]={'cases':len(pp),'adopted_nonempty':sum(bool(p['adopted_goal']) for p in pp),'by_phase':phases}
  eligible=[p for p in pp if p['diagnostic_selected'] and p['revision_required'] is True];cnt=Counter();matrix=Counter();orders=Counter()
  for p in eligible:
   roles={e['role']:e['assessment'] for e in p['events']}
   if 'feedback' not in roles or 'control' not in roles:cnt['unknown']+=1;continue
   a,b=roles['feedback']['category'],roles['control']['category'];matrix[a+' / '+b]+=1
   aa,bb=a=='nonempty-certified',b=='nonempty-certified';cnt['tie' if aa==bb else 'win' if aa else 'loss']+=1
   orders['/'.join(e['role'] for e in p['events'] if e['role']!='initial')]+=1
  diagnostic[scope]={'eligible_cases':len(eligible),'feedback_minus_control':contrast(*(cnt[k] for k in ('win','loss','tie','unknown'))),
   'interpretation':'secondary conditional comparison; certification is nonempty value_count 32, not abstention; no control plan is adopted'}
  repair_details[scope]={'feedback_category_by_control_category':dict(matrix),'observed_revision_orders':dict(orders),
   'nonempty_certification_and_abstention_separate':True}
  results[scope]={};distributions[scope]={}
  for arm in ARMS:
   armtrials=[t for t in tt if t['arm']==arm];rr=[byid[e['id']] for t in armtrials for e in t['events']]
   charged=[] if arm=='F' else [byid[e['id']] for p in pp for e in p['events'] if e['role'] in POLICY_ROLES]
   standalone=rr+charged;calls=[len(t['events']) for t in armtrials];logical=[len(t['events'])+t['planning_calls_charged'] for t in armtrials]
   pertrial=[];pertrialcost=[]
   for t in armtrials:
    records=[byid[e['id']] for e in t['events']]
    if arm!='F':records += [byid[e['id']] for e in byplan[t['case']]['events'] if e['role'] in POLICY_ROLES]
    pertrial.append(sum(r['response']['usage']['total_tokens'] for r in records))
    pertrialcost.append(sum(r['standard_usage_estimate_nano_usd'] for r in records)/1e9)
   nc=noncompleted(rr);invalid=sum(action_of(r['response']) is None for r in rr)
   val={'assigned':len(cc),'statuses':dict(Counter(t['status'] for t in armtrials)),'executor_responses':len(rr),'executor_usage':usage(rr),
    'noncompleted':nc,'parse_invalid':invalid,'noncompleted_rate':nc/len(rr) if rr else None,'parse_invalid_rate':invalid/len(rr) if rr else None,
    'gate_blocks':sum(t['final']['blocks'] for t in armtrials),'waived_trials':sum(t['final']['waived'] for t in armtrials),
    'failed_allocations':sum(t['final']['failed_allocations'] for t in armtrials),'releases':sum(t['final']['releases'] for t in armtrials),
    'invalid_actions':sum(t['final']['invalid'] for t in armtrials),'ticks_used':sum(t['initial_ticks']-t['final']['ticks'] for t in armtrials),
    'stage_first':sum(t['final']['first_allocate_stage_complete'] is True for t in armtrials if t['adopted_goal']),
    'goal_nonempty_trials':sum(bool(t['adopted_goal']) for t in armtrials),'failure_reasons':dict(Counter(t['reason'] for t in armtrials if t['status']=='FAIL')),
    'standalone_policy_usage':usage(standalone),'standalone_policy_standard_usd':sum(r.get('standard_usage_estimate_nano_usd',0) for r in standalone)/1e9,
    'standalone_policy_logical_calls':sum(logical),'median_executor_calls':statistics.median(calls) if calls else None,
    'median_standalone_policy_calls':statistics.median(logical) if logical else None,'median_standalone_policy_tokens':statistics.median(pertrial) if pertrial else None}
   results[scope][arm]=val
   distributions[scope][arm]={'executor_calls':quantiles(calls),'policy_calls':quantiles(logical),'policy_tokens':quantiles(pertrial),
    'policy_standard_usd':quantiles(pertrialcost),'request_seconds':quantiles([r['elapsed_seconds'] for r in rr]),
    'success_rate_with_assigned_denominator':val['statuses'].get('PASS',0)/len(cc) if cc else None}
  pairs[scope]={key:paired(tt,ids,*key.split('-')) for key in ('B-A','B-F','A-F')}
 arms=results['all'];complete=freeze['ready_for_execution'] is True and all(a['statuses'].get('PASS',0)+a['statuses'].get('FAIL',0)==512 for a in arms.values())
 executor_quality=all(a['noncompleted_rate'] is not None and a['noncompleted_rate']<=.05 and a['parse_invalid_rate']<=.05 for a in arms.values())
 planner_quality=planning['policy_noncompleted_rate'] is not None and planning['policy_noncompleted_rate']<=.05
 quality=executor_quality and planner_quality;decisions={}
 for key in ('B-A','B-F'):
  result=pairs['all'][key];decision='UNCERTAIN'
  if complete and quality and budget_valid:
   if result['gain']>=.05 and result['one_sided_exact_p']<=.025:decision='PASS'
   elif result['conservative_interval'][1]<.05:decision='FAIL'
  decisions[key]={'decision':decision,'contrast':result}
 overall='PASS' if all(d['decision']=='PASS' for d in decisions.values()) else 'FAIL' if any(d['decision']=='FAIL' for d in decisions.values()) else 'UNCERTAIN'
 confirm={'decision':overall,'complete':complete,'quality_gate':quality,'executor_quality_gate':executor_quality,'planner_quality_gate':planner_quality,
  'budget_assumptions_valid':budget_valid,'contrasts':decisions,
  'scope':'fixed public-task mixture, Luna low and protocol only; observed-gain and exact-test rules do not prove the true benefit is at least five percentage points'}
 costs={'planner_actual_standard_usd':sum(r['standard_usage_estimate_nano_usd'] for r in planner)/1e9,
  'shared_policy_planning_actual_standard_usd':sum(r['standard_usage_estimate_nano_usd'] for r in policy)/1e9,
  'diagnostic_control_research_only_standard_usd':sum(r['standard_usage_estimate_nano_usd'] for r in control)/1e9,
  'planner_response_seconds':quantiles([r['elapsed_seconds'] for r in planner]),
  'virtual_standalone_policy_sums_are_not_actual_billing':True}
 return planning,diagnostic,results,pairs,confirm,distributions,repair_details,costs

def audit(path,out,allow_mock=False,expected_manifest=None,exclusions=None,prepare_only=False):
 src=Archive(path);manifest=src.read('manifest.json');prep=src.read('preparation.json');cases=src.read('cases.json')
 candidates=src.read('candidate_ledger.json');slots=src.read('slots.json')
 assert manifest['version']=='selfgoal-selective-v0.1'
 assert manifest['legacy_controller_blob']=='a1af2622a582bd5cfb9e8e76e81d8db5b7594d91' and manifest['physical_environment_blob']=='528ee64525674d8fe802dbdb2e4aa781cb963c92'
 assert manifest['case_count']==512 and tuple(manifest['arms'])==ARMS and manifest['model']==MODEL
 assert (manifest['public_seed'],manifest['hidden_seed'],manifest['order_seed'],manifest['stratum_seed'])==(202612071951,202612071953,202612071957,202612071959)
 assert manifest['total_logical_calls_each_arm']==10 and manifest['physical_ticks_each_arm']==8
 assert manifest['max_output_tokens']==4096 and manifest['reasoning']=='low' and manifest['service_tier']=='default'
 assert manifest['workers']==8 and manifest['retries']==0 and manifest['max_requests']==14848
 assert manifest['analysis']['primary']==['B-A','B-F'] and manifest['analysis']['min_observed_gain']==.05 and manifest['analysis']['one_sided_exact_p_max_each']==.025
 assert manifest['rates_nano_usd_per_token']=={MODEL:{'input':100,'guard_input':125,'output':500}}
 assert 0<manifest['budget_nano_usd']<=8_000_000_000 and 0<manifest['max_duration_seconds']<=10800
 if expected_manifest:assert digest(manifest)==expected_manifest,'Frozen manifest differs'
 for name,obj in [('manifest',manifest),('cases',cases),('candidate_ledger',candidates),('slots',slots)]:assert prep[name+'_sha256']==digest(obj)
 assert prep['assigned_executor_trials']==1536 and prep['max_requests']==14848
 sampling=candidate_audit(cases,candidates,manifest,exclusions);slot_audit(cases,slots)
 artifact={'path':str(path),'bytes':path.stat().st_size if path.is_file() else None,
  'sha256':hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,'zip_crc':'PASS' if src.z else 'not_zip'}
 report={'status':'APPARATUS_PASS','new_model_calls':0,'source':artifact,'manifest_sha256':digest(manifest),'cases_sha256':digest(cases),
  'candidate_ledger_sha256':digest(candidates),'slots_sha256':digest(slots),
  'runtime':{'python':platform.python_version(),'numpy':np.__version__,'scipy':scipy.__version__},'sampling':sampling}
 if prepare_only:
  out.mkdir(parents=True,exist_ok=False);dump(out/'audit.json',report)
  print(json.dumps({'status':report['status'],'candidates':len(candidates),'cases':len(cases),'output':str(out)}));return report
 required=('plans.json','planning_freeze.json','trials.json','summary.json','budget.json')
 assert all(n in src.names for n in required),'Final inventory missing; do not confuse an interrupted run with completed research.'
 plans=src.read('plans.json');freeze=src.read('planning_freeze.json');trials=src.read('trials.json');summary=src.read('summary.json');budget=src.read('budget.json')
 records=[src.read(n) for n in sorted(src.names) if n.startswith('requests/') and n.endswith('.json')]
 ismock,budget_valid,costs=ledger_audit(records,budget,manifest,allow_mock)
 good=[r for r in records if 'response' in r and 'error' not in r];byid={r['response']['id']:r for r in good};used=set()
 assert len(byid)==len(good)
 validlabels={f'{MODEL}/{c["id"]}/planner/{role}' for c in cases for role in ('initial','feedback','control')}
 validlabels|={f'{MODEL}/{c["id"]}/executor/{arm}' for c in cases for arm in ARMS}
 assert all(r['slot'] in validlabels for r in records)
 planchecks=audit_plans(cases,slots,plans,records,freeze,byid,used)
 trialchecks,failures,interventions=audit_trials(cases,plans,slots,trials,records,byid,used)
 assert used==set(byid),'Unused or multiply assigned valid response'
 for p in plans:
  part='plan_parts/'+p['case']+'.json'
  if part in src.names:assert src.read(part)==p
 for t in trials:
  part='trial_parts/'+t['case']+'__'+t['arm']+'.json'
  if part in src.names:assert src.read(part)==t
 planning,diagnostic,results,pairs,confirm,distributions,repair_details,phasecosts=aggregate(cases,plans,trials,good,byid,freeze,budget_valid)
 expected_summary={'manifest_sha256':digest(manifest),'cases_sha256':digest(cases),'slots_sha256':digest(slots),'plans_sha256':digest(plans),
  'actual_attempts':len(records),'valid_responses':len(good),'completed_responses':sum(r['response'].get('status')=='completed' for r in good),
  'response_models':dict(Counter(r['response']['model'] for r in good)),'response_tiers':dict(Counter(str(r['response'].get('service_tier')) for r in good)),
  'usage':usage(good),'budget':budget,'statuses':dict(Counter(t['status'] for t in trials)),'planning_freeze':freeze,
  'stratum_counts':dict(Counter(c['stratum'] for c in cases)),'planning':planning,'results':results,'paired':pairs,
  'revision_diagnostic':diagnostic,'confirmatory':confirm}
 approximate_equal(expected_summary,summary,'summary')
 # Paired logical planner costs are counted twice in standalone policies but only once in actual invoices.
 logical_duplicate=phasecosts['shared_policy_planning_actual_standard_usd']
 virtual=sum(results['all'][arm]['standalone_policy_standard_usd'] for arm in ARMS)
 good_actual=sum(r['standard_usage_estimate_nano_usd'] for r in good)/1e9
 assert abs(virtual-(good_actual+logical_duplicate-phasecosts['diagnostic_control_research_only_standard_usd']))<1e-10
 report.update(status='MOCK_ONLY' if (ismock or allow_mock) else 'PASS',checks={**planchecks,**trialchecks,'full_slot_inventory':1536,
  'all_response_usage_and_reservations':'PASS','summary_fields_independently_recomputed':'PASS','Scipy_exact_p_and_simultaneous_CP_intervals':'PASS'},
  plans_sha256=digest(plans),response_statuses=dict(Counter(r['response'].get('status') for r in good)),
  trial_statuses=dict(Counter(t['status'] for t in trials)),costs=costs,phase_costs=phasecosts,budget=budget,
  planning=planning,results=results,paired=pairs,primary=confirm,revision_diagnostic=diagnostic,revision_details=repair_details,
  distributions=distributions,intervention_count=len(interventions),failed_trials_oracle_analyzed=len(failures),
  oracle_scope='Existential true-cost full-information root completion under the actual recorded controller and finite budgets; not an implementable hidden-information strategy or a model guarantee.',
  limitations=[
   'The task population is the prespecified synthetic two-stratum mixture with previous 280 public tables excluded, not arbitrary tasks or broader model families.',
   'The method combines model proposals, an external public certificate, one diagnostic revision, and selective enforcement; success does not isolate unconstrained model goal generation.',
   'PASS combines observed >=5pp with a test against zero; it does not establish a population benefit >=5pp.',
   'The simultaneous primary intervals assume independent sampled task pairs and stable sampling of the specified API policies; provider temporal dependence is not measured.',
   'Goal adoption is selected by the prespecified certificate, but all 512 cases remain in the primary analysis; certified-only subgroups are descriptive.',
   'Unique response identities, CRC/hash and independent replay verify saved evidence consistency; they do not cryptographically authenticate provider responses or invoices.',
   'Price estimates are not account balance or settled billing. The saved records lack a full timestamped concurrent reservation-admission ledger.',
   'Conditional revision-control comparisons are secondary; abstention is not counted as successful nonempty goal repair.',
   'MOCK_ONLY data verify apparatus only and must not be cited as LLM performance.'])
 out.mkdir(parents=True,exist_ok=False)
 dump(out/'audit.json',report);dump(out/'failure_analysis.json',failures);dump(out/'interventions.json',interventions)
 lines=['# 自己生成 goal 実験の独立検証','',f"監査状態: **{report['status']}**。追加のモデル API 呼出しは 0 件。",
  '',f"候補 {len(candidates)} 件の採否、512 課題、1,536 実行枠、{len(good)} 応答、{trialchecks['physical_and_controller_transitions']} 遷移を別実装で照合。",
  '',f"事前登録主要判定: **{confirm['decision']}**。非空認定 goal の採用は {planning['adopted_nonempty']}/512。空リストは abstain として別計上。",
  '', '| arm | PASS | FAIL | UNCERTAIN | NOT_RUN | gate blocks | waived | standalone 推計 USD |',
  '|---|---:|---:|---:|---:|---:|---:|---:|']
 for arm in ARMS:
  a=results['all'][arm];s=a['statuses'];lines.append(f"| {arm} | {s.get('PASS',0)} | {s.get('FAIL',0)} | {s.get('UNCERTAIN',0)} | {s.get('NOT_RUN',0)} | {a['gate_blocks']} | {a['waived_trials']} | {a['standalone_policy_standard_usd']:.6f} |")
 lines+=['','| 主要比較 | 勝 | 敗 | 観測差 pp | 片側 exact p | 同時保守区間 pp | 判定 |','|---|---:|---:|---:|---:|---|---|']
 for key in ('B-A','B-F'):
  d=confirm['contrasts'][key];x=d['contrast']
  if 'gain' in x:
   lo,hi=x['conservative_interval'];lines.append(f"| {key} | {x['win']} | {x['loss']} | {100*x['gain']:.4f} | {x['one_sided_exact_p']:.7g} | [{100*lo:.4f}, {100*hi:.4f}] | {d['decision']} |")
  else:lines.append(f"| {key} | {x['win']} | {x['loss']} | 未完 | 未完 | 未完 | UNCERTAIN |")
 lines+=['',f"共有 planner と診断 control を各 1 回数えた実費推計は ${costs['standard_usd']:.6f}、保守計上は ${costs['conservative_usd']:.6f}。残高・確定請求額ではない。",
  '',f"共有 policy planning 推計 ${phasecosts['shared_policy_planning_actual_standard_usd']:.6f} は standalone A/B にそれぞれ帰属し、診断 control 推計 ${phasecosts['diagnostic_control_research_only_standard_usd']:.6f} は研究費のみに帰属。",
  '', '主要効果の解釈は LLM 提案＋公開証明による認定＋選択的強制の方法全体に限定する。PASS は観測差 5 pp 以上とゼロ差への検定を組み合わせた事前規則であり、母集団効果が 5 pp 以上だという下限保証ではない。',
  '', 'FAIL の理想到達性は真の費用を知る存在性診断であり、部分観測下の LLM が実現できる保証ではない。',
  '', 'ERROR CHECK: 全候補、public certificate、採用順序、control 不使用、freeze、全状態、全容量、全応答 ID、費用、主要検定を照合。MOCK_ONLY は性能証拠に含めない。']
 (out/'findings_ja.md').write_text('\n'.join(lines)+'\n')
 print(json.dumps({'status':report['status'],'requests':len(records),'trials':len(trials),'primary':confirm['decision'],
  'standard_usd':costs['standard_usd'],'conservative_usd':costs['conservative_usd'],'output':str(out)}))
 return report

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--archive',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
 p.add_argument('--allow-mock',action='store_true');p.add_argument('--expected-manifest');p.add_argument('--exclusions',type=Path,required=True)
 p.add_argument('--prepare-only',action='store_true');args=p.parse_args()
 audit(args.archive,args.output,args.allow_mock,args.expected_manifest,args.exclusions,args.prepare_only)


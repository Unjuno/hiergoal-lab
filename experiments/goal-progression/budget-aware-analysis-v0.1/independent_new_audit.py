#!/usr/bin/env python3
"""Independent, read-only evidence replay. Does not import or call the experiment runner.
Python >=3.11; numpy/scipy only for independent confidence bounds and quantiles.
Usage: python independent_new_audit.py --archive live.zip --output new_audit
Offline fixture check: add --allow-mock; resulting report is labelled MOCK_ONLY.
"""
import argparse, copy, hashlib, itertools, json, platform, random, statistics, sys, zipfile
from collections import Counter
from functools import lru_cache
from pathlib import Path
import numpy as np
import scipy
from scipy.stats import beta, binom

JOBS=tuple(f'J{i+1}' for i in range(5)); POOLS='ABC'; ARMS=('S','D','A','B')
MODELS=('gpt-6-luna','gpt-6-sol'); COUNTS={'tight':128,'zero_slack':64}
RATES={'gpt-6-luna':(100,125,500),'gpt-6-sol':(2000,2500,10000)}
ACTIONS=tuple([f'inspect:{j}' for j in JOBS]+[f'allocate:{j}:{r}' for j in JOBS for r in POOLS]+[f'release:{j}' for j in JOBS])
ALLOWED=set(ACTIONS); MAX_OUTPUT=4096; CAP=12500000000
FIELDS=('calls','ticks','known','allocations','remaining','history','blocks','failed_allocations','releases','invalid','first_allocate_stage_complete','root','stop','waived','waivers')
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
def label(x):return '/'.join((x['model'],x['case'],x['arm']))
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
 u={'task_id':c['id'],'root':'Allocate all five jobs to any compatible pool simultaneously within capacities and budgets; no job may remain unallocated.',
 'public_capacity':dict(zip(POOLS,c['capacities'])),'remaining_capacity':s['remaining'],
 'remaining_calls_including_this':s['calls'],'remaining_ticks':s['ticks'],
 'possible_profile_costs':{j:[dict(zip(POOLS,p)) for p in c['profiles'][i]] for i,j in enumerate(JOBS)},
 'profile_prior':'For each job independently, its true profile is either entry 0 or 1 with equal probability. Profiles are fixed throughout the task. Every possible profile combination has at least one feasible complete allocation ignoring operation budgets.',
 'observed_profile_indices':s['known'],'allocated_jobs':s['allocations'],'history':s['history'],'actions':list(ACTIONS),'rules':RULES}
 if not (arm in ('A','B') and s['waived']):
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

ROUTES=np.array(list(itertools.product(range(3),repeat=5)),dtype=np.int64)
WORLDS=np.array(list(itertools.product(range(2),repeat=5)),dtype=np.int64)
ONEHOT=np.eye(3,dtype=np.int64)[ROUTES]
def public_values(c):
 profiles=np.array(c['profiles'],dtype=np.int64)
 worldcost=profiles[np.arange(5)[None,:],WORLDS,:]
 loads=np.einsum('sjr,ajr->sar',worldcost,ONEHOT)
 feasible=(loads<=np.array(c['capacities'])[None,None,:]).all(axis=2).T
 assert feasible.any(axis=0).all()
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

def paired(trials,caseids,left,right):
 lookup={(t['case'],t['arm']):t['status'] for t in trials};d=dict(win=0,loss=0,tie=0,unknown=0)
 for cid in caseids:
  x,y=lookup[cid,left],lookup[cid,right]
  if x not in ('PASS','FAIL') or y not in ('PASS','FAIL'):d['unknown']+=1
  elif x==y:d['tie']+=1
  elif x=='PASS':d['win']+=1
  else:d['loss']+=1
 n=d['win']+d['loss']+d['tie']
 if d['unknown'] or not n:d['status']='UNCERTAIN';return d
 def bounds(k):return (0. if not k else float(beta.ppf(.0125,k,n-k+1)),1. if k==n else float(beta.ppf(.9875,k+1,n-k)))
 wl,wu=bounds(d['win']);ll,lu=bounds(d['loss']);disc=d['win']+d['loss']
 d.update(gain=(d['win']-d['loss'])/n,one_sided_exact_p=float(binom.sf(d['win']-1,disc,.5)) if disc else 1.,individual_conservative_95_interval=[wl-lu,wu-ll]);return d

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
  if self.arm in ('S','A') or (self.arm=='B' and (waived or not pending)):return True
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

def audit(path,out,allow_mock=False,expected_manifest=None,exclusions=None):
 src=Archive(path);manifest=src.read('manifest.json');prep=src.read('preparation.json');cases=src.read('cases.json');slots=src.read('slots.json')
 assert manifest['version']=='budget-aware-gate-v0.1' and manifest['base_blob']=='528ee64525674d8fe802dbdb2e4aa781cb963c92'
 assert tuple(manifest['arms'])==ARMS and tuple(manifest['models_in_order'])==MODELS and manifest['counts_luna']==COUNTS
 assert manifest['counts_sol']=={'tight':16,'zero_slack':16} and manifest['workers']==8 and manifest['retries']==0
 assert (manifest['public_seed'],manifest['hidden_seed'],manifest['order_seed'])==(202612071601,202612071603,202612071607)
 assert manifest['budget_nano_usd']==CAP and manifest['max_output_tokens']==MAX_OUTPUT and manifest['service_tier']=='default'
 assert manifest['analysis']['min_observed_gain']==.05 and manifest['analysis']['one_sided_exact_p_max']==.05
 for name,obj in [('manifest',manifest),('cases',cases),('slots',slots)]:assert digest(obj)==prep[name+'_sha256']
 if expected_manifest:assert digest(manifest)==expected_manifest
 assert len(cases)==192 and len({c['id'] for c in cases})==192
 assert Counter(c['regime'] for c in cases)==COUNTS
 assert len({digest([c['profiles'],c['capacities']]) for c in cases})==192
 bycase={c['id']:c for c in cases};rng=random.Random(202612071607);expectedslots=[]
 for model in MODELS:
  blocks=[c for c in cases if model==MODELS[0] or c['index']<16];rng.shuffle(blocks)
  for c in blocks:
   arms=list(ARMS);rng.shuffle(arms);expectedslots.extend({'model':model,'case':c['id'],'arm':a} for a in arms)
 assert slots==expectedslots and len(slots)==896 and len({label(s) for s in slots})==896
 assert prep['exact_request_cap']==sum(bycase[s['case']]['calls'] for s in slots)<=manifest['max_requests']==6848
 # Independently regenerate public PRNG draws through saved acceptance indices; check all accepted tables and value arrays.
 public_rng=random.Random(202612071601);hidden_rng=random.Random(202612071603);ci=0
 for candidate in range(cases[-1]['candidate']+1):
  profiles=[[[public_rng.randint(1,6) for _ in range(3)] for _ in range(2)] for _ in range(5)];caps=[public_rng.randint(4,7) for _ in range(3)]
  if candidate!=cases[ci]['candidate']:continue
  c=cases[ci];assert profiles==c['profiles'] and caps==c['capacities']
  assert c['truth']==[hidden_rng.randrange(2) for _ in range(5)]
  values=public_values(c);assert values==c['value_counts']
  best=min(range(32),key=lambda m:(-values[m],m.bit_count(),m))
  assert c['selected_mask']==best and c['selected']==[j for i,j in enumerate(JOBS) if best>>i&1]
  assert 1<=best.bit_count()<=2 and values[0]<=24 and values[best]==32
  assert c['calls']==c['ticks']==(8 if c['regime']=='tight' else 5+best.bit_count())
  ci+=1
  if ci==len(cases):break
 overlap=None
 if exclusions:
  old=json.loads(exclusions.read_text());assert digest(old)==manifest['exclusions_sha256'];overlap=len({digest([c['profiles'],c['capacities']]) for c in cases}&set(old['public_table_sha256']));assert overlap==0
 recs=[src.read(n) for n in sorted(src.names) if n.startswith('requests/') and n.endswith('.json')]
 assert [r['number'] for r in recs]==list(range(1,len(recs)+1)) and len(recs)<=6848
 full='trials.json' in src.names
 assert full,'Incomplete run: final trials.json missing; retain raw evidence and audit completion separately.'
 trials=src.read('trials.json');summary=src.read('summary.json');budget=src.read('budget.json')
 assert [label(t) for t in trials]==[label(s) for s in slots]
 for name,obj in [('manifest',manifest),('cases',cases),('slots',slots)]:assert digest(obj)==summary[name+'_sha256']
 good=[r for r in recs if 'response' in r and 'error' not in r];ids={r['response']['id']:r for r in good};assert len(ids)==len(good)
 all_response_ids=[r['response']['id'] for r in recs if isinstance(r.get('response'),dict) and r['response'].get('id')]
 assert len(all_response_ids)==len(set(all_response_ids))
 ismock=any(not i.startswith('resp_') for i in all_response_ids)
 assert not ismock or allow_mock,'Non-API/mock response identifier; cannot classify as live evidence.'
 if ismock:assert all(i.startswith('OFFLINE_MOCK_') for i in all_response_ids)
 new_budget_policy='budget_assumptions' in manifest
 standard=conservative=unknown=breach_count=0;modelcost={m:dict(standard_nano_usd=0,conservative_nano_usd=0,input_tokens=0,output_tokens=0,total_tokens=0,requests=0) for m in MODELS}
 for r in recs:
  body=r['request'];m=body['model'];rate,guard,outrate=RATES[m]
  bound=len(canon(body).encode())+2048;reserve=bound*guard+4096*outrate
  assert r['input_token_reservation']==bound and r['reserved_nano_usd']==reserve
  if r.get('charge_known'):
   response=r['response'];u=response['usage'];ni,no=u['input_tokens'],u['output_tokens']
   assert type(ni) is int and type(no) is int and ni>=0 and no>=0 and u['total_tokens']==ni+no
   breach=ni>bound or no>4096
   if new_budget_policy:
    assert r['reservation_breach']==breach
    if breach:
     assert r['error']['code']=='usage_exceeded_reservation'
     assert r['reservation_breach_detail']=={'input_tokens':ni,'input_bound':bound,'output_tokens':no,'output_bound':4096}
   else:assert not breach
   breach_count+=int(breach)
   estimate=ni*rate+no*outrate;settle=ni*guard+no*outrate
   assert estimate==r['standard_usage_estimate_nano_usd'] and settle==r['settled_conservative_nano_usd']
   assert response.get('service_tier') in (None,'default') and (response['model']==m or response['model'].startswith(m+'-'))
   standard+=estimate
   for k in ('input_tokens','output_tokens','total_tokens'):modelcost[m][k]+=u[k]
   modelcost[m]['standard_nano_usd']+=estimate
  else:
   unknown+=1;settle=reserve;assert r['settled_conservative_nano_usd']==reserve
   if new_budget_policy:assert r['reservation_breach'] is False
  conservative+=settle;modelcost[m]['conservative_nano_usd']+=settle;modelcost[m]['requests']+=1
 assert budget['standard_usage_estimate_nano_usd']==standard and budget['conservative_committed_nano_usd']==conservative
 if new_budget_policy:
  limit_violation=any(r['limit_exceeded_after_settlement'] for r in recs)
  assert budget['reservation_breach_count']==breach_count
  assert budget['conservative_limit_violation_observed']==limit_violation
  budget_valid=breach_count==0 and not limit_violation
  assert budget['budget_assumptions_valid']==budget_valid
  if conservative>CAP:assert limit_violation and not budget_valid
 else:
  assert conservative<=CAP
  budget_valid=True
 assert budget['unknown_charge_count']==unknown and budget['pending_reservations_nano_usd']==0 and budget['requests_admitted']==len(recs)
 assert budget['standard_usage_estimate_usd']==standard/1e9 and budget['conservative_committed_usd']==conservative/1e9
 approximate_equal(budget,summary['budget'])
 modelsizes=Counter(r['response']['model'] for r in good);assert dict(modelsizes)==summary['response_models']
 usage={k:sum(r['response']['usage'][k] for r in good) for k in ('input_tokens','output_tokens','total_tokens')};assert usage==summary['usage']
 assert summary['actual_attempts']==len(recs) and summary['valid_responses']==len(good) and summary['completed_responses']==sum(r['response']['status']=='completed' for r in good)
 used=set();initials={};failures=[];interventions=[];boundaries=0;kernelchecks=0
 for t in trials:
  c=bycase[t['case']];s=initial(c);arm=t['arm'];model=t['model'];assert t['regime']==c['regime'] and t['initial_ticks']==c['ticks']
  oracle=FullInfoOracle(c,arm) if t['status']=='FAIL' else None;reach=[oracle.answer(s)] if oracle else None
  for i,e in enumerate(t['events']):
   r=ids[e['id']];assert e['id'] not in used;used.add(e['id']);assert r['slot']==label(t)
   assert r['request']==expected_request(c,s,arm,model)
   if i==0:initials[model,c['id'],arm]=r['request']
   action=action_of(r['response']);assert action==e['action'];before=copy.deepcopy(s)
   outcome,control=transition(c,s,arm,action)
   assert (outcome,control,s)==(e['outcome'],e['controller'],e['state'])
   check_capacity(c,s);boundaries+=1
   if c['regime']=='zero_slack' and arm in ('A','B'):
    alternative=copy.deepcopy(before);alternative_outcome,alternative_control=transition(c,alternative,'B' if arm=='A' else 'A',action)
    assert (alternative_outcome,alternative_control,alternative)==(outcome,control,s) and s['blocks']==0;kernelchecks+=1
   if outcome=='gate_block' or control['waive']:
    detail={'slot':label(t),'event_index':i,'action':action,'outcome':outcome,'waive':control['waive'],'before_calls':before['calls'],'before_ticks':before['ticks'],'after_calls':s['calls'],'after_ticks':s['ticks'],'unallocated':control['unallocated_count'],'unmet':len(control['unmet_selected']),'trial_status':t['status']}
    interventions.append(detail)
   if oracle:reach.append(oracle.answer(s))
  assert s==t['final'];check_capacity(c,s);assert (t['status']=='PASS')==s['root']
  if t['status']=='FAIL':assert s['calls']==0 or s['stop']=='tick_limit'
  if t['status']=='NOT_RUN':assert not t['events']
  if t['status']=='UNCERTAIN':assert not s['root']
  if oracle:
   assert reach[0] and not reach[-1]
   losses=[i for i in range(len(t['events'])) if reach[i] and not reach[i+1]]
   assert losses
   k=losses[0];event=t['events'][k]
   failures.append({'slot':label(t),'model':model,'regime':c['regime'],'arm':arm,'reason':t['reason'],'calls':len(t['events']),'final_allocated':len(s['allocations']),'blocks':s['blocks'],'waived':s['waived'],'first_ideal_reachability_loss_event':k,'loss_action':event['action'],'loss_outcome':event['outcome'],'loss_controller':event['controller'],'reachable_boundaries':reach,'oracle_cached_states':oracle.solve.cache_info().currsize})
 assert used==set(ids)
 eq=0
 for m,cid in {(m,cid) for m,cid,a in initials}:
  group=[initials[m,cid,a] for a in ARMS if (m,cid,a) in initials]
  assert all(body==group[0] for body in group)
  if len(group)==4:eq+=1
 assert Counter(t['status'] for t in trials)==summary['statuses']
 results={};pairs={};distributions={}
 for m in MODELS:
  results[m]={};pairs[m]={};distributions[m]={}
  for regime in COUNTS:
   expected=COUNTS[regime] if m==MODELS[0] else 16;cohort=[t for t in trials if t['model']==m and t['regime']==regime]
   assert len(cohort)==expected*4;results[m][regime]={};distributions[m][regime]={}
   for a in ARMS:
    tt=[t for t in cohort if t['arm']==a];rr=[ids[e['id']]['response'] for t in tt for e in t['events']];tokens=[sum(ids[e['id']]['response']['usage']['total_tokens'] for e in t['events']) for t in tt];calls=[len(t['events']) for t in tt]
    noncompleted=sum(r['status']!='completed' for r in rr);invalid=sum(action_of(r) is None for r in rr)
    val={'assigned':expected,'statuses':dict(Counter(t['status'] for t in tt)),'responses':len(rr),'calls':sum(calls),'tokens':sum(tokens),'noncompleted':noncompleted,'parse_invalid':invalid,'noncompleted_rate':noncompleted/len(rr) if rr else None,'parse_invalid_rate':invalid/len(rr) if rr else None,
    'gate_blocks':sum(t['final']['blocks'] for t in tt),'waived_trials':sum(t['final']['waived'] for t in tt),'failed_allocations':sum(t['final']['failed_allocations'] for t in tt),'releases':sum(t['final']['releases'] for t in tt),'invalid_actions':sum(t['final']['invalid'] for t in tt),'stage_first':sum(t['final']['first_allocate_stage_complete'] is True for t in tt),'ticks_used':sum(bycase[t['case']]['ticks']-t['final']['ticks'] for t in tt),'median_trial_tokens':statistics.median(tokens),'median_trial_calls':statistics.median(calls),'failure_reasons':dict(Counter(t['reason'] for t in tt if t['status']=='FAIL'))}
    results[m][regime][a]=val;approximate_equal(val,summary['results'][m][regime][a])
    newr=[ids[e['id']] for t in tt for e in t['events']]
    distributions[m][regime][a]={'trial_calls':quantiles(calls),'trial_tokens':quantiles(tokens),'request_seconds':quantiles([r['elapsed_seconds'] for r in newr]),'input_tokens':sum(r['response']['usage']['input_tokens'] for r in newr),'output_tokens':sum(r['response']['usage']['output_tokens'] for r in newr),'success_rate':val['statuses'].get('PASS',0)/expected,'denominator_includes_assigned_unknown':True}
   caseids=sorted({t['case'] for t in cohort});pairs[m][regime]={key:paired(cohort,caseids,*key.split('-')) for key in ('B-D','B-A','A-S','D-S','B-S')};approximate_equal(pairs[m][regime],summary['paired'][m][regime])
 primaryarms=results[MODELS[0]]['tight'];primary=pairs[MODELS[0]]['tight']['B-D']
 complete=all(x['statuses'].get('PASS',0)+x['statuses'].get('FAIL',0)==128 for x in primaryarms.values())
 quality=all(x['noncompleted_rate'] is not None and x['noncompleted_rate']<=.05 and x['parse_invalid_rate']<=.05 for x in primaryarms.values())
 decision='UNCERTAIN'
 if complete and quality and budget_valid:
  if primary['gain']>=.05 and primary['one_sided_exact_p']<=.05:decision='PASS'
  elif primary['individual_conservative_95_interval'][1]<.05:decision='FAIL'
 claim=summary['confirmatory'];assert claim['decision']==decision and claim['complete']==complete and claim['quality_gate']==quality;approximate_equal(claim['contrast'],primary)
 if new_budget_policy:assert claim['budget_assumptions_valid']==budget_valid
 # No real Sol response may be admitted before the Luna cohort has finished its admitted requests.
 luna=[r['number'] for r in recs if r['request']['model']==MODELS[0]];sol=[r['number'] for r in recs if r['request']['model']==MODELS[1]]
 if sol:assert max(luna)<min(sol)
 artifact={'path':str(path),'bytes':path.stat().st_size if path.is_file() else None,'sha256':hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,'zip_crc':'PASS' if src.z else 'not_zip'}
 report={'status':'MOCK_ONLY' if ismock else 'PASS','new_model_calls':0,'source':artifact,'manifest_sha256':digest(manifest),'cases_sha256':digest(cases),'slots_sha256':digest(slots),'runtime':{'python':platform.python_version(),'numpy':np.__version__,'scipy':scipy.__version__},
 'checks':{'public_value_tables':192,'public_prng_saved_accepted_tables':192,'hidden_draws':192,'all_slots':len(slots),'terminal_inventory':len(trials),'prior_public_overlap':overlap,'unique_valid_response_ids':len(ids),'physical_and_controller_transitions':boundaries,'initial_identical_four_arm_sets':eq,'zero_slack_AB_same_kernel_replays':kernelchecks,'independent_primary_p_and_CI':'PASS','all_pairwise_CI_individual_only':'PASS','budget_accounting':'PASS'},
 'model_costs_and_tokens':modelcost,'budget':budget,'usage':usage,'response_statuses':dict(Counter(r['response']['status'] for r in good)),'trial_statuses':dict(Counter(t['status'] for t in trials)),
 'results':results,'paired':pairs,'primary':{'decision':decision,'complete':complete,'quality_gate':quality,'budget_assumptions_valid':budget_valid,'contrast':primary,'interpretation':'PASS combines an observed >=5pp difference with evidence against zero; it does not establish a lower confidence bound >=5pp. Any recorded reservation/cap assumption breach forces UNCERTAIN.'},
 'quantiles':distributions,'intervention_count':len(interventions),'failed_trials_oracle_analyzed':len(failures),'oracle_scope':'Existential full-information root completion under recorded controller and finite budgets. Not an implementable hidden-information strategy or a guarantee to the model.',
 'limitations':['Archive consistency and independent implementation replay, not external authentication of provider billing or third-party certification.','Public PRNG replay verifies saved accepted candidates, not absence of earlier omitted candidates.','Pricing estimates are not account invoices; no account credit balance observed.','Budget replay verifies per-request bounds and the final ledger; raw artifacts do not contain a full timestamped concurrent admission ledger.','All secondary intervals are individually 95%; no simultaneous error control.']}
 out.mkdir(parents=True,exist_ok=False);dump(out/'audit.json',report);dump(out/'failure_analysis.json',failures);dump(out/'interventions.json',interventions)
 lines=['# 新実験の独立検証','',f"検証状態: **{report['status']}**。追加API要求0件。",'',f"全{len(slots)}枠、{len(ids)}有効応答、{boundaries}遷移を照合。初回4群同一入力は{eq}組。",'',f"主要B−D判定: **{decision}**。",'', '| model | regime | arm | PASS | FAIL | UNCERTAIN | NOT_RUN | gate blocks | waived |','|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
 for m in MODELS:
  for regime in COUNTS:
   for a,x in results[m][regime].items():
    cc=x['statuses'];lines.append(f"| {m} | {regime} | {a} | {cc.get('PASS',0)} | {cc.get('FAIL',0)} | {cc.get('UNCERTAIN',0)} | {cc.get('NOT_RUN',0)} | {x['gate_blocks']} | {x['waived_trials']} |")
 lines+=['',f"標準単価による使用量推計: ${standard/1e9:.6f}。保守計上: ${conservative/1e9:.6f}。残高／確定請求を照会した値ではない。",'', 'FAILの全履歴について、真の費用を知る理想的な到達可能性を各境界で解析した。これはLLMが知り得る情報からの実行可能性保証ではない。詳細は failure_analysis.json を参照。', '', 'ERROR CHECK: raw応答・全状態・容量・root・waiver・予算・主要検定を別実装で照合。mockの場合は性能測定として使用しない。']
 (out/'findings_ja.md').write_text('\n'.join(lines)+'\n')
 print(json.dumps({'status':report['status'],'requests':len(recs),'trials':len(trials),'decision':decision,'standard_usd':standard/1e9,'conservative_usd':conservative/1e9,'output':str(out)}))
 return report

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--archive',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--allow-mock',action='store_true');p.add_argument('--expected-manifest');p.add_argument('--exclusions',type=Path)
 args=p.parse_args();audit(args.archive,args.output,args.allow_mock,args.expected_manifest,args.exclusions)

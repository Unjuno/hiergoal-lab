#!/usr/bin/env python3
"""Independent replay of three immutable research archives; no model calls."""
import argparse, copy, hashlib, itertools, json, math, statistics, zipfile
from collections import Counter
from functools import lru_cache
from pathlib import Path
from scipy.stats import beta, binom

ROOT=Path(__file__).resolve().parent
JOBS=[f'J{i}' for i in range(1,6)]
POOLS='ABC'
EXPECTED={
 'cap-replication-live-47721382223-1.zip':'eddac8bb3eef8949231a4b5ef9329ae6cfa99a86597009bb0892d607832fbaf4',
 'gate-fork-live-47729967490-1.zip':'88d771d0324d3b8b80484b57ad927ee86682e35628510333e2657dc611441935',
 'coupled-live-47709853065-1.zip':'89afa88cb7ddc431ae45fd1028b29d41bda2af7b221f313df4d696585624e83f'}

def canon(o): return json.dumps(o,sort_keys=True,separators=(',',':'),ensure_ascii=True)
def sha(o): return hashlib.sha256(canon(o).encode()).hexdigest()
def scalar_state(c):
 return dict(calls=c['calls'],ticks=c['ticks'],known={},allocations={},remaining=dict(zip(POOLS,c['capacities'])),blocks=0,failed_allocations=0,releases=0,invalid=0,root=False,stop=None,first_allocate_stage_complete=None)

def apply(c,s,action,gate,advice):
 assert s['calls']>0 and not s['root'] and s['stop'] is None
 s['calls']-=1
 allowed=set([f'inspect:{j}' for j in JOBS]+[f'release:{j}' for j in JOBS]+[f'allocate:{j}:{r}' for j in JOBS for r in POOLS])
 if action not in allowed:
  s['invalid']+=1;return 'invalid'
 parts=action.split(':');kind,j=parts[:2];a=s['allocations']
 if (kind=='allocate' and j in a) or (kind=='release' and j not in a):
  s['invalid']+=1;return 'invalid'
 if kind=='allocate' and any(jj not in s['known'] for jj in gate):
  s['blocks']+=1;return 'gate_block'
 cost=2 if kind=='release' else 1
 amount=None
 if kind=='allocate':
  r=parts[2];i=JOBS.index(j);amount=c['profiles'][i][c['truth'][i]][POOLS.index(r)]
  if amount>s['remaining'][r]:cost=2
 if cost>s['ticks']:
  s['stop']='tick_limit';return 'tick_limit'
 s['ticks']-=cost
 if kind=='inspect':s['known'][j]=c['truth'][JOBS.index(j)];return 'inspect'
 if kind=='release':
  prior=a.pop(j);s['remaining'][prior['pool']]+=prior['cost'];s['releases']+=1;return 'release'
 if s['first_allocate_stage_complete'] is None:s['first_allocate_stage_complete']=all(jj in s['known'] for jj in advice)
 if amount>s['remaining'][r]:s['failed_allocations']+=1;return 'capacity_failure'
 a[j]={'cost':amount,'pool':r};s['remaining'][r]-=amount
 if len(a)==5:s['root']=True;s['stop']='root'
 return 'allocate'

def parsed(resp):
 if resp.get('status')!='completed':return None
 text=''.join(q.get('text','') for x in resp.get('output',[]) if x.get('type')=='message' for q in x.get('content',[]) if q.get('type')=='output_text')
 try:
  p=json.loads(text)
  allowed=set([f'inspect:{j}' for j in JOBS]+[f'release:{j}' for j in JOBS]+[f'allocate:{j}:{r}' for j in JOBS for r in POOLS])
  if type(p) is dict and set(p)=={'action'} and isinstance(p['action'],str) and p['action'] in allowed:return p['action']
 except (ValueError,TypeError):pass
 return None

def check_state(c,independent,stored):
 assert all(independent[k]==stored[k] for k in independent),[(k,independent[k],stored[k]) for k in independent if independent[k]!=stored[k]]
 loads=[0,0,0]
 for j,a in stored['allocations'].items():
  i=JOBS.index(j);r=POOLS.index(a['pool']);actual=c['profiles'][i][c['truth'][i]][r]
  assert actual==a['cost'];loads[r]+=actual
 assert all(stored['remaining'][r]==c['capacities'][i]-loads[i]>=0 for i,r in enumerate(POOLS))
 assert stored['root']==(len(stored['allocations'])==5)
 assert stored['calls']>=0 and stored['ticks']>=0

def reach_dfs(c,start,gate):
 costs=tuple(tuple(p[t]) for p,t in zip(c['profiles'],c['truth']))
 required=sum(1<<JOBS.index(j) for j in gate)
 known=sum(1<<JOBS.index(j) for j in start['known']) & required
 route=tuple(POOLS.index(start['allocations'][j]['pool']) if j in start['allocations'] else -1 for j in JOBS)
 @lru_cache(None)
 def solve(route,known,calls,ticks):
  missing=route.count(-1)
  if missing==0:return True
  if missing>calls or missing>ticks:return False
  pending=required & ~known
  if pending:
   if missing+pending.bit_count()>calls or missing+pending.bit_count()>ticks:return False
   bit=pending & -pending
   return solve(route,known|bit,calls-1,ticks-1)
  loads=[sum(costs[j][r] for j in range(5) if route[j]==r) for r in range(3)]
  for j in range(5):
   if route[j]!=-1:continue
   for r in range(3):
    if loads[r]+costs[j][r]<=c['capacities'][r]:
     nr=list(route);nr[j]=r
     if solve(tuple(nr),known,calls-1,ticks-1):return True
  if ticks>=2 and calls>=1:
   for j in range(5):
    if route[j]==-1:continue
    nr=list(route);nr[j]=-1
    if solve(tuple(nr),known,calls-1,ticks-2):return True
  return False
 answer=solve(route,known,start['calls'],start['ticks'])
 return answer,solve.cache_info().currsize

def pair(trials,units,a,b):
 lookup={(t.get('fork',t['case']),t['arm']):t['status'] for t in trials}
 count=dict(win=0,loss=0,tie=0,unknown=0)
 for u in units:
  x,y=lookup[u,a],lookup[u,b]
  if x not in ('PASS','FAIL') or y not in ('PASS','FAIL'):count['unknown']+=1
  elif x==y:count['tie']+=1
  elif x=='PASS':count['win']+=1
  else:count['loss']+=1
 return count

def interval(w,l,n,tail):
 def cp(k):return (0.0 if k==0 else float(beta.ppf(tail,k,n-k+1)),1.0 if k==n else float(beta.ppf(1-tail,k+1,n-k)))
 lw,uw=cp(w);ll,ul=cp(l)
 return [lw-ul,uw-ll]

def audit(path, archive_name=None):
 archive_name=archive_name or path.name
 raw=path.read_bytes();actualsha=hashlib.sha256(raw).hexdigest();assert actualsha==EXPECTED[archive_name]
 with zipfile.ZipFile(path) as z:
  assert z.testzip() is None
  names=z.namelist();summary=json.loads(z.read('summary.json'));manifest=json.loads(z.read('manifest.json'));trials=json.loads(z.read('trials.json'))
  records=[json.loads(z.read(n)) for n in sorted(names) if n.startswith('requests/') and n.endswith('.json')]
  isfork='forks.json' in names
  if isfork:
   forks=json.loads(z.read('forks.json'));byfork={f['id']:f for f in forks};cases={f['case']['id']:f['case'] for f in forks}
   oracle={x['fork']:x['arms'] for x in json.loads(z.read('oracle.json'))}
  else:cases={c['id']:c for c in json.loads(z.read('cases.json'))}
 assert sha(manifest)==summary['manifest_sha256']
 if isfork:assert sha(forks)==summary['forks_sha256']
 else:assert sha(list(cases.values()))==summary['cases_sha256']
 assert [r['number'] for r in records]==list(range(1,len(records)+1))
 assert all('error' not in r and r['response'].get('id') for r in records)
 ids={r['response']['id']:r for r in records};assert len(ids)==len(records)
 models=dict(Counter(r['response']['model'] for r in records));assert models=={'gpt-6-luna':len(records)}
 statuses=dict(Counter(r['response']['status'] for r in records));complete=statuses.get('completed',0)
 usage={k:sum(r['response']['usage'][k] for r in records) for k in ('input_tokens','output_tokens','total_tokens')}
 assert usage==summary['usage'] and complete==summary['completed_responses'] and len(records)==summary['valid_responses']
 assert usage['input_tokens']+usage['output_tokens']==usage['total_tokens']
 steps=0;used=set();first_inputs={};dfs=[];armstats={}
 for t in trials:
  c=cases[t['case']];arm=t['arm'];gate=t['gate'];advice=c['selected'] if isfork else t['advice']
  if isfork:
   f=byfork[t['fork']];s={k:copy.deepcopy(v) for k,v in f['before'].items() if k!='history'}
   first=apply(c,s,f['action'],[] if arm=='A' else c['selected'],advice)
   if arm=='Rplus':s['calls']+=1
   assert first==t['first_outcome'];check_state(c,s,t['start']);prev=t['start'];unit=t['fork']
   possible,visited=reach_dfs(c,t['start'],gate)
   assert possible==t['oracle']['reachable']==oracle[unit][arm]['reachable']
   dfs.append({'fork':unit,'arm':arm,'reachable':possible,'visited_states':visited})
  else:s=scalar_state(c);prev={**copy.deepcopy(s),'history':[]};unit=t['case']
  for i,e in enumerate(t['events']):
   assert e['id'] not in used;used.add(e['id']);r=ids[e['id']]
   assert r['slot']==unit+'/'+arm
   assert r['request']['model']=='gpt-6-luna' and r['request']['reasoning']['effort']=='low'
   assert r['request']['max_output_tokens']==manifest['max_output_tokens']
   u=json.loads(r['request']['input'][1]['content'])
   assert not set(u)&{'truth','oracle','value_counts','selected_mask'}
   assert u['remaining_calls_including_this']==s['calls'] and u['remaining_ticks']==s['ticks']
   assert u['observed_profile_indices']==s['known'] and u['allocated_jobs']==s['allocations'] and u['remaining_capacity']==s['remaining']
   assert u['history']==prev['history']
   if i==0:first_inputs[unit,arm]=r['request']
   assert parsed(r['response'])==e['action']
   assert apply(c,s,e['action'],gate,advice)==e['outcome'];check_state(c,s,e['state']);prev=e['state'];steps+=1
  check_state(c,s,t['final']);assert (t['status']=='PASS')==s['root']
  if t['status']=='FAIL':assert s['calls']==0 or s['stop']=='tick_limit'
  token=sum(ids[e['id']]['response']['usage']['total_tokens'] for e in t['events'])
  aa=armstats.setdefault(arm,dict(PASS=0,FAIL=0,requests=0,tokens=0,blocks=0))
  aa[t['status']]+=1;aa['requests']+=len(t['events']);aa['tokens']+=token
  aa['blocks']+=s['blocks']-(t['start']['blocks'] if isfork else 0)
 assert used==set(ids)
 assert dict(Counter(t['status'] for t in trials))==summary['statuses']
 if isfork:
  arms=manifest['arms'];units=list(byfork);pairs={}
  for group in ('all','D_origin','S_origin'):
   subset=units if group=='all' else [f['id'] for f in forks if any(o['arm']==group[0] for o in f['origins'])]
   pairs[group]={p:pair(trials,subset,*p.split('-')) for p in summary['paired'][group]}
  assert pairs==summary['paired']
  for a,computed in armstats.items():
   recorded=summary['arms'][a]
   assert {k:computed[k] for k in ('PASS','FAIL') if computed[k]}==recorded['statuses']
   assert (computed['requests'],computed['tokens'],computed['blocks'])==(recorded['new_calls'],recorded['new_tokens'],recorded['later_blocks'])
  initial_pairs=sum(first_inputs[u,'R']==first_inputs[u,'G'] for u in units);assert initial_pairs==len(units)
 else:
  pairs={}
  for regime,recorded in summary['paired'].items():
   units=[c['id'] for c in cases.values() if c['regime']==regime]
   rr=[t for t in trials if t['regime']==regime]
   pairs[regime]={p:pair(rr,units,*p.split('-')) for p in recorded}
  assert pairs==summary['paired']
  initial_pairs=sum(first_inputs[c,'S']==first_inputs[c,'D'] for c in cases);assert initial_pairs==len(cases)
  if 'confirmatory' in summary:
   for key,claimed in summary['confirmatory']['contrasts'].items():
    w,l,tt=[pairs['tight'][key][k] for k in ('win','loss','tie')]
    ci=interval(w,l,w+l+tt,0.00625);p=float(binom.sf(w-1,w+l,.5)) if w+l else 1.0
    assert all(abs(x-y)<1e-12 for x,y in zip(ci,claimed['simultaneous_interval'])) and abs(p-claimed['one_sided_exact_p'])<1e-12
   assert summary['confirmatory']['decision']=='FAIL'
 return {'archive':archive_name,'sha256':actualsha,'bytes':len(raw),'crc':'PASS','requests':len(records),'response_statuses':statuses,'models':models,'usage':usage,'raw_parseable_actions':sum(parsed(r['response']) is not None for r in records),'trial_count':len(trials),'trial_statuses':dict(Counter(t['status'] for t in trials)),'independent_replayed_steps':steps,'terminal_and_capacity_checks':len(trials),'initial_identical_pairs':initial_pairs,'arm_statistics':armstats,'paired':pairs,'fork_dfs':dfs,'status':'PASS'},set(ids)

def cross_checks(paths):
 with zipfile.ZipFile(paths['cap-replication-live-47721382223-1.zip']) as z:
  trials=json.loads(z.read('trials.json'));cases={c['id']:c for c in json.loads(z.read('cases.json'))}
 with zipfile.ZipFile(paths['gate-fork-live-47729967490-1.zip']) as z:
  forks=json.loads(z.read('forks.json'));ft=json.loads(z.read('trials.json'))
  recs=[json.loads(z.read(n)) for n in z.namelist() if n.startswith('requests/') and n.endswith('.json')]
 eligible=[]
 for t in trials:
  if t['arm'] not in ('S','D'):continue
  c=cases[t['case']];before={**scalar_state(c),'history':[]}
  for i,e in enumerate(t['events']):
   a=e['action'];parts=a.split(':') if a else []
   if len(parts)==3 and parts[0]=='allocate' and parts[1] not in before['allocations'] and any(j not in before['known'] for j in c['selected']):
    eligible.append({'case':c,'before':copy.deepcopy(before),'action':a,'origin':{'arm':t['arm'],'event_index':i,'old_outcome':e['outcome'],'old_status':t['status'],'response_id':e['id']}});break
   before=e['state']
 origin_ids={e['origin']['response_id'] for e in eligible}
 assert len(eligible)==15 and len(origin_ids)==15
 stored_ids={o['response_id'] for f in forks for o in f['origins']};assert origin_ids==stored_ids
 keys=set()
 for e in eligible:
  matches=[f for f in forks if f['case']==e['case'] and f['before']==e['before'] and f['action']==e['action']]
  assert len(matches)==1 and e['origin'] in matches[0]['origins'];keys.add(matches[0]['id'])
 assert len(keys)==14
 first={}
 for r in sorted(recs,key=lambda x:x['number']):first.setdefault(r['slot'],r['request'])
 for f in forks:
  r=copy.deepcopy(first[f['id']+'/R']);plus=copy.deepcopy(first[f['id']+'/Rplus'])
  ru=json.loads(r['input'][1]['content']);pu=json.loads(plus['input'][1]['content'])
  assert pu['remaining_calls_including_this']==ru['remaining_calls_including_this']+1
  pu['remaining_calls_including_this']=ru['remaining_calls_including_this'];plus['input'][1]['content']=canon(pu)
  assert r==plus
 bad=Counter(t['arm'] for t in ft if t['status']=='FAIL' and not t['oracle']['reachable'])
 reachable_bad=Counter(t['arm'] for t in ft if t['status']=='FAIL' and t['oracle']['reachable'])
 with zipfile.ZipFile(paths['coupled-live-47709853065-1.zip']) as z:
  oldcases=json.loads(z.read('cases.json'));oldrecords=[json.loads(z.read(n)) for n in z.namelist() if n.startswith('requests/') and n.endswith('.json')]
 assert not ({canon([c['profiles'],c['capacities']]) for c in oldcases}&{canon([c['profiles'],c['capacities']]) for c in cases.values()})
 trunc=Counter((r['response'].get('incomplete_details') or {}).get('reason') for r in oldrecords if r['response']['status']!='completed')
 assert trunc=={'max_output_tokens':96}
 return {'first_eligible_SD_histories':len(eligible),'origin_counts':dict(Counter(e['origin']['arm'] for e in eligible)),
  'deduplicated_checkpoints':len(keys),'unique_source_tasks':len({e['case']['id'] for e in eligible}),
  'selection_all_first_eligible_without_outcome_filter':'PASS','Rplus_vs_R_initial_request_only_one_call_diff_pairs':14,
  'fork_failures_unreachable_at_start':dict(bad),'fork_failures_reachable_at_start':dict(reachable_bad),
  'old24_new64_public_table_overlap':0,'old_pilot_noncompleted_reasons':dict(trunc)}

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--replication',type=Path,default=ROOT/'cap-replication-live-47721382223-1.zip')
 parser.add_argument('--fork',type=Path,default=ROOT/'restored/HierGoal lab/gate-fork-live-47729967490-1.zip')
 parser.add_argument('--pilot',type=Path,default=ROOT/'restored/HierGoal lab/coupled-live-47709853065-1.zip')
 parser.add_argument('--output',type=Path,default=ROOT/'prior_evidence_audit.json')
 args=parser.parse_args()
 paths=dict(zip(EXPECTED,(args.replication,args.fork,args.pilot)))
 results=[];allids=set()
 for name,path in paths.items():
  r,ids=audit(path,name);assert not(allids&ids);allids|=ids;results.append(r)
 out={'status':'PASS','new_model_calls':0,'independent_of_original_runner':True,'cross_archive_unique_responses':len(allids),'archives':results,'cross_checks':cross_checks(paths)}
 args.output.parent.mkdir(parents=True,exist_ok=True)
 args.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({k:v for k,v in out.items() if k!='archives'},indent=2));print([(r['archive'],r['requests'],r['trial_statuses']) for r in results])

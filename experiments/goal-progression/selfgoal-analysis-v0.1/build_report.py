#!/usr/bin/env python3
"""Create Japanese research report, traceable CSVs and static figures from saved evidence.

This program makes no network or model calls and never imports the experiment runner.
Required: --archive, --audit-dir, --output. Optional provenance and prior-audit files
are explicit CLI arguments. Mock evidence requires --allow-mock and is watermarked.
"""
import argparse
import csv
import hashlib
import json
import math
import platform
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import scipy
from scipy.stats import beta, binom
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ARMS=('F','A','B')
CATEGORIES=('nonempty-certified','nonempty-uncertified','abstain','invalid','noncompleted')
STATUS=('PASS','FAIL','UNCERTAIN','NOT_RUN')
CAT_JA={'nonempty-certified':'非空・認定成功','nonempty-uncertified':'非空・不十分','abstain':'空リスト・辞退','invalid':'schema 不適合','noncompleted':'API 非 completed','missing':'応答なし'}
ADOPTION_JA={'initial':'初回で認定','feedback':'診断修正後に認定','abstain_initial':'初回に辞退','abstain_feedback':'診断修正後に辞退','fallback_unproved':'未認定のため空へ退避','unavailable':'計画応答未取得'}
POLICY_ROLES=('initial','feedback')
TAIL=.00625

def require(ok,message):
 if not ok:raise ValueError(message)

def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True)
def digest(obj):return hashlib.sha256(canonical(obj).encode()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def write_json(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def same(a,b,where=''):
 if isinstance(a,bool) or isinstance(b,bool):require(type(a) is type(b) and a==b,where)
 elif type(a) is int or type(b) is int:require(type(a) is type(b) and a==b,where)
 elif type(a) is float or type(b) is float:require(type(a) is type(b) and math.isfinite(a) and math.isfinite(b) and abs(a-b)<=1e-12,where)
 elif isinstance(a,dict) and isinstance(b,dict):
  require(a.keys()==b.keys(),where+' keys')
  for k in a:same(a[k],b[k],where+'/'+str(k))
 elif isinstance(a,list) and isinstance(b,list):
  require(len(a)==len(b),where+' length')
  for i,(x,y) in enumerate(zip(a,b)):same(x,y,where+'/'+str(i))
 else:require(a==b,where)

class Saved:
 def __init__(self,path):
  self.path=Path(path);self.z=None;self.prefix=''
  if self.path.is_file():
   self.z=zipfile.ZipFile(self.path);require(self.z.testzip() is None,'ZIP CRC failure')
   manifests=[n for n in self.z.namelist() if n=='manifest.json' or n.endswith('/manifest.json')]
   require(len(manifests)==1,'Ambiguous archive root');self.prefix=manifests[0][:-len('manifest.json')]
   self.names=[n[len(self.prefix):] for n in self.z.namelist() if n.startswith(self.prefix)]
  else:self.names=[str(p.relative_to(self.path)) for p in self.path.rglob('*') if p.is_file()]
 def read(self,name):return json.loads(self.z.read(self.prefix+name) if self.z else (self.path/name).read_text())

def csv_write(path,rows,columns=None):
 columns=columns or list(dict.fromkeys(k for r in rows for k in r))
 with path.open('w',encoding='utf-8-sig',newline='') as handle:
  writer=csv.DictWriter(handle,fieldnames=columns);writer.writeheader()
  for row in rows:writer.writerow({k:canonical(v) if isinstance(v,(dict,list,tuple)) else v for k,v in row.items()})

def cp(k,n,tail=TAIL):
 return (0.0 if k==0 else float(beta.ppf(tail,k,n-k+1)),1.0 if k==n else float(beta.ppf(1-tail,k+1,n-k)))

def contrast(counts):
 w,l,t,u=(counts.get(k,0) for k in ('win','loss','tie','unknown'));n=w+l+t
 obj={'win':w,'loss':l,'tie':t,'unknown':u}
 if u or not n:obj['status']='UNCERTAIN';return obj
 lw,uw=cp(w,n);ll,ul=cp(l,n)
 obj.update(gain=(w-l)/n,one_sided_exact_p=float(binom.sf(w-1,w+l,.5)),conservative_interval=[lw-ul,uw-ll]);return obj

def pair(trials,ids,left,right):
 look={(t['case'],t['arm']):t['status'] for t in trials};counts=Counter()
 for cid in ids:
  a,b=look[cid,left],look[cid,right]
  key='unknown' if a not in ('PASS','FAIL') or b not in ('PASS','FAIL') else 'tie' if a==b else 'win' if a=='PASS' else 'loss'
  counts[key]+=1
 return contrast(counts)

def action_valid(response):
 if response.get('status')!='completed':return False
 try:
  text=''.join(c.get('text','') for m in response.get('output',[]) if m.get('type')=='message' for c in m.get('content',[]) if c.get('type')=='output_text')
  obj=json.loads(text)
  if type(obj) is not dict or set(obj)!={'action'} or not isinstance(obj['action'],str):return False
  parts=obj['action'].split(':')
  return len(parts)==2 and parts[0] in ('inspect','release') and parts[1] in ('J1','J2','J3','J4','J5') or len(parts)==3 and parts[0]=='allocate' and parts[1] in ('J1','J2','J3','J4','J5') and parts[2] in ('A','B','C')
 except (ValueError,TypeError):return False

def percent(n,d):return None if not d else 100*n/d
def q(values):return {str(p):float(np.percentile(values,p)) for p in (0,25,50,75,95,100)} if values else None
def f(value,d=2):return '—' if value is None else f'{value:.{d}f}'
def pp(value):return '—' if value is None else f'{100*value:+.3f}'
def ci_text(obj):
 bounds=obj.get('conservative_interval')
 return '未完のため算出しない' if bounds is None else f'[{100*bounds[0]:+.3f}, {100*bounds[1]:+.3f}]'
def table(headers,rows):
 def cell(x):return str(x).replace('|','\\|').replace('\n',' ')
 return '\n'.join(['| '+' | '.join(map(cell,headers))+' |','| '+' | '.join('---' for _ in headers)+' |']+['| '+' | '.join(map(cell,row))+' |' for row in rows])

def money_records(records):
 known=[r for r in records if r.get('charge_known')]
 ni=sum(r['response']['usage']['input_tokens'] for r in known);no=sum(r['response']['usage']['output_tokens'] for r in known)
 return {'requests':len(records),'known_usage_requests':len(known),'input_tokens':ni,'output_tokens':no,'total_tokens':ni+no,
  'standard_nano_usd':100*ni+500*no,'conservative_nano_usd':sum(r['settled_conservative_nano_usd'] for r in records),
  'standard_usd':(100*ni+500*no)/1e9,'conservative_usd':sum(r['settled_conservative_nano_usd'] for r in records)/1e9,
  'unknown_charge_count':len(records)-len(known)}

def load_and_recompute(args):
 src=Saved(args.archive);audit=read(args.audit_dir/'audit.json');require(audit['status'] in ('PASS','MOCK_ONLY'),'Independent audit is not passing')
 require(audit['new_model_calls']==0,'Audit must not make model calls')
 if src.path.is_file() and audit['source'].get('sha256'):
  require(hashlib.sha256(src.path.read_bytes()).hexdigest()==audit['source']['sha256'],'Archive changed since independent audit')
 manifest=src.read('manifest.json');cases=src.read('cases.json');plans=src.read('plans.json');trials=src.read('trials.json');summary=src.read('summary.json');freeze=src.read('planning_freeze.json')
 require(len(cases)==512 and len(plans)==512 and len(trials)==1536,'Final inventory must retain all assigned cases and slots')
 for name,obj in [('manifest',manifest),('cases',cases),('plans',plans),('slots',src.read('slots.json')),('candidate_ledger',src.read('candidate_ledger.json'))]:
  require(digest(obj)==audit[name+'_sha256'],'Audit hash differs: '+name)
 for field in ('planning','results','paired','budget','revision_diagnostic'):same(audit[field],summary[field],field)
 same(audit['primary'],summary['confirmatory'],'confirmatory')
 records=[src.read(n) for n in sorted(src.names) if n.startswith('requests/') and n.endswith('.json')]
 require([r['number'] for r in records]==list(range(1,len(records)+1)),'Request numbering differs')
 response_ids=[r['response']['id'] for r in records if isinstance(r.get('response'),dict) and r['response'].get('id')]
 require(len(response_ids)==len(set(response_ids)),'Duplicate response ID')
 mock=audit['status']=='MOCK_ONLY' or any(not rid.startswith('resp_') for rid in response_ids)
 require(not mock or args.allow_mock,'MOCK_ONLY evidence requires --allow-mock')
 require(all(rid.startswith('resp_') or mock and rid.startswith('OFFLINE_MOCK_') for rid in response_ids),'Unexpected response identity')
 good=[r for r in records if 'response' in r and 'error' not in r];byid={r['response']['id']:r for r in good}
 require(len(records)==summary['actual_attempts'] and len(good)==summary['valid_responses'],'Response inventory mismatch')
 bycase={c['id']:c for c in cases};byplan={p['case']:p for p in plans};trialmap={(t['case'],t['arm']):t for t in trials}
 require(len(bycase)==512 and len(byplan)==512 and len(trialmap)==1536,'Duplicate case, plan or trial')
 used=set();eventrows=[];caserows=[];trialrows=[];requestrows=[];interventions=[]
 for p in plans:
  for e in p['events']:
   require(e['id'] in byid and e['id'] not in used,'Planner response reuse or missing');used.add(e['id']);r=byid[e['id']]
   eventrows.append({'case':p['case'],'stratum':p['stratum'],'role':e['role'],'response_id':e['id'],'request_number':r['number'],
    'category':e['assessment']['category'],'goal':e['assessment']['goal'],'public_value_count':e['assessment']['value_count'],
    'schema_error':e['assessment']['schema_error'],'response_status':r['response'].get('status'),**money_records([r])})
  require(p['adopted_from']!='control','Control result adopted')
  require(p['logical_planner_calls']==sum(e['role'] in POLICY_ROLES for e in p['events']),'Incorrect policy planning charge')
 for t in trials:
  c=bycase[t['case']];p=byplan[t['case']];rr=[];before_calls=t['initial_calls'];before_ticks=t['initial_ticks']
  for i,e in enumerate(t['events']):
   require(e['id'] in byid and e['id'] not in used,'Executor response reuse or missing');used.add(e['id']);rr.append(byid[e['id']])
   if e['outcome']=='gate_block' or e['controller']['waive']:
    interventions.append({'case':c['id'],'stratum':c['stratum'],'arm':t['arm'],'event_index':i,'action':e['action'],'outcome':e['outcome'],
     'waive':e['controller']['waive'],'before_calls':before_calls,'before_ticks':before_ticks,'after_calls':e['state']['calls'],
     'after_ticks':e['state']['ticks'],'unallocated':e['controller']['unallocated_count'],'unmet':len(e['controller']['unmet_selected']),
     'trial_status':t['status'],'planning_calls_charged':t['planning_calls_charged'],'adopted_goal':t['adopted_goal']})
   before_calls=e['state']['calls'];before_ticks=e['state']['ticks']
  root=t['final'];loads=[0,0,0]
  for job,a in root['allocations'].items():
   j=int(job[1:])-1;pool='ABC'.index(a['pool']);amount=c['profiles'][j][c['truth'][j]][pool]
   require(a['cost']==amount,'Terminal cost mismatch');loads[pool]+=amount
  require(all(c['capacities'][i]-loads[i]==root['remaining']['ABC'[i]]>=0 for i in range(3)),'Terminal capacity mismatch')
  require((t['status']=='PASS')==root['root']==(len(root['allocations'])==5),'Terminal success mismatch')
  charged=[] if t['arm']=='F' else [byid[e['id']] for e in p['events'] if e['role'] in POLICY_ROLES]
  require(len(rr)+t['planning_calls_charged']<=10,'Policy call cap exceeded')
  require(t['planning_calls_charged']==(0 if t['arm']=='F' else p['logical_planner_calls']),'Planner fee mismatch')
  standalone=money_records(rr+charged);execution=money_records(rr)
  rolecat={e['role']:e['assessment']['category'] for e in p['events']}
  trialrows.append({'case':t['case'],'stratum':t['stratum'],'arm':t['arm'],'status':t['status'],'reason':t['reason'],
   'adopted_from':p['adopted_from'] if t['arm']!='F' else 'not_applicable','adopted_goal':t['adopted_goal'],'adopted_goal_size':len(t['adopted_goal']),
   'initial_goal_category':rolecat.get('initial','missing'),'shared_plan_status':p['status'],
   'executor_calls':len(rr),'planning_calls_charged':t['planning_calls_charged'],'standalone_policy_calls':len(rr)+t['planning_calls_charged'],
   'initial_executor_calls':t['initial_calls'],'remaining_calls':root['calls'],'ticks_used':t['initial_ticks']-root['ticks'],
   'final_allocated':len(root['allocations']),'gate_blocks':root['blocks'],'waived':root['waived'],'capacity_failures':root['failed_allocations'],
   'releases':root['releases'],'invalid_actions':root['invalid'],'executor_noncompleted':sum(r['response'].get('status')!='completed' for r in rr),
   'executor_parse_invalid':sum(not action_valid(r['response']) for r in rr),
   **{'executor_'+k:v for k,v in execution.items()},**{'standalone_policy_'+k:v for k,v in standalone.items()}})
 require(used==set(byid),'Unused response evidence')
 for c in cases:
  p=byplan[c['id']];roles={e['role']:e['assessment'] for e in p['events']}
  row={'case':c['id'],'index':c['index'],'stratum':c['stratum'],'stratum_index':c['stratum_index'],
   'public_table_sha256':digest([c['profiles'],c['capacities']]),'minimum_sufficient':c['minimum_sufficient'],'v0_count':c['value_counts'][0],
   'plan_status':p['status'],'initial_category':roles.get('initial',{}).get('category','missing'),
   'feedback_category':roles.get('feedback',{}).get('category','not_requested'),'control_category':roles.get('control',{}).get('category','not_requested'),
   'adopted_from':p['adopted_from'],'adopted_goal':p['adopted_goal'],'adopted_goal_size':len(p['adopted_goal']),
   'planner_policy_calls':p['logical_planner_calls'],'diagnostic_selected':p['diagnostic_selected'],'revision_required':p['revision_required'],
   'revision_order':[e['role'] for e in p['events'] if e['role']!='initial']}
  for arm in ARMS:row[arm+'_status']=trialmap[c['id'],arm]['status']
  for a,b in (('B','A'),('B','F')):
   x,y=row[a+'_status'],row[b+'_status'];row[a+'_minus_'+b]='unknown' if x not in ('PASS','FAIL') or y not in ('PASS','FAIL') else 'tie' if x==y else 'win' if x=='PASS' else 'loss'
  caserows.append(row)
 for r in records:
  _,cid,phase,role=r['slot'].split('/');resp=r.get('response',{});u=resp.get('usage') or {};money=money_records([r])
  if r.get('charge_known'):
   require(r['standard_usage_estimate_nano_usd']==money['standard_nano_usd'],'Standard cost mismatch')
   require(r['settled_conservative_nano_usd']==125*u['input_tokens']+500*u['output_tokens'],'Guard cost mismatch')
  requestrows.append({'number':r['number'],'case':cid,'phase':phase,'role_or_arm':role,'response_id':resp.get('id'),
   'response_model':resp.get('model'),'response_status':resp.get('status'),'service_tier':resp.get('service_tier'),
   'elapsed_seconds':r.get('elapsed_seconds'),'charge_known':r.get('charge_known'),'reservation_breach':r['reservation_breach'],
   'error':r.get('error'),'logical_charged_policies':(['A','B'] if role in POLICY_ROLES else [] if role=='control' else [role]),**money})
 total=money_records(records)
 require(total['standard_nano_usd']==summary['budget']['standard_usage_estimate_nano_usd'],'Total standard cost mismatch')
 require(total['conservative_nano_usd']==summary['budget']['conservative_committed_nano_usd'],'Total guard cost mismatch')
 groups=[];comparisons=[]
 for scope in ('all','k1','k2'):
  cs=cases if scope=='all' else [c for c in cases if c['stratum']==scope];ids={c['id'] for c in cs}
  for arm in ARMS:
   rows=[r for r in trialrows if r['arm']==arm and r['case'] in ids];stats=Counter(r['status'] for r in rows);observed=summary['results'][scope][arm]
   require(dict(stats)==observed['statuses'],'Group statuses mismatch')
   row={'scope':scope,'arm':arm,'assigned':len(rows),**{s.lower():stats[s] for s in STATUS},'success_pct':percent(stats['PASS'],len(rows))}
   for k in ('executor_calls','planning_calls_charged','standalone_policy_calls','ticks_used','gate_blocks','capacity_failures','releases','invalid_actions','executor_noncompleted','executor_parse_invalid'):
    row[k]=sum(r[k] for r in rows)
   row['waived_trials']=sum(r['waived'] for r in rows);row['blocked_trials']=sum(r['gate_blocks']>0 for r in rows)
   row['nonempty_goal_trials']=sum(r['adopted_goal_size']>0 for r in rows)
   for prefix in ('executor','standalone_policy'):
    for k in ('input_tokens','output_tokens','total_tokens','standard_usd','conservative_usd'):
     row[prefix+'_'+k]=sum(r[prefix+'_'+k] for r in rows)
   same(row['executor_calls'],observed['executor_responses'],'executor count');same(row['standalone_policy_standard_usd'],observed['standalone_policy_standard_usd'],'policy cost')
   for left,right in [('gate_blocks','gate_blocks'),('waived_trials','waived_trials'),('capacity_failures','failed_allocations'),
     ('releases','releases'),('invalid_actions','invalid_actions'),('ticks_used','ticks_used'),
     ('executor_noncompleted','noncompleted'),('executor_parse_invalid','parse_invalid')]:
    same(row[left],observed[right],'group metric '+left)
   same(row['executor_input_tokens'],observed['executor_usage']['input_tokens'],'group input')
   same(row['executor_output_tokens'],observed['executor_usage']['output_tokens'],'group output')
   same(row['standalone_policy_total_tokens'],observed['standalone_policy_usage']['total_tokens'],'policy tokens')
   for k in ('executor_calls','standalone_policy_calls','standalone_policy_total_tokens'):
    for name,v in (q([r[k] for r in rows]) or {}).items():row[k+'_p'+name]=v
   groups.append(row)
  for key in ('B-A','B-F','A-F'):
   a,b=key.split('-');x=pair(trials,ids,a,b);same(x,audit['paired'][scope][key],'contrast/'+scope+'/'+key)
   comparisons.append({'scope':scope,'comparison':key,'confirmatory':scope=='all' and key in ('B-A','B-F'),
    **{k:v for k,v in x.items() if k!='conservative_interval'},'lower_bound':x.get('conservative_interval',[None,None])[0],
    'upper_bound':x.get('conservative_interval',[None,None])[1],
    'decision':audit['primary']['contrasts'][key]['decision'] if scope=='all' and key in ('B-A','B-F') else 'DESCRIPTIVE'})
 # Derive validity gates and decisions again from raw outcomes and responses.
 all_groups=[g for g in groups if g['scope']=='all']
 complete=freeze['ready_for_execution'] is True and all(g['pass']+g['fail']==512 for g in all_groups)
 executor_quality=all(g['executor_calls']>0 and g['executor_noncompleted']/g['executor_calls']<=.05 and g['executor_parse_invalid']/g['executor_calls']<=.05 for g in all_groups)
 policy_records=[byid[e['id']] for p in plans for e in p['events'] if e['role'] in POLICY_ROLES]
 policy_bad=sum(r['response'].get('status')!='completed' for r in policy_records)
 planner_quality=bool(policy_records) and policy_bad/len(policy_records)<=.05
 budget_valid=not any(r['reservation_breach'] or r['limit_exceeded_after_settlement'] for r in records)
 decisions={}
 for comp in (c for c in comparisons if c['confirmatory']):
  decision='UNCERTAIN'
  if complete and executor_quality and planner_quality and budget_valid:
   if comp['gain']>=.05 and comp['one_sided_exact_p']<=.025:decision='PASS'
   elif comp['upper_bound']<.05:decision='FAIL'
  require(decision==comp['decision'],'Recomputed primary decision mismatch');decisions[comp['comparison']]=decision
 overall='PASS' if all(v=='PASS' for v in decisions.values()) else 'FAIL' if any(v=='FAIL' for v in decisions.values()) else 'UNCERTAIN'
 for key,value in {'decision':overall,'complete':complete,'executor_quality_gate':executor_quality,'planner_quality_gate':planner_quality,
  'quality_gate':executor_quality and planner_quality,'budget_assumptions_valid':budget_valid}.items():
  same(value,audit['primary'][key],'primary/'+key)
 same(dict(Counter(t['status'] for t in trials)),summary['statuses'],'summary status')
 same(dict(Counter(r['response']['model'] for r in good)),summary['response_models'],'summary models')
 same(dict(Counter(str(r['response'].get('service_tier')) for r in good)),summary['response_tiers'],'summary tiers')
 same(sum(r['response'].get('status')=='completed' for r in good),summary['completed_responses'],'summary completed')
 same({k:sum(r['response']['usage'][k] for r in good) for k in ('input_tokens','output_tokens','total_tokens')},summary['usage'],'summary usage')
 failures=read(args.audit_dir/'failure_analysis.json');expected_interventions=read(args.audit_dir/'interventions.json')
 same(interventions,expected_interventions,'interventions')
 require(len(failures)==sum(t['status']=='FAIL' for t in trials)==audit['failed_trials_oracle_analyzed'],'Missing failure analysis')
 failrows=[]
 for failure in failures:
  t=trialmap[failure['case'],failure['arm']];i=failure['first_ideal_reachability_loss_event'];event=t['events'][i]
  require(event['action']==failure['loss_action'] and event['outcome']==failure['loss_outcome'],'Oracle boundary differs')
  require(failure['reachable_boundaries'][i] and not failure['reachable_boundaries'][i+1],'Invalid viability boundary')
  before=t['events'][i-1]['state'] if i else {'calls':t['initial_calls'],'ticks':t['initial_ticks'],'allocations':{},'known':{}}
  failrows.append({**failure,'generation_adopted_from':byplan[failure['case']]['adopted_from'],
   'before_loss_calls':before['calls'],'before_loss_ticks':before['ticks'],'before_loss_allocated':len(before['allocations']),
   'before_loss_inspected':len(before['known']),'after_loss_calls':event['state']['calls'],'after_loss_ticks':event['state']['ticks']})
 require(len({(x['case'],x['arm']) for x in failrows})==len(failrows),'Duplicate failed trial')
 phasecosts={}
 for label in ('initial','feedback','control','F','A','B'):
  rr=[r for r in records if r['slot'].split('/')[-1]==label];phasecosts[label]=money_records(rr)
 logical_planner_standard=phasecosts['initial']['standard_usd']+phasecosts['feedback']['standard_usd']
 # Exact accounting equality uses valid responses; a known integrity error is not a completed policy event.
 goodactual=money_records(good)['standard_usd'];shared=sum(byid[e['id']]['standard_usage_estimate_nano_usd'] for p in plans for e in p['events'] if e['role'] in POLICY_ROLES)/1e9
 control=sum(byid[e['id']]['standard_usage_estimate_nano_usd'] for p in plans for e in p['events'] if e['role']=='control')/1e9
 virtual=sum(g['standalone_policy_standard_usd'] for g in groups if g['scope']=='all')
 same(virtual,goodactual+shared-control,'shared planning accounting identity')
 diagnostic=[];diagnostic_matrix=[];generation=[];cross=[]
 for scope in ('all','k1','k2'):
  pp=plans if scope=='all' else [p for p in plans if p['stratum']==scope]
  for role in ('initial','feedback','control'):
   events=[e for p in pp for e in p['events'] if e['role']==role];counts=Counter(e['assessment']['category'] for e in events)
   observed=audit['planning']['by_phase'][role] if scope=='all' else audit['planning']['by_stratum'][scope]['by_phase'][role]
   same({'responses':len(events),'categories':{category:counts[category] for category in CATEGORIES}},observed,'planning phase')
   for category in CATEGORIES:generation.append({'scope':scope,'phase':role,'category':category,'count':counts[category],
    'phase_responses':len(events),'assigned_cases':len(pp),'pct_of_phase_responses':percent(counts[category],len(events)),'pct_of_assigned_cases':percent(counts[category],len(pp))})
  eligible=[p for p in pp if p['diagnostic_selected'] and p['revision_required'] is True];count=Counter();matrix=Counter()
  for p in eligible:
   roles={e['role']:e['assessment']['category'] for e in p['events']};a,b=roles.get('feedback','missing'),roles.get('control','missing');matrix[a,b]+=1
   count['unknown' if 'missing' in (a,b) else 'tie' if (a=='nonempty-certified')==(b=='nonempty-certified') else 'win' if a=='nonempty-certified' else 'loss']+=1
  x=contrast(count);same(x,audit['revision_diagnostic'][scope]['feedback_minus_control'],'diagnostic/'+scope)
  diagnostic.append({'scope':scope,'eligible_cases':len(eligible),**{k:v for k,v in x.items() if k!='conservative_interval'},
   'lower_bound':x.get('conservative_interval',[None,None])[0],'upper_bound':x.get('conservative_interval',[None,None])[1],
   'interpretation':'conditional_descriptive_only','abstention_is_success':False})
  for (feedback,control),n in matrix.items():diagnostic_matrix.append({'scope':scope,'feedback_category':feedback,'control_category':control,'count':n})
 for arm in ('A','B'):
  for category in ADOPTION_JA:
   rows=[r for r in trialrows if r['arm']==arm and r['adopted_from']==category];cnt=Counter(r['status'] for r in rows)
   cross.append({'arm':arm,'adopted_from':category,'cases':len(rows),**{s.lower():cnt[s] for s in STATUS},'success_pct':percent(cnt['PASS'],len(rows)),'causal_interpretation':'not_identified_selected_subgroup'})
 return {'audit':audit,'manifest':manifest,'summary':summary,'mock':mock,'records':records,'cases':cases,'plans':plans,'trials':trials,
  'case_rows':caserows,'trial_rows':trialrows,'request_rows':requestrows,'planner_rows':eventrows,'groups':groups,'comparisons':comparisons,
  'failures':failrows,'interventions':interventions,'total_costs':total,'phase_costs':phasecosts,'generation':generation,
  'diagnostic':diagnostic,'diagnostic_matrix':diagnostic_matrix,'generation_execution':cross,
  'response_id_count':len(response_ids),'valid_response_count':len(good),'mock_note':'MOCK_ONLY — apparatus validation; no model performance evidence' if mock else 'Saved API evidence; provider authenticity is not cryptographically certified'}

def load_prior(args):
 rows=[];documents=[]
 if args.prior_budget_audit:
  a=read(args.prior_budget_audit);require(a['status']=='PASS','Prior budget audit must pass')
  documents.append({'kind':'budget-aware','path':str(args.prior_budget_audit),'sha256':hashlib.sha256(args.prior_budget_audit.read_bytes()).hexdigest(),
   'run_id':'47764296532','primary':a['primary'],'luna_tight_B_A':a['paired']['gpt-6-luna']['tight']['B-A'],'source':a['source']})
  for model,regimes in a['results'].items():
   for regime,arms in regimes.items():
    for arm,x in arms.items():
     rows.append({'experiment':'external-goal budget-aware','run_id':'47764296532','model':model,'regime':regime,'arm':arm,
      'assigned':x['assigned'],'pass':x['statuses'].get('PASS',0),'fail':x['statuses'].get('FAIL',0),'success_pct':percent(x['statuses'].get('PASS',0),x['assigned']),
      'goal_origin':'external_public_optimal_subset','not_pooled_with_new':True})
 if args.prior_evidence_audit:
  a=read(args.prior_evidence_audit);require(a['status']=='PASS','Prior archive audit must pass')
  documents.append({'kind':'earlier-three-archives','path':str(args.prior_evidence_audit),'sha256':hashlib.sha256(args.prior_evidence_audit.read_bytes()).hexdigest()})
  runids={'cap-replication-live':'47721382223','gate-fork-live':'47729967490','coupled-live':'47709853065'}
  for item in a['archives']:
   stem=next(key for key in runids if item['archive'].startswith(key));model='/'.join(sorted(item['models']))
   for arm,x in item['arm_statistics'].items():
    n=x.get('PASS',0)+x.get('FAIL',0)+x.get('UNCERTAIN',0)+x.get('NOT_RUN',0)
    rows.append({'experiment':stem,'run_id':runids[stem],'model':model,'regime':'historical protocol','arm':arm,'assigned':n,
     'pass':x.get('PASS',0),'fail':x.get('FAIL',0),'success_pct':percent(x.get('PASS',0),n),
     'goal_origin':'historical_protocol','not_pooled_with_new':True})
 return {'documents':documents,'rows':rows,'included':bool(documents)}

def figures(data,out):
 plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,'axes.spines.right':False,'savefig.dpi':220,'pdf.fonttype':42})
 mock=data['mock'];groups={r['arm']:r for r in data['groups'] if r['scope']=='all'};primary=data['audit']['primary']
 captions={}
 def save(fig,name,title):
  fig.suptitle(title,fontsize=14,fontweight='bold')
  fig.text(.5,.012,'Luna low | default tier | max output 4096 | 8 workers | policy cap 10 calls / 8 ticks',ha='center',fontsize=8,color='#444444')
  if mock:
   fig.text(.5,.5,'MOCK_ONLY',ha='center',va='center',rotation=25,fontsize=58,color='#bb2222',alpha=.16,weight='bold')
   fig.text(.5,.035,'APPARATUS CHECK ONLY — NOT MODEL PERFORMANCE',ha='center',fontsize=9,color='#aa1111',weight='bold')
  fig.tight_layout(rect=(0,.065,1,.94));fig.savefig(out/(name+'.png'),bbox_inches='tight');fig.savefig(out/(name+'.pdf'),bbox_inches='tight');plt.close(fig)
  captions[name]=title
 fig,axes=plt.subplots(1,2,figsize=(12.5,4.8))
 x=np.arange(3);bottom=np.zeros(3);colors={'pass':'#2b8c6e','fail':'#c46e5b','uncertain':'#d6ad42','not_run':'#b3b7be'}
 for status in ('pass','fail','uncertain','not_run'):
  vals=np.array([100*groups[a][status]/512 for a in ARMS]);axes[0].bar(x,vals,bottom=bottom,label=status.upper(),color=colors[status]);bottom+=vals
 for i,arm in enumerate(ARMS):axes[0].text(i,102,f"{groups[arm]['pass']}/512",ha='center',fontsize=10)
 axes[0].set(xticks=x,xticklabels=['F: free','A: advice','B: gate'],ylim=(0,110),ylabel='Percent of all assigned trials',title='Root outcomes; all 512 retained per arm')
 axes[0].legend(ncol=2,fontsize=8,loc='lower center')
 ax=axes[1]
 for i,key in enumerate(('B-A','B-F')):
  v=primary['contrasts'][key]['contrast']
  if 'gain' in v:
   point=100*v['gain'];lo,hi=[100*z for z in v['conservative_interval']]
   ax.plot([lo,hi],[i,i],color='#27679b',lw=2.5);ax.plot(point,i,'o',color='#153e63',ms=8)
   ax.annotate(f"{point:+.2f} pp; {primary['contrasts'][key]['decision']}",(point,i),xytext=(0,14),textcoords='offset points',ha='center',fontsize=9)
  else:ax.text(.5,i,'Incomplete: UNCERTAIN',transform=ax.get_yaxis_transform(),ha='center')
 ax.axvline(0,color='#777777',lw=1);ax.axvline(5,color='#b35c20',ls='--',lw=1.5,label='Observed-gain threshold: +5 pp')
 ax.set(yticks=[0,1],yticklabels=['B - A','B - F'],ylim=(-.55,1.65),xlabel='Paired success-rate difference (percentage points)',title='Two primary contrasts; simultaneous conservative 95% CI')
 ax.legend(fontsize=8,loc='lower left');save(fig,'01_primary','Prespecified decision: '+primary['decision'])
 cats=CATEGORIES+('missing',);colors2=['#2b8c6e','#c88452','#a9adb4','#cb5e64','#8d70a7','#e0e0e0']
 fig,axes=plt.subplots(1,3,figsize=(15,4.8))
 initial=Counter(r['initial_category'] for r in data['case_rows']);adoption=Counter(r['adopted_from'] for r in data['case_rows'])
 vals=[initial[c] for c in cats];axes[0].barh(range(len(cats)),vals,color=colors2);axes[0].set(yticks=range(len(cats)),yticklabels=['Certified, nonempty','Uncertified, nonempty','Abstain []','Schema invalid','API noncompleted','No response'],xlim=(0,540),title='Initial unaided proposal: 512 assigned')
 for i,v in enumerate(vals):axes[0].text(v+3,i,str(v),va='center',fontsize=9)
 adot=list(ADOPTION_JA);labels=['Initial certified','Feedback certified','Initial abstain','Feedback abstain','Unproved fallback','Unavailable'];vals=[adoption[c] for c in adot]
 axes[1].barh(range(len(adot)),vals,color=['#2b8c6e','#59a1a6','#a9adb4','#c0c3c8','#c88452','#e0e0e0']);axes[1].set(yticks=range(len(adot)),yticklabels=labels,xlim=(0,540),title='Final adoption: 512 retained')
 for i,v in enumerate(vals):axes[1].text(v+3,i,str(v),va='center',fontsize=9)
 eligible=[p for p in data['plans'] if p['diagnostic_selected'] and p['revision_required'] is True];denom=len(eligible)
 bottoms=np.zeros(2)
 for category,color in zip(cats,colors2):
  counts=[]
  for role in ('feedback','control'):
   counts.append(sum(next((e['assessment']['category'] for e in p['events'] if e['role']==role),'missing')==category for p in eligible))
  vals=np.array(counts,dtype=float)/(denom or 1)*100;axes[2].bar([0,1],vals,bottom=bottoms,label=category,color=color);bottoms+=vals
 axes[2].set(xticks=[0,1],xticklabels=['Diagnostic feedback','Neutral reconsideration'],ylim=(0,105),ylabel='Percent of diagnostic-eligible cases',title=f'Conditional revision cohort: n={denom}')
 axes[2].legend(fontsize=7,loc='lower center');save(fig,'02_goal_generation','Separate initial generation, certified adoption and revision diagnosis')
 fig,axes=plt.subplots(1,2,figsize=(12.5,4.8));phase=data['phase_costs']
 labels=['Initial planner','Feedback planner','Diagnostic control','F execution','A execution','B execution'];keys=['initial','feedback','control','F','A','B'];vals=[phase[k]['standard_usd'] for k in keys]
 axes[0].barh(range(6),vals,color=['#527da2','#72a0bd','#be9a58','#8d959c','#4b9594','#37788b'])
 for i,v in enumerate(vals):axes[0].text(v,i,f' ${v:.4f}',va='center',fontsize=9)
 axes[0].set(yticks=range(6),yticklabels=labels,xlabel='USD, known usage at manifest rates',title=f"Actual research estimate: ${data['total_costs']['standard_usd']:.4f}")
 execval=[groups[a]['executor_standard_usd'] for a in ARMS];planval=[groups[a]['standalone_policy_standard_usd']-groups[a]['executor_standard_usd'] for a in ARMS]
 axes[1].bar(x,execval,color='#527da2',label='Execution');axes[1].bar(x,planval,bottom=execval,color='#89b9a6',label='Charged policy planning')
 for i,a in enumerate(ARMS):axes[1].text(i,execval[i]+planval[i],f" ${execval[i]+planval[i]:.4f}",ha='center',va='bottom',fontsize=9)
 axes[1].set(xticks=x,xticklabels=ARMS,ylabel='USD for each standalone policy',title='Virtual policy attribution; exclude diagnostic control')
 axes[1].legend(fontsize=8);save(fig,'03_costs','Actual expenditure and standalone policy costs are distinct ledgers')
 fig,axes=plt.subplots(1,2,figsize=(12.5,4.8));xx=np.arange(3);width=.25
 for offset,key,label,color in [(-1,'gate_blocks','Rejected proposals','#b56b55'),(0,'blocked_trials','Trials with any rejection','#d2a18d'),(1,'waived_trials','Trials with waiver','#6a9da0')]:
  vals=[groups[a][key] for a in ARMS];axes[0].bar(xx+offset*width,vals,width,label=label,color=color)
 axes[0].set(xticks=xx,xticklabels=ARMS,ylabel='Count',title='Controller exposure; observed trajectories only');axes[0].legend(fontsize=8)
 outcomes=sorted({r['loss_outcome'] for r in data['failures']});bottom=np.zeros(len(outcomes))
 for arm,color in zip(ARMS,['#8d959c','#5a9b99','#397b9d']):
  vals=[sum(r['arm']==arm and r['loss_outcome']==o for r in data['failures']) for o in outcomes]
  axes[1].barh(range(len(outcomes)),vals,left=bottom,label=arm,color=color);bottom+=vals
 axes[1].set(yticks=range(len(outcomes)),yticklabels=outcomes,xlabel='Failed trials; one first loss per trajectory',title='First loss of full-information ideal reachability')
 if outcomes:axes[1].legend(fontsize=8)
 else:axes[1].text(.5,.5,'No completed FAIL trajectories',transform=axes[1].transAxes,ha='center')
 save(fig,'04_mechanism','Exposure and viability diagnostics do not identify individual causal rescue')
 return captions

def write_report(data,prior,provenance,out,plot_captions):
 a=data['audit'];m=data['manifest'];s=data['summary'];primary=a['primary'];rows={g['arm']:g for g in data['groups'] if g['scope']=='all'}
 initial=Counter(c['initial_category'] for c in data['case_rows']);adoption=Counter(c['adopted_from'] for c in data['case_rows'])
 eligible=data['diagnostic'][0];cost=data['total_costs'];phase=data['phase_costs'];sampling=a['sampling']
 no_goal=sum(not p['adopted_goal'] for p in data['plans']);goal=sum(bool(p['adopted_goal']) for p in data['plans'])
 title='MOCK_ONLY — 装置確認・研究結果ではない' if data['mock'] else '保存済み実 API データの研究報告'
 lines=[f'# HierGoal 自己生成観察 goal と選択的強制：{title}','',f"作成日時: {provenance['generated_jst']}。実行 ID: {provenance['run_id']}。",
  '', '## 1. 〈本論〉結論と主張の範囲','']
 if data['mock']:
  lines+=['**この文書・CSV・図の新データはすべて MOCK_ONLY。決定論的な疑似応答による装置確認であり、LLM の能力や新手法の有効性を示す証拠ではない。実 API の報告は新しい原 ZIP と独立監査から再生成する。**','']
 lines += [f"事前登録規則の総合判定は **{primary['decision']}**。全主要枠完了: **{primary['complete']}**、応答品質条件: **{primary['quality_gate']}**、予算前提: **{primary['budget_assumptions_valid']}**。判定と研究工程の完了は別であり、負結果・不確定結果を含めて固定計画を終える。",
  '',f"全512割当を分母にすると、初回の LLM 提案で非空 goal が公開認定を通過したのは **{initial['nonempty-certified']}/512 ({percent(initial['nonempty-certified'],512):.2f}%)**。診断 feedback 後に初めて採用されたのは **{adoption['feedback']}/512 ({percent(adoption['feedback'],512):.2f}%)**。両者を混ぜた最終非空採用は **{goal}/512**、最終 empty goal は **{no_goal}/512**。最終 empty goal には、モデルの辞退、未認定からの退避、計画未取得を含む。モデル自身が提出した空リストだけを辞退と分類し、いずれも非空の認定成功に数えない。",
  '', '評価対象は **LLM による有限語彙の観察 goal 提案＋公開情報による外部認定＋一度の診断修正＋選択的強制**。目標木一般の自律生成や、認定器なしの LLM 単独の能力を実証したとは解釈しない。',
  '',table(['群','内容','計画費用','最大論理 calls / 物理 ticks'],[
   ['F','root だけを与える自由実行','なし','10 / 8'],
   ['A','同一 LLM goal と公開認定情報を助言として与える。予算に応じた撤回あり','初回 1 call、修正時は合計 2 calls','計画を含めて 10 / 8'],
   ['B','A と同じ goal・情報・費用・撤回に、未達中の早期 allocate の拒否を追加','A と同じ共有計画を帰属','計画を含めて 10 / 8']]),
  '', '**B−A** はこの条件下で拒否を加える効果、**B−F** は生成・認定・助言・撤回・拒否と計画費用を含む方法全体の効果である。同じ上限 calls/ticks を持つことは、実際の使用 tokens、USD、遅延が等しいことを意味しない。',
  '', 'ここで「撤回」とは、中間目標を優先する明示的な助言欄を消し、B群では未達を理由とする拒否を以後停止し、履歴でinspectを任意と通知することである。初期計画のadopted_goal・採用経路・公開認定情報はplanning_informationに残る。この取扱いはA/B共通である。',
  '', '## 2. 主要結果：全ケースを保持した paired 比較','',
  table(['群','割付','PASS','FAIL','UNCERTAIN','NOT_RUN','PASS / 全割付'],[
   [arm,rows[arm]['assigned'],rows[arm]['pass'],rows[arm]['fail'],rows[arm]['uncertain'],rows[arm]['not_run'],f"{rows[arm]['success_pct']:.2f}%"] for arm in ARMS]),
  '',table(['主要比較','勝','敗','同値','未知','観測差 pp','片側 exact p','同時保守区間 pp','判定'],[
   [key,primary['contrasts'][key]['contrast']['win'],primary['contrasts'][key]['contrast']['loss'],primary['contrasts'][key]['contrast']['tie'],primary['contrasts'][key]['contrast']['unknown'],
    pp(primary['contrasts'][key]['contrast'].get('gain')),f(primary['contrasts'][key]['contrast'].get('one_sided_exact_p'),7),ci_text(primary['contrasts'][key]['contrast']),primary['contrasts'][key]['decision']] for key in ('B-A','B-F')]),
  '', '同時区間は主要 2 比較の 4 個の win/loss 確率に対する 8 本の Clopper–Pearson 尾を各 0.00625 とした保守的構成である。検定の帰無仮説は優位差ゼロであり、PASS の観測差 5 pp という条件とは別物である。PASS を「真の効果の信頼下限が 5 pp 以上」と読み替えない。',
  '',f"天井の確認：F の観測 PASS は {rows['F']['pass']}/512。B が全件成功した場合の B−F 最大観測差は {(512-rows['F']['pass'])/512*100:.3f} pp。512 件で 5 pp 以上には純増 26 件が必要であり、F が 487 件以上成功するとこの PASS 条件には届かない。結果を見て課題・閾値・標本数を変更していない。",
  '', '![主要結果](01_primary.png)','', '詳細データ: [comparisons.csv](comparisons.csv)、[groups.csv](groups.csv)、[cases.csv](cases.csv)。',
  '', '### 2.1 層別と副次比較','',
  table(['scope','群','PASS / 割付','成功率'],[[g['scope'],g['arm'],f"{g['pass']}/{g['assigned']}",f"{g['success_pct']:.2f}%"] for g in data['groups'] if g['scope']!='all']),
  '', '層別、A−F、goal 採用の有無による部分群は副次記述である。結果のよい層・認定 goal だけを選んで主要 512 件の判定を置き換えない。主要 2 比較の同時 95% という保証を副次比較全体に転用しない。',
  '', '## 3. 目標生成・辞退・診断修正を分ける','',
  table(['初回結果','件数','全 512 件中'],[[CAT_JA[category],initial[category],f"{percent(initial[category],512):.2f}%"] for category in CATEGORIES+('missing',)]),
  '',table(['最終採用経路','件数','解釈'],[[ADOPTION_JA[k],adoption[k],
   '非空認定' if k in ('initial','feedback') else '辞退・非採用・未取得。認定成功ではない'] for k in ADOPTION_JA]),
  '', '初回は公開表だけから 0〜2 個の distinct job を提出する。非空 goal の 32 世界中の公開価値が 32 なら採用する。空リストは直ちに辞退として終える。非空・不十分、schema 不適合、API 非 completed の場合だけ、提出 subset の価値または schema error による修正を 1 回求める。外部の最適 subset を代入しない。修正でも認定されなければ空 goal で実行し、当該ケースを主解析から除外しない。',
  '', '### 3.1 Feedback と単なる再考の条件付き比較','',
  f"事前指定した各層先頭最大 128 ケースのうち、初回に修正が必要だった **{eligible['eligible_cases']} ケース**が診断対象。feedback と control は同じ初回出力を起点とし、順序を事前乱択した。control の出力は実行 goal の採用に一切使っていない。",
  '',table(['対象','feedback のみ認定','control のみ認定','同値','未知','認定率差 pp','片側 exact p'],[
   [d['scope'],d['win'],d['loss'],d['tie'],d['unknown'],pp(d.get('gain')),f(d.get('one_sided_exact_p'),7)] for d in data['diagnostic']]),
  '',table(['feedback の分類','control の分類','件数'],[[CAT_JA[r['feedback_category']],CAT_JA[r['control_category']],r['count']] for r in data['diagnostic_matrix'] if r['scope']=='all']),
  '', 'この比較の成功は「非空で 32/32 認定されたこと」である。空への退避は改善として数えない。診断対象は初回修正が必要だった条件付き集団であり、全 512 課題への修正効果や実行成功の因果効果ではない。探索的な p 値から追加の確認的成功を宣言しない。',
  '', '![目標生成の分解](02_goal_generation.png)','', '詳細: [planner_events.csv](planner_events.csv)、[generation.csv](generation.csv)、[revision_diagnostic.csv](revision_diagnostic.csv)、[revision_matrix.csv](revision_matrix.csv)。',
  '', '## 4. 計画段階の不成立と実行段階の失敗','',
  table(['群','計画の最終経路','件数','実行 PASS','実行 FAIL','UNCERTAIN','NOT_RUN'],[
   [r['arm'],ADOPTION_JA[r['adopted_from']],r['cases'],r['pass'],r['fail'],r['uncertain'],r['not_run']] for r in data['generation_execution']]),
  '', '公開認定された goal でも、その後の割付、過剰な inspect、capacity failure、release、無効出力などによって root を失敗し得る。非採用 goal でも自由実行が成功し得る。上表は同時に観測された分類であり、「生成失敗が実行失敗を引き起こした」という因果分解ではない。共有 planner が不完了で planning freeze を通過しなければ、実行を始めず全枠を保存する。',
  '', '詳細: [generation_execution.csv](generation_execution.csv)、全 1,536 枠を含む [trials.csv](trials.csv)。',
  '', '## 5. 介入頻度と理想到達性の喪失','',
  table(['群','拒否提案数','一度以上拒否された trial','撤回 trial','非空 goal trial','全 512 中の拒否 trial'],[
   [arm,rows[arm]['gate_blocks'],rows[arm]['blocked_trials'],rows[arm]['waived_trials'],rows[arm]['nonempty_goal_trials'],f"{rows[arm]['blocked_trials']/512*100:.2f}%"] for arm in ARMS]),
  '', '拒否の効果が働くのは拒否可能な提案が実際に出た場合である。介入頻度が低ければ、全体平均の差が小さくなる可能性がある。ただし、実際に拒否された trial だけで成功率を比較すると処置後の選択を含むため、主要因果比較の代替にはならない。',
  '',table(['群','最初に理想到達性を失う遷移','FAIL 件数'],[
   [arm,outcome,sum(r['arm']==arm and r['loss_outcome']==outcome for r in data['failures'])]
   for arm in ARMS for outcome in sorted({r['loss_outcome'] for r in data['failures']}) if any(r['arm']==arm and r['loss_outcome']==outcome for r in data['failures'])]),
  '',f"全 **{len(data['failures'])} FAIL** に対して、独立 auditor が全履歴境界の理想到達性を計算した。この report は該当する raw event と最初の True→False 境界を再照合している。oracle は真の費用を知る理想的な成功手順の存在性であり、部分観測の LLM が発見・実行できる保証ではない。",
  '', '今回、認定 goal が未達・未撤回の B の拒否点は初回割付前の空配置に限られる。この限定下では公開認定と残り予算条件が成功政策の存在を保つ。任意の既存配置や wasted operation 後まで同じ保証を延長できない。inspect 完了集合には明示的な inspect 操作だけが入り、allocate の戻り値から推論できる知識一般とは区別している。',
  '', '![介入と失敗境界](04_mechanism.png)','', '詳細: [interventions.csv](interventions.csv)、[failure_analysis.csv](failure_analysis.csv)。',
  '', '## 6. API 使用量と二つの費用会計','',
  f"保存された要求は **{len(data['records'])} 件**、error のない応答は **{data['valid_response_count']} 件**、観測 ID は重複なしで **{data['response_id_count']} 件**。使用量が既知の応答は {cost['known_usage_requests']} 件、input {cost['input_tokens']:,} tokens、output {cost['output_tokens']:,} tokens、合計 {cost['total_tokens']:,} tokens。",
  '',f"固定 manifest の単価による実研究費の推計は **USD {cost['standard_usd']:.7f}**、保守計上は **USD {cost['conservative_usd']:.7f}**。未知請求 {cost['unknown_charge_count']} 件は元の予約を保守側で保持する。これはアカウント残高、クレジット失効額、確定請求額を照会した値ではない。",
  '',table(['実費の内訳：各応答を一度だけ計上','要求数','input tokens','output tokens','既知使用量 USD','保守 USD'],[
   [label,phase[k]['requests'],phase[k]['input_tokens'],phase[k]['output_tokens'],f(phase[k]['standard_usd'],7),f(phase[k]['conservative_usd'],7)]
   for k,label in [('initial','初回 planner'),('feedback','feedback planner'),('control','診断 control'),('F','F 実行'),('A','A 実行'),('B','B 実行')]]),
  '',table(['standalone policy','論理 calls 合計','実行 calls 中央値 [最小, 最大]','計画込み calls 中央値 [最小, 最大]','計画込み tokens 中央値 [最小, 最大]','policy 推計 USD'],[
   [arm,rows[arm]['standalone_policy_calls'],f"{rows[arm]['executor_calls_p50']:g} [{rows[arm]['executor_calls_p0']:g}, {rows[arm]['executor_calls_p100']:g}]",
    f"{rows[arm]['standalone_policy_calls_p50']:g} [{rows[arm]['standalone_policy_calls_p0']:g}, {rows[arm]['standalone_policy_calls_p100']:g}]",
    f"{rows[arm]['standalone_policy_total_tokens_p50']:g} [{rows[arm]['standalone_policy_total_tokens_p0']:g}, {rows[arm]['standalone_policy_total_tokens_p100']:g}]",f(rows[arm]['standalone_policy_standard_usd'],7)] for arm in ARMS]),
  '', 'A と B は同じ planner 応答を共有したため実費では一度だけ計上する。一方、各方法を単独運用した場合の公平な資源帰属として、初回と feedback は A・B の双方にそれぞれ帰属させる。control は研究用比較だけに用い、実行 policy の calls/tokens/USD から外す。standalone 3 群の費用を足した値は実際の総請求推計と一致しない。',
  '', '単価は manifest の input 100 nanoUSD/token、保守 input 125 nanoUSD/token、output 500 nanoUSD/token という仮定を用いた。キャッシュ等の請求調整や未知請求は実際の請求書を見ないと確定しない。費用推計の変動と成功率の標本誤差を一つの数値誤差に合成していない。',
  '', '![費用の二系統](03_costs.png)','', '詳細: [requests.csv](requests.csv)、[groups.csv](groups.csv)。',
  '', '## 7. H / T / D / C / U と測定条件','',
  table(['区分','事前定義・解釈'],[
   ['H：反証可能な主張','固定母集団・固定 Luna policy・固定 calls/ticks 下で、B が A と F の両方に優位を示す。運用上の PASS は観測差 5 pp 以上＋片側 exact p ≤ .025 を各比較に要求。'],
   ['T：最小検証','512 ケース、各 F/A/B で計 1,536 枠。goal 成功・失敗にかかわらず全ケースを保持。結果に応じた標本延長なし。全 planner 終了と plan hash 凍結後だけ実行。'],
   ['D：判定','全主要完了、各実行群の非 completed/parse-invalid ≤ 5%、policy planner（initial+feedback）の非 completed ≤ 5%、予算前提が必要。control 品質は別。各比較は observed≥5pp かつ p≤.025 で PASS、同時上限<5pp で FAIL、それ以外 UNCERTAIN。両 PASS なら総合 PASS、1 つでも FAIL なら総合 FAIL。'],
   ['C：破れ方','F の天井、低い初回認定率、修正費用による実行資源減少、助言だけで十分、拒否頻度不足、認定後の誤割付、API 時系列依存、実装/保存障害。'],
   ['U：不確かさ','標本誤差は exact 検定と CP 区間で表す。API 分布の安定性・独立性、母集団外挿、未知請求は別の未定量要因。正規近似の合成標準不確かさ u_c や拡張係数 k は、根拠のない値を設定しない。']]),
  '',table(['測定項目','条件'],[
   ['API model / reasoning / tier',f"{m['model']} / {m['reasoning']} / {m['service_tier']}"],
   ['出力上限 / 同時要求 / retry',f"{m['max_output_tokens']} tokens / {m['workers']} workers / {m['retries']}"],
   ['最大要求 / 新規要求の admission 時間上限 / 保守予算',f"{m['max_requests']} / {m['max_duration_seconds']} 秒 / USD {m['budget_nano_usd']/1e9:.2f}"],
   ['論理予算 / 物理予算','各方法 10 calls / 8 ticks。tick は模擬操作資源で、秒ではない。'],
   ['provider HW / clock / internal batch','API から非公開・未観測。client の workers=8 を provider batch size と同一視しない。'],
   ['集計環境',f"Python {platform.python_version()}, NumPy {np.__version__}, SciPy {scipy.__version__}, Matplotlib {matplotlib.__version__}; plotting backend Agg"],
   ['母集団','5 jobs × 2 profiles × 3 pools。全 32 世界が配置可能、無 inspect の固定配置の価値は 24/32 以下。inspect 対象を先に固定し、観測後に固定配置を選ぶ政策族で、全32世界に成功する最小 inspect 数は 1 または 2。任意の適応政策の最小必要数ではない。'],
   ['iid 抽出','各ケースごとに独立公平 coin で k1/k2 を選び、その層の表を棄却抽出。過去 280 表だけ除外。新 cohort 内の同一表は除外しない。'],
   ['実現した層・重複',f"k1={sampling['stratum_counts'].get('k1',0)}, k2={sampling['stratum_counts'].get('k2',0)}, cohort 内重複={sampling['within_cohort_duplicate_public_tables']}"],
   ['候補ログ',f"全 {sampling['candidates_replayed']} 候補の採否と棄却理由を独立に再計算。適格候補の省略なし。"]]),
  '', '停止上限は新しい要求の admission を止める条件であり、すでに送信済みの最大 8 要求の応答待ち・保存・監査はその後まで続き得る。会計は観測使用量で精算し、予約前提の超過時は主要判定を UNCERTAIN とする。',
  '', '### 7.1 統計式と変数表','',
  table(['記号','意味','SI 単位 / 次元','定義・範囲・前提','型'],[
   ['n','有効な paired ケース数','1（件数）','式を評価するときは正整数、主要完了時512。n=0または未知ありでは差・区間を計算しない','正整数スカラー（式の適用時）'],
   ['w, l, t','B のみ成功、相手のみ成功、同値の件数','1','w+l+t=n','非負整数スカラー'],
   ['δ̂','観測成功率差','1','(w−l)/n、表示は ×100 pp','実数スカラー'],
   ['q_w, q_l','母集団の勝・敗の確率','1','[0,1]、q_w+q_l≤1','確率'],
   ['δ','母集団の成功率差','1','q_w−q_l ∈ [−1,1]','実数スカラー'],
   ['p','片側 exact 検定 p 値','1','帰無境界で discordant の勝数を Binomial(w+l,1/2) とする','確率'],
   ['τ','各 CP 片側尾の有意水準','1','0.00625','確率定数'],
   ['L_w,U_w,L_l,U_l','勝・敗確率の CP 下限・上限','1','二項 count と n、片側尾 τ から得る [0,1] の端点','実数スカラー'],
   ['L_δ,U_δ','差の保守下限・上限','1','L_w−U_l、U_w−L_l','実数スカラー']]),
  '', r'\[\widehat{\delta}=(w-l)/n,\qquad p=\Pr\{\operatorname{Binomial}(w+l,1/2)\geq w\}.\]',
  '', r'\[L_\delta=L_w-U_l,\qquad U_\delta=U_w-L_l.\]',
  '', '導出：各ケースの成功指標の差は勝で +1、敗で −1、同値で 0 なので、その平均が観測差になる。独立同分布の paired ケースで帰無境界 q_w=q_l を仮定すると、discordant だったケースに限る勝確率は 1/2 であり、上側二項尾が exact p 値になる。q_w≤q_l の帰無では上側棄却は保守的である。',
  '', '区間の導出：主要 2 比較の勝・敗確率は合計 4 個ある。それぞれに下尾・上尾を各 0.00625 割り当てると、いずれかの端点が真値を外す確率は union bound で最大 8×0.00625=0.05。全端点が真値を挟む事象上では、勝の下限から敗の上限を引けば差以下となり、勝の上限から敗の下限を引けば差以上となる。従って両差区間の同時被覆は少なくとも 95%。比較間の独立性は union bound に不要だが、各 count の二項モデルにはケース抽出・応答政策の独立性と安定性を仮定する。',
  '', '検定の多重性：各主要片側検定の棄却確率を最大 .025 とすると、少なくとも一つの真のゼロ優位帰無を誤棄却する確率は最大 .05。さらに観測差 5 pp を要求しても棄却事象は拡大しない。ただし、この議論は真の差 5 pp 以上の証明ではない。区間構成は検定の反転と同一ではないため、p 値と保守区間を同じ判定器とみなさない。',
  '', '次元チェック：件数÷件数は無次元であり、成功率差と確率区間の単位は一致する。pp はその 100 倍の表示。tick と API call は別の無次元操作カウントで、実時間の秒へ変換しない。数値例として、純増 26 件なら 26/512×100=5.078125 pp で、純増 25 件の 4.8828125 pp は閾値に届かない。',
  '', '## 8. 既存の正・負の証拠を保持する','']
 if prior['included']:
  lines += [table(['系列','run','model','regime','群','PASS / 割付'],[[r['experiment'],r['run_id'],r['model'],r['regime'],r['arm'],f"{r['pass']}/{r['assigned']}"] for r in prior['rows']]),'']
  budgetdoc=next((d for d in prior['documents'] if d['kind']=='budget-aware'),None)
  if budgetdoc:
   prev=budgetdoc['primary'];pc=prev['contrast'];lo,hi=pc['individual_conservative_95_interval']
   lines += [f"前回 budget-aware の主比較 B−D は {pc['win']} 勝 {pc['loss']} 敗、観測差 {100*pc['gain']:+.3f} pp、p={pc['one_sided_exact_p']:.7g}、事前判定 {prev['decision']}。個別保守 95% 区間は [{100*lo:+.3f}, {100*hi:+.3f}] pp だった。これは外部選択 goal の下で、予算対応が固定ゲートより改善することについての限定証拠であり、LLM 生成 goal の比較優位ではない。",'']
   ba=budgetdoc['luna_tight_B_A']
   lines += [f"一方、前回の拒否追加 B−A は {ba['win']} 勝 {ba['loss']} 敗、観測差 {100*ba['gain']:+.3f} pp、p={ba['one_sided_exact_p']:.7g} で比較優位を確認していない。この未解決点と LLM 自己提案の条件を、新系列で別に検証した。",'']
  lines += ['旧 replication の固定ゲートの負結果、fork の限定的な回復、前回 budget-aware の B−A の非確認を、新実験の成績で消去しない。系列ごとに対象・資源・介入が異なるため、上表の成功率をまとめて一つの優位性検定にはしない。','', '再計算元と hash は [provenance.json](provenance.json)、全旧行は [prior_results.csv](prior_results.csv) に記録。']
 else:
  lines += ['旧結果の監査ファイルはこの生成呼出しでは未指定。旧系列は新 512 ケースの解析には混ぜていない。既存の正・負の証拠を数値付きで再掲する場合は --prior-budget-audit と --prior-evidence-audit を指定して再生成する。']
 lines += ['', '## 9. 証拠・再現性・限界','',
  table(['項目','記録'],[
   ['run ID',provenance['run_id']],['workflow URL',provenance['workflow_url']],['凍結 source commit',provenance['source_commit']],['凍結 runner Git blob',provenance['source_blob']],
   ['manifest SHA256',a['manifest_sha256']],['cases SHA256',a['cases_sha256']],['候補 ledger SHA256',a['candidate_ledger_sha256']],['slots SHA256',a['slots_sha256']],['plans SHA256',a['plans_sha256']],
   ['原 ZIP SHA256',provenance['archive_sha256']],['独立 audit JSON SHA256',provenance['audit_sha256']],['report generator SHA256',provenance['report_generator_sha256']]]),
  '', '証拠の階層：raw request/response と全状態を原資料とし、独立 auditor が別実装で候補・公開認定・採用・全遷移・費用・統計を再生した。この report はさらに raw inventory、使用量、分類、paired 比較、介入、FAIL 境界、全 summary と監査結果を照合している。ID・CRC・hash の整合はプロバイダーの暗号署名、外部第三者認証、請求照会を意味しない。',
  '', '主要な限界：人工的な有限配置課題と Luna low に限定される。過去の実験で構想したゲートに適した課題を設計した可能性があり、独立した自然課題への汎化は別検証である。32/32 の公開認定は外部計算による能力の一部であり、LLM 単独に帰属させない。API の時間変動・共通障害・応答相関は保存記録だけでは消去できない。非公開 hardware、clock、provider batch は未測定。',
  '', '認定後に残る成功経路の存在は、LLM がそれを選ぶ保証ではない。未達 goal による拒否と、その後の自由な割付・予算撤回を一括して「安全保証」と表現しない。全料金推計は固定単価と観測 tokens の仮定に依存する。',
  '', '## 10. 〈応用・転用例〉','',
  table(['関連分野','今回から転用できる設計','未解決の点'],[
   ['因果推論・実験計画','同じ計画を共有する A/B と、計画費込みの自由基準 F を分離し、介入機構と総合便益を切り分ける','API 時系列依存と自然課題への外挿'],
   ['制約充足・形式検証','モデルが提出した有限の候補だけを公開情報で認定し、公開認定と残予算条件から初回割付前の限定状態で成功政策の存在を保証する','巨大・連続・未完備モデルへの拡張'],
   ['ソフトウェア信頼性・運用研究','生成失敗、実行失敗、予算停止を分けて保存し、実費と policy 比較費を別計上する','より現実的な tokens/遅延/失敗コストの共同制約']]),
  '', '## 11. 〈次に考える問い〉','', '観測された差を支配したのは、初回の有用な goal 生成率、診断修正の価値、拒否が発生する頻度、それとも計画が消費した実行資源のどれか。全ケース表と失敗境界を使って説明できるか。これは今回のデータからの解釈課題であり、追加の有料実験はこの計画に含めない。',
  '', '## ERROR CHECK','',
  '- 新 report 生成での API 呼出しは 0。実験 runner を import していない。',
  '- 全 512 ケースと 1,536 実行枠を保持。非採用 goal を除外していない。',
  '- 初回認定と feedback 後採用を区別。abstain を認定成功に数えていない。',
  '- control を実行に使用せず、policy 論理費用から外した。共有計画の実費 1 回と A/B 各帰属の恒等関係を確認した。',
  '- 主要 paired 件数、SciPy p 値、同時 CP 区間、全 summary、全介入、全 FAIL の境界参照を照合した。',
  '- 図は CSV/JSON と同じ数値から作成。PNG と PDF は同一 figure の出力。MOCK は全図に透かしを付けた。',
  '', '## 一次資料と方法の出典','',
  '実験の一次資料は原 ZIP と独立監査、固定 protocol・theory、および [provenance.json](provenance.json) に記載した凍結 hash。数値の出所は各節に対応する CSV から行単位で追跡できる。',
  '', '- Clopper, C. J. & Pearson, E. S. (1934). The use of confidence or fiducial limits illustrated in the case of the binomial. *Biometrika*, 26(4), 404–413. [DOI: 10.1093/biomet/26.4.404](https://doi.org/10.1093/biomet/26.4.404)。',
  '- McNemar, Q. (1947). Note on the sampling error of the difference between correlated proportions or percentages. *Psychometrika*, 12, 153–157. [DOI: 10.1007/BF02295996](https://doi.org/10.1007/BF02295996)。本解析の exact 二項尾は上記に示した条件付き帰無分布から計算し、漸近 chi-square を使っていない。',
  '', '## 〈50字超要約〉','',
  f"固定 512 ケースの全群比較は {primary['decision']}。初回の非空認定 {initial['nonempty-certified']} 件と feedback 後採用 {adoption['feedback']} 件を区別し、辞退・非採用・実行失敗も保持した。実費と独立 policy 費用、拒否曝露と理想到達性を分離して検証した。"+(' 今回の入力は MOCK_ONLY で、LLM の実証結果ではない。' if data['mock'] else ' 主張は公開認定を伴う有限の人工課題と固定 API 条件に限る。')]
 (out/'report_ja.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

def main(args):
 data=load_and_recompute(args);prior=load_prior(args)
 require(not args.output.exists(),'Output directory already exists; use a fresh path to preserve prior evidence')
 args.output.mkdir(parents=True)
 evidence='MOCK_ONLY' if data['mock'] else 'SAVED_API_EVIDENCE'
 archivehash=hashlib.sha256(args.archive.read_bytes()).hexdigest() if args.archive.is_file() else 'directory: no single ZIP hash'
 provenance={'generated_jst':datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds'),'evidence_type':evidence,
  'run_id':args.run_id or '未指定','workflow_url':args.workflow_url or (f'https://github.com/Unjuno/hiergoal-lab/actions/runs/{args.run_id}' if args.run_id else '未指定'),
  'source_commit':args.source_commit or '未指定','source_blob':args.source_blob or '未指定',
  'archive_sha256':archivehash,'archive_bytes':args.archive.stat().st_size if args.archive.is_file() else None,
  'audit_sha256':hashlib.sha256((args.audit_dir/'audit.json').read_bytes()).hexdigest(),
  'independent_audit_status':data['audit']['status'],
  'report_generator_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
  'new_model_calls':0,'imports_experimental_runner':False,'prior_evidence':prior['documents'],
  'runtime':{'python':platform.python_version(),'numpy':np.__version__,'scipy':scipy.__version__,'matplotlib':matplotlib.__version__,'plot_backend':'Agg'},
  'recalculation':'raw saved requests/trials/plans plus independently audited oracle boundaries; integer and decision equality exact, floats absolute tolerance 1e-12',
  'command_arguments':{k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items()}}
 write_json(args.output/'provenance.json',provenance)
 collections={'cases':data['case_rows'],'trials':data['trial_rows'],'requests':data['request_rows'],
  'planner_events':data['planner_rows'],'groups':data['groups'],'comparisons':data['comparisons'],'generation':data['generation'],
  'revision_diagnostic':data['diagnostic'],'revision_matrix':data['diagnostic_matrix'],
  'generation_execution':data['generation_execution'],'failure_analysis':data['failures'],'interventions':data['interventions'],'prior_results':prior['rows']}
 for name,rows in collections.items():
  kind='HISTORICAL_SAVED_API_EVIDENCE' if name=='prior_results' else evidence
  csv_write(args.output/(name+'.csv'),[{'evidence_type':kind,**row} for row in rows],None if rows else ['evidence_type'])
 plot_captions=figures(data,args.output)
 write_report(data,prior,provenance,args.output,plot_captions)
 report_data={'evidence_type':evidence,'primary':data['audit']['primary'],'planning':data['audit']['planning'],
  'groups':data['groups'],'comparisons':data['comparisons'],'generation':data['generation'],'revision_diagnostic':data['diagnostic'],
  'revision_matrix':data['diagnostic_matrix'],'generation_execution':data['generation_execution'],
  'costs':data['total_costs'],'phase_costs':data['phase_costs'],'sampling':data['audit']['sampling'],
  'failure_boundary_counts':dict(Counter(r['arm']+'/'+r['loss_outcome'] for r in data['failures'])),
  'intervention_count':len(data['interventions']),'failure_count':len(data['failures']),
  'prior_evidence':prior,'figures':plot_captions,'source_hashes':{k:v for k,v in data['audit'].items() if k.endswith('_sha256')}}
 write_json(args.output/'report_data.json',report_data)
 files=[{'file':p.name,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(args.output.iterdir()) if p.is_file()]
 write_json(args.output/'artifact_manifest.json',{'evidence_type':evidence,'new_model_calls':0,'files':files,
  'csv_rows':{name:len(rows) for name,rows in collections.items()},'figure_pairs':list(plot_captions),
  'note':'manifest excludes its own hash; CSV historical rows retain their separate evidence label'})
 print(json.dumps({'status':evidence,'primary':data['audit']['primary']['decision'],'cases':len(data['cases']),
  'trials':len(data['trials']),'requests':len(data['records']),'files':len(files)+1,'output':str(args.output)},ensure_ascii=False))

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--archive',type=Path,required=True);parser.add_argument('--audit-dir',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
 parser.add_argument('--run-id');parser.add_argument('--workflow-url');parser.add_argument('--source-commit');parser.add_argument('--source-blob')
 parser.add_argument('--prior-budget-audit',type=Path);parser.add_argument('--prior-evidence-audit',type=Path);parser.add_argument('--allow-mock',action='store_true')
 main(parser.parse_args())

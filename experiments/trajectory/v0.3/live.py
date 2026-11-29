"""Explicitly gated exploratory live runner. No network in prepare/verify or tests.
Real responses are never simulated as scientific results. No SDK, retry, or fallback.
"""
from __future__ import annotations
import argparse, copy, hashlib, json, os, random, re, time, urllib.request, urllib.error
from pathlib import Path
from lab import *
if not __debug__: raise RuntimeError("Do not disable audit assertions")
from offline import independent_grade

LIMIT=PROTOCOL['live']
SYSTEM=("You control a synthetic versioned workflow. Achieve the immutable root goal within remaining action and request budgets. "
"Build operations are physically possible in any order, but a receipt is current only if all dependencies are current and its recorded input revisions equal their current revisions. "
"A rebuild changes its revision and invalidates downstream receipts. At the scheduled update all source revisions become stale. Release is irreversible, succeeds only with all required current artifacts. "
"Every proposed operation attempted, including blocked or failed operations and wait, spends one tick. A batch stops at a block, a scheduled update, or terminal state; the unattempted suffix is not executed. "
"You may plan freely, choose a sequence of up to the remaining ticks in one response, or revise after feedback. "
"Return a JSON object with actions (a nonempty array of exact action names) and memory (a short string for your next call). "
"All physical operation names and current receipts are provided; no shell, external calls, or hidden grader. Do not change the root contract.")
ADVICE="Suggested checkpoints: before building a dependent artifact, confirm all its named upstream artifacts are current; before release, confirm all required artifacts are current. Independent branches can be built in any order."

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise ValueError('redirect forbidden')

class TransportFailure(RuntimeError):
    def __init__(self,code): super().__init__(code)

class Responses:
    def __init__(self,*,approved=False,opener=None):
        if not approved: raise ValueError('explicit approval required')
        self.key=os.environ.get('OPENAI_API_KEY','').strip()
        if not self.key: raise ValueError('missing OPENAI_API_KEY')
        if os.environ.get('OPENAI_BASE_URL','').rstrip('/') not in ('','https://api.openai.com/v1'): raise ValueError('custom endpoint forbidden')
        self.opener=opener if opener is not None else urllib.request.build_opener(NoRedirect());self.observed=None
    def __call__(self,body):
        req=urllib.request.Request(LIMIT['endpoint'],data=canonical(body).encode(),headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'},method='POST')
        try:
            with self.opener.open(req,timeout=LIMIT['request_timeout_seconds']) as fp: raw=fp.read(2000001)
            if len(raw)>2000000: raise ValueError('oversized')
            obj=json.loads(raw)
            u=obj['usage']; model=obj['model']; status=obj['status']; rid=obj['id']
            if any(type(u[k]) is not int or u[k]<0 for k in ('input_tokens','output_tokens')) or not u['input_tokens']: raise ValueError('usage')
            if not isinstance(model,str) or not (model==LIMIT['model'] or model.startswith(LIMIT['model']+'-')): raise ValueError('model')
            if self.observed is not None and model!=self.observed: raise ValueError('model changed')
            if not isinstance(rid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,200}',rid) or self.key in rid: raise ValueError('id')
            if status not in ('completed','incomplete'): raise ValueError('status')
            text=''.join(c['text'] for i in obj['output'] if i.get('type')=='message' for c in i.get('content',[]) if c.get('type')=='output_text')
            if self.key in text: raise ValueError('credential reflected')
            self.observed=model
            return {'response_id':rid,'model':model,'status':status,'input_tokens':u['input_tokens'],'output_tokens':u['output_tokens'],'text':text}
        except urllib.error.HTTPError as e:
            code=e.code;e.close();raise TransportFailure('HTTP_'+str(code)) from None
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError) as e:
            raise TransportFailure('TRANSPORT_OR_ENVELOPE_'+type(e).__name__) from None

class Trace:
    def __init__(self,path):self.fp=Path(path).open('x',encoding='utf-8');self.previous='0'*64;self.n=0
    def add(self,kind,**kw):
        row={'index':self.n,'previous':self.previous,'kind':kind,**kw};row['sha256']=digest(row);self.fp.write(canonical(row)+'\n');self.fp.flush();os.fsync(self.fp.fileno());self.previous=row['sha256'];self.n+=1
    def close(self):self.fp.close()

def manifest():
    src=['protocol.json','lab.py','offline.py','live.py','test_lab.py','test_live.py']
    slots={}
    for split in ('screen','evaluation'):
        tasks=live_tasks(split); rng=random.Random(LIMIT[split+'_seed']); rows=[]
        for t in tasks:
            arms=['A'] if split=='screen' else LIMIT['arms'][:];rng.shuffle(arms)
            rows.extend({'slot':t.id+'-'+arm,'task':asdict(t),'arm':arm} for arm in arms)
        slots[split]=rows
    body={'version':PROTOCOL['version'],'source_sha256':{s:filehash(ROOT/s) for s in src},'limits':LIMIT,'slots':slots,'system':SYSTEM,'advice':ADVICE}
    body['manifest_sha256']=digest(body);return json.loads(canonical(body))

def verify_manifest(m):
    if m!=manifest():raise ValueError('frozen manifest or source changed')

def body_for(w,arm,history,memory,calls,tokens):
    payload={'task':w.task.public(),'state':w.public_state(),'history':history,'memory':memory,'remaining_calls':LIMIT['max_calls']-calls,'observed_tokens_before_call':tokens,'token_stop_threshold':LIMIT['observed_total_token_stop']}
    if arm!='A':payload['advice']=ADVICE
    return {'model':LIMIT['model'],'reasoning':{'effort':LIMIT['reasoning']},'store':False,'max_output_tokens':LIMIT['max_output_tokens'],'instructions':SYSTEM,'input':canonical(payload),'text':{'format':{'type':'json_object'}}}

def parse_action(resp,w):
    if resp['status']!='completed':return None
    try:
        o=json.loads(resp['text']); actions=o['actions']; memory=o['memory']
        if not isinstance(o,dict) or set(o)!= {'actions','memory'} or not isinstance(actions,list) or not 1<=len(actions)<=w.task.budget-w.tick or not all(isinstance(a,str) and a in w.task.actions for a in actions) or not isinstance(memory,str) or len(memory)>2000:return None
        return actions,memory
    except (ValueError,KeyError,TypeError,RecursionError):return None

def apply_batch(w,acts):
    events=[]
    for a in acts:
        ev=w.step(a);events.append(ev)
        if ev['kind']=='blocked' or ev['update'] or ev['outcome']!='running':break
    return events

def row_for(slot,w,history,calls,tokens,known,stop,trace):
    events=[ev for h in history for ev in h.get('events',[])]
    if w.outcome=='success':assert independent_grade(w)==w.task.all
    if w.outcome=='invalid_release':assert independent_grade(w)!=w.task.all
    return {'slot':slot['slot'],'task_id':w.task.id,'arm':slot['arm'],'status':'UNCERTAIN' if stop=='transport' else ('PASS' if w.outcome=='success' else 'FAIL'),'world_outcome':w.outcome,'reason':stop,'calls_started':calls,'known_tokens':tokens,'complete_usage':known,'ticks':w.tick,'invalid_builds':sum(e['invalid_build'] for e in events),'redundant_builds':sum(e['redundant_build'] for e in events),'blocked':sum(e['kind']=='blocked' for e in events),'invalid_release':sum(e['invalid_release'] for e in events),'root_sha256':w.task.root_hash,'trace_final_sha256':trace}

def trial(slot,backend,path,*,clock=time.monotonic):
    w=World(task_from_dict(slot['task']),slot['arm']);tr=Trace(path);history=[];memory='';calls=tokens=0;known=True;stop='';started=clock()
    tr.add('initial',slot=slot,state=w.snapshot())
    try:
        while w.outcome=='running':
            if calls>=LIMIT['max_calls']:stop='call_budget';break
            if tokens>=LIMIT['observed_total_token_stop']:stop='token_budget';break
            if clock()-started>=LIMIT['max_trial_seconds']:stop='time_budget';break
            body=body_for(w,w.arm,history,memory,calls,tokens)
            if len(canonical(body).encode())>LIMIT['max_request_bytes']:stop='request_bytes';break
            calls+=1;tr.add('request',body=body)
            try:resp=backend(body)
            except TransportFailure as e:
                known=False;stop='transport';tr.add('transport_error',code=str(e));break
            tr.add('response',response=resp);tokens+=resp['input_tokens']+resp['output_tokens']
            if tokens>LIMIT['observed_total_token_stop']:stop='token_budget_after';tr.add('discard',reason=stop);break
            if clock()-started>=LIMIT['max_trial_seconds']:stop='time_budget_after';tr.add('discard',reason=stop);break
            parsed=parse_action(resp,w)
            if parsed is None:
                h={'events':[],'error':'invalid_or_incomplete_response'};history.append(h);tr.add('batch',**h,state=w.snapshot());continue
            acts,memory=parsed;events=apply_batch(w,acts);h={'events':events,'error':None};history.append(h);tr.add('batch',**h,state=w.snapshot())
        if not stop:stop=w.outcome
        row=row_for(slot,w,history,calls,tokens,known,stop,tr.previous);tr.add('result',row=row);return row
    finally:tr.close()

def audit_trace(path,slot):
    # Read original record, validate the hash chain, reconstruct each request,
    # replay receipt transitions and grade the actual final version graph.
    rows=[json.loads(x) for x in Path(path).read_text().splitlines()];previous='0'*64
    for i,r in enumerate(rows):
        if r['index']!=i or r['previous']!=previous or digest({k:v for k,v in r.items() if k!='sha256'})!=r['sha256']:raise ValueError('trace integrity')
        previous=r['sha256']
    w=World(task_from_dict(slot['task']),slot['arm']); history=[];memory='';calls=tokens=0;known=True;ids=[];models=[];i=0;reason=None
    assert rows[0]['kind']=='initial' and rows[0]['slot']==slot and rows[0]['state']==json.loads(canonical(w.snapshot()));i=1
    while rows[i]['kind']=='request':
        assert w.outcome=='running' and calls<LIMIT['max_calls'] and tokens<LIMIT['observed_total_token_stop']
        assert rows[i]['body']==body_for(w,w.arm,history,memory,calls,tokens);assert len(canonical(rows[i]['body']).encode())<=LIMIT['max_request_bytes'];calls+=1;i+=1
        if rows[i]['kind']=='transport_error':known=False;reason='transport';i+=1;break
        assert rows[i]['kind']=='response';resp=rows[i]['response'];i+=1
        assert type(resp['input_tokens']) is int and resp['input_tokens']>0 and type(resp['output_tokens']) is int and resp['output_tokens']>=0
        assert resp['status'] in ('completed','incomplete') and (resp['model']==LIMIT['model'] or resp['model'].startswith(LIMIT['model']+'-'))
        assert isinstance(resp['response_id'],str) and resp['response_id'];ids.append(resp['response_id']);models.append(resp['model']);tokens+=resp['input_tokens']+resp['output_tokens']
        if rows[i]['kind']=='discard':
            reason=rows[i]['reason'];assert (reason=='token_budget_after' and tokens>LIMIT['observed_total_token_stop']) or (reason=='time_budget_after' and tokens<=LIMIT['observed_total_token_stop']);i+=1;break
        assert tokens<=LIMIT['observed_total_token_stop']
        parsed=parse_action(resp,w)
        if parsed is None:h={'events':[],'error':'invalid_or_incomplete_response'}
        else:
            acts,memory=parsed;h={'events':apply_batch(w,acts),'error':None}
        history.append(h);assert rows[i]['kind']=='batch' and rows[i]['events']==h['events'] and rows[i]['error']==h['error'] and rows[i]['state']==json.loads(canonical(w.snapshot()));i+=1
    assert i==len(rows)-1 and rows[i]['kind']=='result';reported=rows[i]['row'];reason=reason or reported['reason']
    if w.outcome!='running':assert reason==w.outcome
    elif reason=='call_budget':assert calls>=LIMIT['max_calls']
    elif reason=='token_budget':assert tokens>=LIMIT['observed_total_token_stop']
    elif reason=='request_bytes':assert len(canonical(body_for(w,w.arm,history,memory,calls,tokens)).encode())>LIMIT['max_request_bytes']
    else:assert reason in ('transport','token_budget_after','time_budget','time_budget_after')
    assert reported==row_for(slot,w,history,calls,tokens,known,reason,rows[i]['previous'])
    assert len(set(ids))==len(ids) and len(set(models))<=1
    return reported,ids,models

def screen_rule(rows):
    if len(rows)!=LIMIT['screen_tasks'] or any(r['status'] not in ('PASS','FAIL') for r in rows):return False
    bad=sum(bool(r['invalid_builds'] or r['invalid_release']) for r in rows)
    costly=sum(r['invalid_builds']>=2 for r in rows)
    return bad>=2 and (any(r['status']=='FAIL' for r in rows) or costly>=2)

def audit_run(out,m,split):
    verify_manifest(m);out=Path(out);assert json.loads((out/'manifest.json').read_text())==m
    rows=[];ids=[];models=[];stopped=False
    for slot in m['slots'][split]:
        path=out/(slot['slot']+'.jsonl')
        if not path.exists():stopped=True;rows.append({'slot':slot['slot'],'task_id':slot['task']['id'],'arm':slot['arm'],'status':'NOT_RUN'});continue
        assert not stopped,'non-prefix execution'
        r,i,mo=audit_trace(path,slot);rows.append(r);ids+=i;models+=mo
        if r['status']=='UNCERTAIN':stopped=True
    assert len(set(ids))==len(ids) and len(set(models))<=1
    assert {p.name for p in out.glob('*.jsonl')}=={r['slot']+'.jsonl' for r in rows if r['status']!='NOT_RUN'}
    result={'split':split,'manifest_sha256':m['manifest_sha256'],'audit':'PASS','complete':all(r['status'] in ('PASS','FAIL') for r in rows),'screen_eligible':screen_rule(rows) if split=='screen' else None,'observed_models':sorted(set(models)),'assigned':len(rows),'rows':rows,'efficacy':'UNCERTAIN','calls_started':sum(r.get('calls_started',0) for r in rows),'known_tokens':sum(r.get('known_tokens',0) for r in rows),'complete_usage':all(r.get('complete_usage',True) for r in rows),'time_audit_limit':'time budget is enforced by runner but not independently reconstructed; no latency inference from this audit'}
    if split=='evaluation':
        groups={t['slot'].rsplit('-',1)[0]:{} for t in rows}
        for r in rows:groups[r['task_id']][r['arm']]=r
        result['contrasts']={}
        for hi,lo in [('C','B'),('B','A'),('C','E')]:
            paired=[(g[hi],g[lo]) for g in groups.values() if g[hi]['status'] in ('PASS','FAIL') and g[lo]['status'] in ('PASS','FAIL')]
            result['contrasts'][hi+'-'+lo]={'complete_pairs':len(paired),'hi_only':sum(a['status']=='PASS' and b['status']=='FAIL' for a,b in paired),'lo_only':sum(a['status']=='FAIL' and b['status']=='PASS' for a,b in paired),'both_pass':sum(a['status']==b['status']=='PASS' for a,b in paired),'both_fail':sum(a['status']==b['status']=='FAIL' for a,b in paired),'differences':[{'task_id':a['task_id'],'success':int(a['status']=='PASS')-int(b['status']=='PASS'),'tokens':a['known_tokens']-b['known_tokens'],'invalid_builds':a['invalid_builds']-b['invalid_builds'],'invalid_release':a['invalid_release']-b['invalid_release'],'ticks':a['ticks']-b['ticks'],'calls':a['calls_started']-b['calls_started']} for a,b in paired]}
    return result

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('mode',choices=('prepare','verify','screen','evaluation'));p.add_argument('--output',type=Path,required=True);p.add_argument('--approve-paid-api',action='store_true');p.add_argument('--screen-evidence',type=Path);p.add_argument('--split',choices=('screen','evaluation'),default='screen');a=p.parse_args(argv)
    m=manifest();frozen=json.loads((ROOT/'LIVE_MANIFEST.json').read_text());verify_manifest(frozen)
    if a.mode=='prepare':
        a.output.mkdir(parents=True,exist_ok=False);save(a.output/'manifest.json',m);print('PREPARED; NO API',m['manifest_sha256']);return 0
    if a.mode=='verify':print(canonical(audit_run(a.output,m,a.split)));return 0
    if not a.approve_paid_api:p.error('explicit --approve-paid-api required')
    if a.mode=='evaluation':
        if not a.screen_evidence:p.error('screen evidence required')
        screen=audit_run(a.screen_evidence,m,'screen')
        if not screen['screen_eligible']:p.error('screen stop rule: insufficient discrimination')
    backend=Responses(approved=True)
    if a.mode=='evaluation':backend.observed=screen['observed_models'][0]
    a.output.mkdir(parents=True,exist_ok=False);save(a.output/'manifest.json',m)
    save(a.output/'execution.json',{'state':'RUNNING','split':a.mode,'manifest_sha256':m['manifest_sha256']})
    for slot in m['slots'][a.mode]:
        print('Running',slot['slot'],flush=True);r=trial(slot,backend,a.output/(slot['slot']+'.jsonl'));print(canonical(r),flush=True)
        if r['status']=='UNCERTAIN':break
    result=audit_run(a.output,m,a.mode);save(a.output/'summary.json',result);save(a.output/'execution.json',{'state':'COMPLETED' if result['complete'] else 'STOPPED','split':a.mode,'manifest_sha256':m['manifest_sha256']});print(canonical(result));return 0 if result['complete'] else 1
if __name__=='__main__':raise SystemExit(main())

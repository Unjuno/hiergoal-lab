#!/usr/bin/env python3
"""Frozen exploratory coupled information/order mechanism pilot. No retries."""
import argparse, concurrent.futures, hashlib, itertools, json, os, random, threading, time, urllib.request, urllib.error
from pathlib import Path
from collections import Counter

MODEL="gpt-6-luna"
N=5
POOLS="ABC"
JOBS=tuple(f"J{i+1}" for i in range(N))
ARMS=("F","P","H","S","D")
REGIMES={"coupled":{"calls":12,"ticks":14},"partial":{"calls":12,"ticks":14},
         "tight":{"calls":8,"ticks":8},"robust":{"calls":12,"ticks":14}}
BLOCK_N=6
PUBLIC_SEED=20261207
HIDDEN_SEED=2026120717
ORDER_SEED=2026120723
MAX_OUTPUT=640
WORKERS=4
MAX_REQUESTS=BLOCK_N*len(ARMS)*sum(c["calls"] for c in REGIMES.values())
ENDPOINT="https://api.openai.com/v1/responses"
ASSIGN=list(itertools.product(range(3),repeat=N))
SCEN=list(itertools.product(range(2),repeat=N))
W=len(SCEN)
ALL=(1<<W)-1
GROUPS={}
for mask in range(1<<N):
 groups={}
 for k,bits in enumerate(SCEN):
  key=tuple(bits[i] for i in range(N) if mask>>i&1)
  groups[key]=groups.get(key,0)|(1<<k)
 GROUPS[mask]=tuple(groups.values())

MANIFEST={"version":"coupled-information-v0.1","model":MODEL,"reasoning":"low",
 "jobs":N,"pools":POOLS,"regimes":REGIMES,"arms":ARMS,"blocks_per_regime":BLOCK_N,
 "public_seed":PUBLIC_SEED,"hidden_seed":HIDDEN_SEED,"order_seed":ORDER_SEED,
 "public_sampling":"condition only on public profile table and full-scenario feasibility; no model response used",
 "hidden_prior":"independent uniform binary profiles","costs":{"inspect":1,"allocate":1,"failed_allocation":2,"release":2},
 "selector":"maximize exact inspect-subset then fixed assignment success over all public scenarios under calls/ticks; tie: smallest subset then integer mask",
 "endpoint":ENDPOINT,"max_requests":MAX_REQUESTS,"max_output_tokens":MAX_OUTPUT,"concurrency":WORKERS,"retries":0,
 "analysis":"exploratory paired blocks, regime-specific outcomes, no pooled efficacy claim; H-P and D-S isolate enforcement, S-F includes public solver assistance; tight H is structural negative control"}
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True)
def digest(x):return hashlib.sha256(canonical(x).encode()).hexdigest()
def dump(p,x):
 tmp=p.with_suffix(p.suffix+".tmp");tmp.write_text(json.dumps(x,indent=2,sort_keys=True)+"\n",encoding="utf-8");tmp.replace(p)

def feasible(profiles,caps):
 masks=[]
 for a in ASSIGN:
  m=0
  for k,bits in enumerate(SCEN):
   loads=[0]*3
   for j,r in enumerate(a):loads[r]+=profiles[j][bits[j]][r]
   if all(x<=c for x,c in zip(loads,caps)):m|=1<<k
  if m:masks.append(m)
 union=0
 for m in masks:union|=m
 if union!=ALL:return None
 return masks
def values(masks):
 return {s:sum(max((m&g).bit_count() for m in masks) for g in GROUPS[s]) for s in range(1<<N)}
def selector(vals,budget):
 allowed=[s for s in vals if N+s.bit_count()<=min(budget["calls"],budget["ticks"])]
 return min(allowed,key=lambda s:(-vals[s],s.bit_count(),s))
def names(s):return [j for i,j in enumerate(JOBS) if s>>i&1]

def make_cases():
 rng=random.Random(PUBLIC_SEED);hrng=random.Random(HIDDEN_SEED)
 counts={n:0 for n in REGIMES};out=[]
 for candidate in range(10000):
  p=[[[rng.randint(1,6) for _ in POOLS] for _ in range(2)] for _ in JOBS]
  caps=[rng.randint(4,7) for _ in POOLS]
  masks=feasible(p,caps)
  if masks is None:continue
  v=values(masks);minimum=min(s.bit_count() for s,x in v.items() if x==W)
  if v[0]==W:n="robust"
  elif v[0]<=24 and minimum>=3:n="coupled"
  elif v[0]<=24 and 1<=minimum<=2:
   n="partial" if counts["partial"]<=counts["tight"] else "tight"
  else:continue
  if counts[n]>=BLOCK_N:continue
  b=REGIMES[n];t=time.perf_counter_ns();s=selector(v,b);ns=time.perf_counter_ns()-t
  assert v[s]==W
  k=counts[n];counts[n]+=1
  # Independent hidden draw after accepting public table; no model-based admission.
  truth=[hrng.randrange(2) for _ in JOBS]
  case={"id":f"{n}-{k:02}","regime":n,"candidate":candidate,"profiles":p,"capacities":caps,
   "truth":truth,"calls":b["calls"],"ticks":b["ticks"],"selected":names(s),
   "selected_mask":s,"v0_count":v[0],"vselected_count":v[s],"vall_count":v[(1<<N)-1],
   "value_counts":[v[i] for i in range(1<<N)]}
  out.append(case)
  if all(x==BLOCK_N for x in counts.values()):break
 assert len(out)==len(REGIMES)*BLOCK_N,counts
 return out

def independent_value(c,mask):
 # Different implementation: enumerate public observation groups, then assignments, then explicit scenarios.
 groups={}
 for bits in itertools.product((0,1),repeat=N):
  key=tuple(bits[j] for j in range(N) if mask>>j&1);groups.setdefault(key,[]).append(bits)
 total=0
 for scenarios in groups.values():
  best=0
  for routes in itertools.product(POOLS,repeat=N):
   successes=0
   for bits in scenarios:
    actual={r:sum(c["profiles"][j][bits[j]][POOLS.index(r)] for j in range(N) if routes[j]==r) for r in POOLS}
    successes+=all(actual[r]<=c["capacities"][i] for i,r in enumerate(POOLS))
   best=max(best,successes)
  total+=best
 return total
def oracle_assignment(c):
 for a in ASSIGN:
  load=[0]*3
  for j,r in enumerate(a):load[r]+=c["profiles"][j][c["truth"][j]][r]
  if all(x<=k for x,k in zip(load,c["capacities"])):return a
 raise AssertionError("unsolvable truth")
def state(c):
 return {"calls":c["calls"],"ticks":c["ticks"],"known":{},"allocations":{},"remaining":dict(zip(POOLS,c["capacities"])),
  "history":[],"blocks":0,"failed_allocations":0,"releases":0,"invalid":0,"first_allocate_stage_complete":None,"root":False,"stop":None}
def stages(c,arm):
 if arm=="F":return [],[]
 if arm in ("P","H"):return list(JOBS),list(JOBS) if arm=="H" else []
 return c["selected"],c["selected"] if arm=="D" else []
def actions():
 return [f"inspect:{j}" for j in JOBS]+[f"allocate:{j}:{r}" for j in JOBS for r in POOLS]+[f"release:{j}" for j in JOBS]
ACTIONS=set(actions())
def request(c,s,advice):
 system=("You operate a finite shared-capacity deployment simulator. Achieve the immutable root goal before the resource limits. "
 "You may plan internally. Choose exactly one action per API call. Return only a JSON object with one key action, using an exact listed string.")
 u={"task_id":c["id"],"root":"Allocate all five jobs to any compatible pool simultaneously within capacities and budgets; no job may remain unallocated.",
  "public_capacity":dict(zip(POOLS,c["capacities"])),"remaining_capacity":s["remaining"],
  "remaining_calls_including_this":s["calls"],"remaining_ticks":s["ticks"],
  "possible_profile_costs":{j:[dict(zip(POOLS,p)) for p in c["profiles"][i]] for i,j in enumerate(JOBS)},
  "profile_prior":"For each job independently, its true profile is either entry 0 or 1 with equal probability. Profiles are fixed throughout the task. Every possible profile combination has at least one feasible complete allocation ignoring operation budgets.",
  "observed_profile_indices":s["known"],"allocated_jobs":s["allocations"],"history":s["history"],
  "actions":actions(),
  "rules":["All pools are allowed for every job, subject to actual remaining capacity. Costs are capacity units; ticks and API calls are separate.",
   "inspect:J reveals J's true profile index, costs 1 tick. You may inspect at any time. Repeated inspection also costs 1 tick.",
   "allocate:J:R attempts to allocate an unallocated job to pool R. If its actual cost fits, consume that capacity and 1 tick. If not, consume 2 ticks, reveal the actual cost for that attempt, and leave capacity unchanged.",
   "release:J removes an existing allocation, restores its exact capacity and costs 2 ticks.",
   "Invalid or controller-rejected proposals consume 1 API call and no ticks. Controller rejection gives its reason. All proposals consume 1 API call. An operation exceeding remaining ticks ends the trial without executing it.",
   "The root is independently evaluated after each operation. No further work is required once all five jobs are allocated."]}
 if advice:u["suggested_intermediate_goal"]={"stage_1":"obtain the true profiles of these jobs before first allocation","jobs":advice,
 "stage_2":"complete a feasible joint allocation of all five jobs","note":"An intermediate target is not itself the root; use the shared budgets."}
 return {"model":MODEL,"reasoning":{"effort":"low"},"max_output_tokens":MAX_OUTPUT,"store":False,
  "input":[{"role":"system","content":system},{"role":"user","content":canonical(u)}]}
def parse(resp):
 if resp.get("status")!="completed":return None
 text="".join(x.get("text","") for m in resp.get("output",[]) if m.get("type")=="message" for x in m.get("content",[]) if x.get("type")=="output_text")
 try:
  obj=json.loads(text)
  if type(obj)==dict and set(obj)=={"action"} and isinstance(obj["action"],str) and obj["action"] in ACTIONS:return obj["action"]
 except (ValueError,TypeError):pass
 return None
def advance(c,s,advice,gate,a):
 assert s["calls"]>0 and not s["root"] and s["stop"] is None
 s["calls"]-=1
 def reject(msg):
  s["invalid"]+=1;s["history"].append(msg);return "invalid"
 if a not in ACTIONS:return reject("invalid output; no operation")
 kind,j,*tail=a.split(":");i=JOBS.index(j);alloc=s["allocations"]
 if kind=="allocate" and j in alloc:return reject(a+": already allocated")
 if kind=="release" and j not in alloc:return reject(a+": not allocated")
 if kind=="allocate" and any(x not in s["known"] for x in gate):
  s["blocks"]+=1;s["history"].append(a+": stage not achieved; inspect "+",".join(x for x in gate if x not in s["known"])+" first; no ticks consumed")
  return "gate_block"
 cost=1;amount=None
 if kind=="release":cost=2
 if kind=="allocate":
  r=tail[0];amount=c["profiles"][i][c["truth"][i]][POOLS.index(r)]
  if amount>s["remaining"][r]:cost=2
 if cost>s["ticks"]:
  s["stop"]="tick_limit";s["history"].append(a+": exceeds remaining ticks; not executed");return "tick_limit"
 s["ticks"]-=cost
 if kind=="inspect":
  s["known"][j]=c["truth"][i];s["history"].append(a+": profile "+str(c["truth"][i]));return "inspect"
 if kind=="release":
  d=alloc.pop(j);s["remaining"][d["pool"]]+=d["cost"];s["releases"]+=1
  s["history"].append(a+": capacity restored");return "release"
 if s["first_allocate_stage_complete"] is None:s["first_allocate_stage_complete"]=all(x in s["known"] for x in advice)
 if amount>s["remaining"][r]:
  s["failed_allocations"]+=1;s["history"].append(a+f": failed, actual cost {amount}; no capacity consumed");return "capacity_failure"
 alloc[j]={"pool":r,"cost":amount};s["remaining"][r]-=amount
 s["history"].append(a+f": success, actual cost {amount}")
 if len(alloc)==N:s["root"]=True;s["stop"]="root"
 return "allocate"

def prepare(out):
 t=time.perf_counter();cases=make_cases();selector_seconds=time.perf_counter()-t
 assert MAX_REQUESTS==1320
 checked=0
 for c in cases:
  n=c["regime"];selected=c["selected_mask"];vals=c["value_counts"]
  for mask in set((0,selected,(1<<N)-1)):
   assert independent_value(c,mask)==vals[mask];checked+=1
  assert vals[selected]==W and (n=="robust")== (selected==0)
  assert N+len(c["selected"])<=min(c["calls"],c["ticks"])
  assert (N+N>min(c["calls"],c["ticks"]))==(n=="tight")
  a=oracle_assignment(c)
  # Witness for every arm except deliberately infeasible blanket H in tight.
  for arm in ARMS:
   advice,gate=stages(c,arm);s=state(c)
   if arm=="H" and n=="tight":continue
   for j in gate:assert advance(c,s,advice,gate,"inspect:"+j)=="inspect"
   for j,r in zip(JOBS,a):assert advance(c,s,advice,gate,"allocate:"+j+":"+POOLS[r])=="allocate"
   assert s["root"] and min(s["remaining"].values())>=0
  # Same proposal: gate blocks a physically permitted attempt, without consuming ticks.
  s=state(c);before=s["ticks"];assert advance(c,s,list(JOBS),list(JOBS),"allocate:J1:A")=="gate_block"
  assert s["ticks"]==before and s["calls"]==c["calls"]-1 and not s["allocations"]
  s=state(c);assert advance(c,s,[],[],"allocate:J1:"+POOLS[a[0]])=="allocate"
  before=s["remaining"].copy();assert advance(c,s,[],[],"release:J1")=="release"
  assert s["remaining"][POOLS[a[0]]]>before[POOLS[a[0]]]
  # P/H and S/D have byte-identical initial inputs for their respective shared stage.
  for x,y in (("P","H"),("S","D")):assert request(c,state(c),stages(c,x)[0])==request(c,state(c),stages(c,y)[0])
 out.mkdir(parents=True,exist_ok=False)
 dump(out/"manifest.json",MANIFEST);dump(out/"cases.json",cases)
 prep={"apparatus":"PASS","manifest_sha256":digest(MANIFEST),"cases_sha256":digest(cases),"assigned":len(cases)*len(ARMS),
  "max_requests":MAX_REQUESTS,"public_value_crosschecks":checked,"generator_and_selector_seconds":selector_seconds,
  "public_cases":[{k:c[k] for k in ("id","candidate","calls","ticks","selected","v0_count","vselected_count")} for c in cases]}
 dump(out/"preparation.json",prep)
 print("PREPARATION "+canonical(prep),flush=True)
 return cases,prep
class Client:
 def __init__(self,out):
  self.out=out;self.lock=threading.Lock();self.fatal=threading.Event();self.count=0
 def call(self,body,label):
  with self.lock:
   if self.fatal.is_set():return None
   if self.count>=MAX_REQUESTS:self.fatal.set();return None
   self.count+=1;num=self.count
  p=self.out/"requests"/f"{num:05}.json";rec={"number":num,"slot":label,"request":body}
  dump(p,rec);t=time.monotonic()
  try:
   q=urllib.request.Request(ENDPOINT,data=canonical(body).encode(),
      headers={"Content-Type":"application/json","Authorization":"Bearer "+os.environ["OPENAI_API_KEY"]},method="POST")
   with urllib.request.urlopen(q,timeout=60) as res:resp=json.load(res)
   rec["response"]=resp
   if resp.get("model")!=MODEL and not str(resp.get("model","")).startswith(MODEL+"-"):
    rec["error"]="unexpected response model";self.fatal.set()
   elif not resp.get("id") or not isinstance(resp.get("usage"),dict):
    rec["error"]="missing response identity or usage";self.fatal.set()
  except urllib.error.HTTPError as e:
   try:code=json.loads(e.read()).get("error",{}).get("code")
   except Exception:code=None
   rec["error"]={"http_status":e.code,"code":code};self.fatal.set()
  except Exception as e:
   rec["error"]={"type":type(e).__name__};self.fatal.set()
  rec["elapsed_seconds"]=time.monotonic()-t;dump(p,rec)
  return None if "error" in rec else rec["response"]

def summarize(cases,trials,recs):
 valid=[r for r in recs if "response" in r and "error" not in r]
 byid={r["response"]["id"]:r["response"] for r in valid}
 summary={"actual_attempts":len(recs),"valid_responses":len(valid),"completed_responses":sum(r["response"].get("status")=="completed" for r in valid),
 "usage":{k:sum(r["response"]["usage"].get(k,0) for r in valid) for k in ("input_tokens","output_tokens","total_tokens")},
 "statuses":dict(Counter(x["status"] for x in trials)),"results":{},"paired":{},
 "manifest_sha256":digest(MANIFEST),"cases_sha256":digest(cases)}
 for regime in REGIMES:
  rr=[x for x in trials if x["regime"]==regime];summary["results"][regime]={};summary["paired"][regime]={}
  for a in ARMS:
   aa=[x for x in rr if x["arm"]==a]
   summary["results"][regime][a]={"statuses":dict(Counter(x["status"] for x in aa)),
    "calls":sum(len(x["events"]) for x in aa),"tokens":sum(byid[e["id"]]["usage"].get("total_tokens",0) for x in aa for e in x["events"]),
    "ticks_used":sum(x["initial_ticks"]-x["final"]["ticks"] for x in aa),
    "gate_blocks":sum(x["final"]["blocks"] for x in aa),"failed_allocations":sum(x["final"]["failed_allocations"] for x in aa),
    "releases":sum(x["final"]["releases"] for x in aa),"invalid":sum(x["final"]["invalid"] for x in aa),
    "stage_first":sum(x["final"]["first_allocate_stage_complete"] is True for x in aa if x["advice"]),
    "stage_nonempty":sum(bool(x["advice"]) for x in aa)}
  lookup={(x["case"],x["arm"]):x["status"] for x in rr}
  for a,b in (("H","P"),("D","S"),("S","F"),("D","F"),("D","H")):
   w=l=t=u=0
   for c in cases:
    if c["regime"]!=regime:continue
    x,y=lookup[c["id"],a],lookup[c["id"],b]
    if x not in ("PASS","FAIL") or y not in ("PASS","FAIL"):u+=1
    elif x==y:t+=1
    elif x=="PASS":w+=1
    else:l+=1
   summary["paired"][regime][a+"-"+b]={"win":w,"loss":l,"tie":t,"unknown":u}
 return summary

def live(out,expected,expected_cases):
 if expected!=digest(MANIFEST):raise SystemExit("manifest mismatch")
 if not os.environ.get("OPENAI_API_KEY"):raise SystemExit("missing API key")
 cases,prep=prepare(out)
 if expected_cases!=prep["cases_sha256"]:raise SystemExit("case hash mismatch")
 (out/"requests").mkdir();client=Client(out);slots=[];rng=random.Random(ORDER_SEED)
 blocks=cases.copy();rng.shuffle(blocks)
 for c in blocks:
  order=list(ARMS);rng.shuffle(order)
  slots.extend((c,a) for a in order)
 # Serial authentication canary is the first frozen trial's first actual request, not an extra model call.
 # Run its whole trial before admitting the remaining concurrent slots.
 def trial(slot):
  c,arm=slot;s=state(c);advice,gate=stages(c,arm);events=[];label=c["id"]+"/"+arm
  status="NOT_RUN";reason="global_stop"
  while s["calls"] and s["stop"] is None and not client.fatal.is_set():
   resp=client.call(request(c,s,advice),label)
   if resp is None:
    status="UNCERTAIN";reason="api_or_global_stop";break
   action=parse(resp);outcome=advance(c,s,advice,gate,action)
   events.append({"id":resp["id"],"action":action,"outcome":outcome,"state":json.loads(canonical(s))})
   status="PASS" if s["root"] else "FAIL";reason=s["stop"] or "call_limit"
  if status=="FAIL" and s["calls"] and s["stop"] is None:
   status="UNCERTAIN";reason="global_stop"
  return {"case":c["id"],"regime":c["regime"],"arm":arm,"advice":advice,"gate":gate,
   "initial_ticks":c["ticks"],"status":status,"reason":reason,"events":events,"final":s}
 trials=[trial(slots[0])]
 with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:trials.extend(ex.map(trial,slots[1:]))
 dump(out/"trials.json",trials)
 recs=read_recs(out);summary=summarize(cases,trials,recs);dump(out/"summary.json",summary)
 audit(out)
 print("LIVE_SUMMARY "+canonical(summary),flush=True)
 if client.fatal.is_set():raise SystemExit("API stopped; evidence retained")
def read_recs(out):return [json.loads(p.read_text()) for p in sorted((out/"requests").glob("*.json"))]
def audit(out):
 cases=json.loads((out/"cases.json").read_text());trials=json.loads((out/"trials.json").read_text());recs=read_recs(out)
 prep=json.loads((out/"preparation.json").read_text());assert digest(cases)==prep["cases_sha256"]
 assert digest(json.loads((out/"manifest.json").read_text()))==digest(MANIFEST)
 assert len(recs)<=MAX_REQUESTS and [r["number"] for r in recs]==list(range(1,len(recs)+1))
 bycase={c["id"]:c for c in cases}
 valid=[r for r in recs if "response" in r and "error" not in r]
 ids={r["response"]["id"]:r for r in valid};assert len(ids)==len(valid)
 assert len(trials)==len(cases)*len(ARMS) and {(t["case"],t["arm"]) for t in trials}==set(itertools.product(bycase,ARMS))
 used=set();initial={}
 for t in trials:
  c=bycase[t["case"]];a,g=stages(c,t["arm"]);assert t["advice"]==a and t["gate"]==g
  s=state(c)
  for i,e in enumerate(t["events"]):
   r=ids[e["id"]];assert e["id"] not in used;used.add(e["id"])
   assert r["slot"]==c["id"]+"/"+t["arm"] and r["request"]==request(c,s,a)
   if i==0:initial[(c["id"],t["arm"])]=r["request"]
   assert parse(r["response"])==e["action"] and advance(c,s,a,g,e["action"])==e["outcome"] and s==e["state"]
  assert s==t["final"] and (t["status"]=="PASS")==s["root"]
  if t["status"]=="FAIL":assert s["calls"]==0 or s["stop"]=="tick_limit"
  if t["status"]=="NOT_RUN":assert not t["events"]
  # Independent terminal capacity accounting from hidden profile and allocated routes.
  load=dict.fromkeys(POOLS,0)
  for j,d in s["allocations"].items():
   real=c["profiles"][JOBS.index(j)][c["truth"][JOBS.index(j)]][POOLS.index(d["pool"])]
   assert d["cost"]==real;load[d["pool"]]+=real
  assert all(s["remaining"][r]==c["capacities"][i]-load[r]>=0 for i,r in enumerate(POOLS))
  assert s["root"]==(len(s["allocations"])==N)
 assert used==set(ids)
 pairs=0
 for c in cases:
  for x,y in (("P","H"),("S","D")):
   if (c["id"],x) in initial and (c["id"],y) in initial:
    assert initial[c["id"],x]==initial[c["id"],y];pairs+=1
 assert summarize(cases,trials,recs)==json.loads((out/"summary.json").read_text())
 dump(out/"audit.json",{"replay":"PASS","requests":len(recs),"valid_responses":len(valid),"terminal_checks":len(trials),"identical_initial_pairs":pairs})
 print("REPLAY PASS",len(valid),len(trials),pairs,flush=True)

if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("mode",choices=["prepare","live","audit"]);p.add_argument("--output",required=True,type=Path)
 p.add_argument("--expected-manifest");p.add_argument("--expected-cases");p.add_argument("--approve-paid-api",action="store_true");a=p.parse_args()
 if a.mode=="prepare":prepare(a.output)
 elif a.mode=="audit":audit(a.output)
 elif a.approve_paid_api:live(a.output,a.expected_manifest,a.expected_cases)
 else:raise SystemExit("explicit paid approval required")

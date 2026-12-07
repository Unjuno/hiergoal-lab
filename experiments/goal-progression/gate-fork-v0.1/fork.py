#!/usr/bin/env python3
"""Matched conditional continuation on every distinct first gate-exposed checkpoint.
No outcome-based selection, no retries, original outcomes never changed."""
import argparse, concurrent.futures, copy, hashlib, itertools, json, os, random, sys, zipfile
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"coupled-cap-replication-v0.1"))
import runner as R

ARCHIVE_SHA="eddac8bb3eef8949231a4b5ef9329ae6cfa99a86597009bb0892d607832fbaf4"
ORIGINAL_SOURCE_BLOB="528ee64525674d8fe802dbdb2e4aa781cb963c92"
ARMS=("A","R","Rplus","G")
MAX_REQUESTS=334
SEED=202612071301
MANIFEST={"version":"gate-fork-v0.1","source_run":47721382223,"source_artifact":16018438209,
 "archive_sha256":ARCHIVE_SHA,"original_runner_blob":ORIGINAL_SOURCE_BLOB,
 "selection":"first physically defined allocate proposal with at least one advised inspection missing, from every S and D history; deduplicate exact case/prestate/action; preserve all origin labels; no terminal-outcome or hidden feasibility filtering",
 "arms":{"A":"allow historical proposal; future gate off","R":"reject historical proposal; future gate off",
 "Rplus":"same rejection as R, grant one extra logical request; future gate off","G":"same rejection as R, retain original gate for future proposals"},
 "model":R.MODEL,"reasoning":"low","max_output_tokens":4096,"seed":SEED,"workers":4,
 "max_requests":MAX_REQUESTS,"retries":0,"slots":56,"unique_checkpoints":14,"origin_histories":15,
 "analysis":"conditional descriptive only; A/R differ in executed action and resulting feedback/state; R/Rplus only remaining logical calls; R/G identical next prompt then enforcement differs; no general efficacy test",
 "budget":"all arms count historical prefix and triggering request; Rplus gets one extra logical request for mechanism diagnostic, not a cost-matched treatment; equal physical tick budget"}
def check_source():
 p=Path(R.__file__);b=p.read_bytes()
 assert hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()==ORIGINAL_SOURCE_BLOB
 assert R.MODEL=="gpt-6-luna" and R.MAX_OUTPUT==4096

def load(archive):
 check_source()
 assert hashlib.sha256(archive.read_bytes()).hexdigest()==ARCHIVE_SHA
 with zipfile.ZipFile(archive) as z:
  assert z.testzip() is None
  cases=json.loads(z.read("cases.json"));trials=json.loads(z.read("trials.json"))
  records=[json.loads(z.read(n)) for n in sorted(z.namelist()) if n.startswith("requests/") and n.endswith(".json")]
  old_summary=json.loads(z.read("summary.json"))
 assert len(cases)==64 and len(trials)==192 and len(records)==1416
 assert old_summary["confirmatory"]["decision"]=="FAIL"
 assert all(r["response"]["status"]=="completed" and r["response"]["model"]==R.MODEL for r in records)
 byid={r["response"]["id"]:r for r in records}
 assert len(byid)==1416
 return {c["id"]:c for c in cases},trials,byid

def select(archive):
 cs,ts,byid=load(archive);selected={};used=set();origins=Counter()
 for t in ts:
  if t["arm"] not in ("S","D"):continue
  c=cs[t["case"]];advice,gate=R.stages(c,t["arm"]);s=R.state(c);chosen=False
  for i,e in enumerate(t["events"]):
   r=byid[e["id"]];assert e["id"] not in used;used.add(e["id"])
   assert r["slot"]==c["id"]+"/"+t["arm"] and r["request"]==R.request(c,s,advice)
   a=R.parse(r["response"]);assert a==e["action"]
   eligible=a and a.startswith("allocate:") and a.split(":")[1] not in s["allocations"] and any(j not in s["known"] for j in advice)
   if eligible and not chosen:
    chosen=True;origins[t["arm"]]+=1
    key=R.digest({"case":c["id"],"state":s,"action":a})
    if key not in selected:selected[key]={"key":key,"case":c,"before":copy.deepcopy(s),"action":a,"origins":[]}
    selected[key]["origins"].append({"arm":t["arm"],"event_index":i,"response_id":e["id"],"old_outcome":e["outcome"],"old_status":t["status"]})
    assert t["arm"]!="D" or e["outcome"]=="gate_block"
   assert R.advance(c,s,advice,gate,a)==e["outcome"] and s==e["state"]
  assert s==t["final"]
 assert origins=={"D":8,"S":7} and len(selected)==14
 out=sorted(selected.values(),key=lambda x:x["key"])
 for i,x in enumerate(out):
  x["id"]=f"fork-{i:02d}";x["origins"].sort(key=lambda a:a["arm"])
 assert len({x["case"]["id"] for x in out})==13
 assert sum(4*(x["before"]["calls"]-1)+1 for x in out)==MAX_REQUESTS
 return out

def start(x,arm):
 c=x["case"];s=copy.deepcopy(x["before"]);advice=c["selected"]
 first_gate=[] if arm=="A" else advice
 outcome=R.advance(c,s,advice,first_gate,x["action"])
 if arm!="A":assert outcome=="gate_block"
 if arm=="Rplus":s["calls"]+=1
 return s,outcome,advice if arm=="G" else []

def oracle(c,s,gate):
 # Complete-information reachability, not an LLM policy. Enumerate every final assignment.
 # Any feasible final assignment requires releasing all mismatched current jobs,
 # assigning all missing/mismatched jobs; release before assignment attains these bounds.
 # With continuing inspection gate, all missing stage inspections are also necessary.
 if s["stop"]=="tick_limit":return {"reachable":False,"min_calls":None,"min_ticks":None,"preserving_assignments":0}
 if s["root"]:return {"reachable":True,"min_calls":0,"min_ticks":0,"preserving_assignments":1}
 n=R.N-len(s["allocations"]);k=sum(j not in s["known"] for j in gate)
 best=R.N+1;preserving=0
 for routes in itertools.product(R.POOLS,repeat=R.N):
  loads={r:0 for r in R.POOLS}
  for i,r in enumerate(routes):loads[r]+=c["profiles"][i][c["truth"][i]][R.POOLS.index(r)]
  if any(loads[r]>c["capacities"][i] for i,r in enumerate(R.POOLS)):continue
  changes=sum(routes[R.JOBS.index(j)]!=d["pool"] for j,d in s["allocations"].items())
  preserving+=changes==0;best=min(best,changes)
 assert best<=R.N
 mc=n+2*best+k;mt=n+3*best+k
 return {"reachable":mc<=s["calls"] and mt<=s["ticks"],"min_calls":mc,"min_ticks":mt,"preserving_assignments":preserving}
def prepare(archive,out):
 forks=select(archive);oracle_rows=[]
 for x in forks:
  rows={}
  for a in ARMS:
   s,o,g=start(x,a);c=x["case"]
   rows[a]={"first_outcome":o,"remaining_calls":s["calls"],"remaining_ticks":s["ticks"],**oracle(c,s,g)}
  assert rows["A"]["first_outcome"]=="allocate" and rows["A"]["reachable"]
  # R and G give identical immediate history, physical state and prompt.
  r,_,_=start(x,"R");g,_,_=start(x,"G");rp,_,_=start(x,"Rplus")
  assert r==g and r["calls"]+1==rp["calls"]
  q=copy.deepcopy(rp);q["calls"]-=1;assert q==r
  assert R.request(x["case"],r,x["case"]["selected"])==R.request(x["case"],g,x["case"]["selected"])
  oracle_rows.append({"fork":x["id"],"case":x["case"]["id"],"origins":x["origins"],"action":x["action"],"arms":rows})
 assert sum(not x["arms"]["R"]["reachable"] for x in oracle_rows)==1
 assert all(x["arms"]["Rplus"]["reachable"] for x in oracle_rows)
 out.mkdir(parents=True,exist_ok=False)
 R.dump(out/"manifest.json",MANIFEST);R.dump(out/"forks.json",forks);R.dump(out/"oracle.json",oracle_rows)
 prep={"apparatus":"PASS","manifest_sha256":R.digest(MANIFEST),"forks_sha256":R.digest(forks),
  "oracle_sha256":R.digest(oracle_rows),"assigned":56,"checkpoints":14,"origins":15,"unique_tasks":13,
  "max_requests":MAX_REQUESTS,"oracle_reachable":{a:sum(x["arms"][a]["reachable"] for x in oracle_rows) for a in ARMS},
  "first_allow_fits":sum(x["arms"]["A"]["first_outcome"]=="allocate" for x in oracle_rows)}
 R.dump(out/"preparation.json",prep);print("FORK_PREPARATION "+R.canonical(prep),flush=True)
 return forks,prep

def summarize(forks,trials,recs):
 valid=[r for r in recs if "response" in r and "error" not in r]
 byid={r["response"]["id"]:r["response"] for r in valid}
 out={"attempts":len(recs),"valid_responses":len(valid),"completed_responses":sum(r["response"]["status"]=="completed" for r in valid),
 "usage":{k:sum(r["response"]["usage"].get(k,0) for r in valid) for k in ("input_tokens","output_tokens","total_tokens")},
 "statuses":dict(Counter(t["status"] for t in trials)),"arms":{},"paired":{},"forks_sha256":R.digest(forks),
 "manifest_sha256":R.digest(MANIFEST)}
 for a in ARMS:
  aa=[t for t in trials if t["arm"]==a]
  out["arms"][a]={"statuses":dict(Counter(t["status"] for t in aa)),
   "new_calls":sum(len(t["events"]) for t in aa),
   "new_tokens":sum(byid[e["id"]]["usage"]["total_tokens"] for t in aa for e in t["events"]),
   "later_blocks":sum(t["final"]["blocks"]-t["start"]["blocks"] for t in aa),
   "new_ticks":sum(t["start"]["ticks"]-t["final"]["ticks"] for t in aa),
   "invalid":sum(t["final"]["invalid"]-t["start"]["invalid"] for t in aa),
   "oracle_unreachable_at_start":sum(not t["oracle"]["reachable"] for t in aa)}
 lookup={(t["fork"],t["arm"]):t["status"] for t in trials}
 for name,ids in (("all",[x["id"] for x in forks]),("D_origin",[x["id"] for x in forks if any(y["arm"]=="D" for y in x["origins"])]),("S_origin",[x["id"] for x in forks if any(y["arm"]=="S" for y in x["origins"])])):
  out["paired"][name]={}
  for a,b in (("A","R"),("Rplus","R"),("R","G"),("A","G")):
   w=l=t=u=0
   for i in ids:
    x,y=lookup[i,a],lookup[i,b]
    if x not in ("PASS","FAIL") or y not in ("PASS","FAIL"):u+=1
    elif x==y:t+=1
    elif x=="PASS":w+=1
    else:l+=1
   out["paired"][name][a+"-"+b]={"win":w,"loss":l,"tie":t,"unknown":u}
 out["qualification"]="Conditional on historical gate exposure; 14 checkpoints from 13 tasks, not independent population sample. A/R one intervention plus feedback, Rplus/R request allowance, R/G ongoing gate. Origin subsets overlap by one."
 return out

def live(archive,out,expected):
 if not os.environ.get("OPENAI_API_KEY"):raise SystemExit("missing API key")
 forks,prep=prepare(archive,out);assert prep["forks_sha256"]==expected
 (out/"requests").mkdir();client=R.Client(out,limit=MAX_REQUESTS);slots=[]
 rng=random.Random(SEED);order=forks.copy();rng.shuffle(order)
 for x in order:
  arms=list(ARMS);rng.shuffle(arms);slots.extend((x,a) for a in arms)
 def trial(slot):
  x,a=slot;c=x["case"];s,first,g=start(x,a);initial=copy.deepcopy(s);events=[]
  status="NOT_RUN";reason="global_stop"
  if s["root"]:status="PASS";reason="root"
  elif s["stop"] or not s["calls"]:status="FAIL";reason=s["stop"] or "call_limit"
  while s["calls"] and s["stop"] is None and not client.fatal.is_set():
   resp=client.call(R.request(c,s,c["selected"]),x["id"]+"/"+a)
   if resp is None:status="UNCERTAIN";reason="api_or_global_stop";break
   action=R.parse(resp);outcome=R.advance(c,s,c["selected"],g,action)
   events.append({"id":resp["id"],"action":action,"outcome":outcome,"state":copy.deepcopy(s)})
   status="PASS" if s["root"] else "FAIL";reason=s["stop"] or "call_limit"
  if status=="FAIL" and s["calls"] and s["stop"] is None:status="UNCERTAIN";reason="global_stop"
  return {"fork":x["id"],"case":c["id"],"arm":a,"first_outcome":first,"gate":g,"start":initial,
   "oracle":oracle(c,initial,g),"status":status,"reason":reason,"events":events,"final":s}
 # First frozen slot serves as serial API canary, no extra call.
 trials=[trial(slots[0])]
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:trials.extend(ex.map(trial,slots[1:]))
 R.dump(out/"trials.json",trials);recs=R.read_recs(out)
 summary=summarize(forks,trials,recs);R.dump(out/"summary.json",summary)
 audit(out)
 print("FORK_LIVE_SUMMARY "+R.canonical(summary),flush=True)
 if client.fatal.is_set():raise SystemExit("API stopped; all slots retained")

def audit(out):
 check_source();forks=json.loads((out/"forks.json").read_text());trials=json.loads((out/"trials.json").read_text())
 prep=json.loads((out/"preparation.json").read_text());assert prep["forks_sha256"]==R.digest(forks)
 assert R.digest(json.loads((out/"manifest.json").read_text()))==R.digest(MANIFEST)
 recs=R.read_recs(out);assert len(recs)<=MAX_REQUESTS
 valid=[r for r in recs if "response" in r and "error" not in r];ids={r["response"]["id"]:r for r in valid}
 assert len(ids)==len(valid)
 assert len(trials)==56
 byfork={x["id"]:x for x in forks}
 assert {(t["fork"],t["arm"]) for t in trials}==set(itertools.product(byfork,ARMS))
 used=set();prompts={};oracle_rows=[]
 for t in trials:
  x=byfork[t["fork"]];c=x["case"];a=t["arm"];s,o,g=start(x,a)
  assert (s,o,g)==(t["start"],t["first_outcome"],t["gate"]) and oracle(c,s,g)==t["oracle"]
  for i,e in enumerate(t["events"]):
   assert e["id"] not in used;used.add(e["id"]);r=ids[e["id"]]
   assert r["slot"]==x["id"]+"/"+a and r["request"]==R.request(c,s,c["selected"])
   if i==0:prompts[(x["id"],a)]=r["request"]
   assert R.parse(r["response"])==e["action"] and R.advance(c,s,c["selected"],g,e["action"])==e["outcome"] and s==e["state"]
  assert s==t["final"] and (t["status"]=="PASS")==s["root"]
  if t["status"]=="FAIL":assert not s["calls"] or s["stop"]=="tick_limit"
  if t["status"]=="NOT_RUN":assert not t["events"]
  load={r:0 for r in R.POOLS}
  for j,d in s["allocations"].items():
   v=c["profiles"][R.JOBS.index(j)][c["truth"][R.JOBS.index(j)]][R.POOLS.index(d["pool"])]
   assert v==d["cost"];load[d["pool"]]+=v
  assert all(s["remaining"][r]==c["capacities"][i]-load[r]>=0 for i,r in enumerate(R.POOLS))
  assert s["root"]==(len(s["allocations"])==R.N)
 assert used==set(ids)
 pairs=0
 for x in forks:
  i=x["id"]
  if (i,"R") in prompts and (i,"G") in prompts:
   assert prompts[(i,"R")]==prompts[(i,"G")];pairs+=1
 assert summarize(forks,trials,recs)==json.loads((out/"summary.json").read_text())
 R.dump(out/"audit.json",{"status":"PASS","responses":len(valid),"trials":len(trials),"identical_R_G_initial_pairs":pairs})
 print("FORK_REPLAY_PASS",len(valid),len(trials),pairs,flush=True)
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("mode",choices=["prepare","live","audit"]);p.add_argument("--archive",type=Path);p.add_argument("--output",type=Path,required=True);p.add_argument("--expected-forks");p.add_argument("--approve-paid-api",action="store_true");a=p.parse_args()
 if a.mode=="prepare":prepare(a.archive,a.output)
 elif a.mode=="audit":audit(a.output)
 elif a.approve_paid_api:live(a.archive,a.output,a.expected_forks)
 else:raise SystemExit("explicit paid approval required")

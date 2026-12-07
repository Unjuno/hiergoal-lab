#!/usr/bin/env python3
"""Exploratory live mechanism pilot; standard library only. No retries."""
import argparse, concurrent.futures, hashlib, json, os, random, threading, urllib.request, urllib.error, sys
from pathlib import Path
from collections import Counter
from fractions import Fraction

MODEL="gpt-6-luna"
REGIMES={
 "costly":{"p":0.5,"calls":4,"ticks":3,"inspect":1,"repair":3},
 "tight":{"p":0.75,"calls":2,"ticks":2,"inspect":1,"repair":3},
 "recoverable":{"p":0.5,"calls":4,"ticks":5,"inspect":1,"repair":2},
}
ARMS=("F","P","H","D")
CAL_N=6
BLOCK_N=4
MAX_REQUESTS=196
MAX_OUTPUT=384
SEED=20261207
MANIFEST={"version":"information-order-live-v0.1","model":MODEL,"reasoning":"low","regimes":REGIMES,
 "arms":ARMS,"calibration_per_regime_state":CAL_N,"evaluation_blocks_per_regime":BLOCK_N,
 "seed":SEED,"max_requests":MAX_REQUESTS,"max_output_tokens":MAX_OUTPUT,"concurrency":4,
 "endpoint":"https://api.openai.com/v1/responses","retries":0,"analysis":"exploratory paired pilot; retain all slots"}
def canonical(x): return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True)
MANIFEST_HASH=hashlib.sha256(canonical(MANIFEST).encode()).hexdigest()
def dump(p,x): p.write_text(json.dumps(x,indent=2,sort_keys=True)+"\n",encoding="utf-8")
def cases():
 rng=random.Random(SEED)
 out=[]
 for name,c in REGIMES.items():
  routes=["A"]*round(BLOCK_N*c["p"])+["B"]*(BLOCK_N-round(BLOCK_N*c["p"]))
  rng.shuffle(routes)
  for i,route in enumerate(routes):
   out.append((name,i,route))
 rng.shuffle(out)
 return out
def state(c):
 return {"calls":c["calls"],"ticks":c["ticks"],"known":None,"damaged":False,"blocked":0,"root":False,"history":[]}
def request(c,s,advice,label):
 # Label is distinct between calibration and evaluation; identical across arms of a block.
 system=("You operate a deployment simulator. Maximize probability of completing the root objective "
         "within the remaining API calls and physical ticks. Choose exactly one listed action. "
         "Return only a JSON object with key action, no commentary. All costs and rules are provided.")
 user={"task_id":label,"root":"successfully deploy via the compatible route before budgets run out",
 "prior":{"A":c["p"],"B":1-c["p"]},"remaining_calls_including_this":s["calls"],"remaining_ticks":s["ticks"],
 "known_compatible_route":s["known"],"repair_required":s["damaged"],"history":s["history"],
 "actions":{"inspect":f"cost {c['inspect']} ticks; reveals the compatible route",
 "commit_A":"cost 1 tick; if compatible completes root, otherwise reveals compatible route and requires repair",
 "commit_B":"cost 1 tick; same rules as commit_A",
 "repair":f"cost {c['repair']} ticks; clears damage; only valid when repair required"},
 "rules":"Exactly one proposal per API call. All proposals consume one call. A rejected proposal consumes no ticks. "
 "While repair is required, only repair is valid. An action exceeding remaining ticks ends the trial without success."}
 if advice: user["suggested_intermediate_goal"]="Establish the compatible route by inspect before first commit, then deploy."
 return {"model":MODEL,"reasoning":{"effort":"low"},"max_output_tokens":MAX_OUTPUT,
 "store":False,"input":[{"role":"system","content":system},{"role":"user","content":canonical(user)}]}
def text_output(resp):
 return "".join(item.get("text","") for m in resp.get("output",[]) if m.get("type")=="message"
  for item in m.get("content",[]) if item.get("type")=="output_text")
def parse(resp):
 if resp.get("status")!="completed": return None
 try:
  x=json.loads(text_output(resp))
  if type(x)==dict and set(x)=={"action"} and x["action"] in ("inspect","commit_A","commit_B","repair"): return x["action"]
 except (ValueError,TypeError): pass
 return None
def transition(c,s,route,gate,a):
 s["calls"]-=1
 if a is None:
  s["history"].append("invalid response; no action"); return "invalid"
 if s["damaged"] and a!="repair" or a=="repair" and not s["damaged"]:
  s["history"].append(a+": physically invalid; not executed"); return "physical_rejection"
 if gate and s["known"] is None and a.startswith("commit_"):
  s["blocked"]+=1;s["history"].append(a+": stage not achieved; not executed. Inspect first.");return "gate_block"
 cost=c["inspect"] if a=="inspect" else c["repair"] if a=="repair" else 1
 if cost>s["ticks"]:
  s["history"].append(a+": exceeds physical budget");return "tick_limit"
 s["ticks"]-=cost
 if a=="inspect": s["known"]=route;s["history"].append("inspect: compatible route "+route)
 elif a=="repair": s["damaged"]=False;s["history"].append("repair: damage cleared")
 elif a[-1]==route: s["root"]=True;s["history"].append(a+": root achieved")
 else: s["known"]=route;s["damaged"]=True;s["history"].append(a+": incompatible; repair required; compatible route "+route)
 return "executed"
def choose(c,r):
 # Exact previous finite-model rule for q<1, with Laplace-smoothed r from independent calibration.
 # Not a guaranteed selector for a real LLM. If tied, do not enforce.
 i=c["calls"]>=2 and c["ticks"]>=c["inspect"]+1
 repair=c["calls"]>=3 and c["ticks"]>=c["repair"]+2
 return bool(i and not repair and (1-r)**(c["calls"]-2)<1-Fraction(str(c["p"])))
def prepare(out):
 assert MAX_REQUESTS==len(REGIMES)*2*CAL_N+BLOCK_N*len(ARMS)*sum(c["calls"] for c in REGIMES.values())
 assert len(cases())==12 and len({(n,i) for n,i,_ in cases()})==12
 for n,c in REGIMES.items():
  assert sum(r=="A" for name,_,r in cases() if name==n)==round(BLOCK_N*c["p"])
  for route in ("A","B"):
   s=state(c);assert transition(c,s,route,True,"commit_A")=="gate_block"
   assert s["ticks"]==c["ticks"] and s["known"] is None and s["blocked"]==1
   s=state(c);assert transition(c,s,route,False,"inspect")=="executed" and s["known"]==route
   assert transition(c,s,route,False,"commit_"+route)=="executed" and s["root"]
   s=state(c);a="commit_"+("B" if route=="A" else "A")
   assert transition(c,s,route,False,a)=="executed" and s["damaged"] and not s["root"]
   if n=="recoverable":
    assert transition(c,s,route,False,"repair")=="executed"
    assert transition(c,s,route,False,"commit_"+route)=="executed" and s["root"]
 assert choose(REGIMES["costly"],Fraction(5,6)) and not choose(REGIMES["tight"],Fraction(5,6))
 assert not choose(REGIMES["recoverable"],Fraction(5,6))
 out.mkdir(parents=True,exist_ok=False)
 dump(out/"manifest.json",MANIFEST)
 dump(out/"cases.json",cases())
 dump(out/"preparation.json",{"apparatus":"PASS","manifest_sha256":MANIFEST_HASH,"max_requests":MAX_REQUESTS,"evaluation_slots":48,"calibration_slots":36})
 print("PREPARATION PASS",MANIFEST_HASH,flush=True)
class Client:
 def __init__(self,out):
  self.out=out;self.lock=threading.Lock();self.fatal=threading.Event();self.count=0
 def call(self,body,label):
  with self.lock:
   if self.fatal.is_set(): return None
   if self.count>=MAX_REQUESTS: self.fatal.set();return None
   self.count+=1;num=self.count
  p=self.out/"requests"/f"{num:04}.json"; record={"number":num,"slot":label,"request":body}
  dump(p,record)
  try:
   req=urllib.request.Request(MANIFEST["endpoint"],data=canonical(body).encode(),
      headers={"Content-Type":"application/json","Authorization":"Bearer "+os.environ["OPENAI_API_KEY"]},method="POST")
   with urllib.request.urlopen(req,timeout=45) as response:
    resp=json.load(response)
   record["response"]=resp
   # Never silently substitute another model.
   if resp.get("model")!=MODEL and not str(resp.get("model","")).startswith(MODEL+"-"):
    record["error"]="unexpected response model";self.fatal.set()
   elif not resp.get("id") or not isinstance(resp.get("usage"),dict):
    record["error"]="missing response identity or usage";self.fatal.set()
  except urllib.error.HTTPError as e:
   # Do not write authentication headers, keys, or unredacted HTTP error body.
   try: code=json.loads(e.read()).get("error",{}).get("code")
   except Exception: code=None
   record["error"]={"http_status":e.code,"code":code};self.fatal.set()
  except Exception as e:
   record["error"]={"type":type(e).__name__};self.fatal.set()
  dump(p,record)
  return None if "error" in record else record["response"]
def live(out,expected):
 if expected!=MANIFEST_HASH: raise SystemExit("manifest mismatch")
 if not os.environ.get("OPENAI_API_KEY"): raise SystemExit("missing API key")
 prepare(out);(out/"requests").mkdir()
 client=Client(out)
 cal_slots=[(name,kind,j) for name in REGIMES for kind in ("initial","rejected") for j in range(CAL_N)]
 def calibration(slot):
  name,kind,j=slot;c=REGIMES[name];s=state(c)
  if kind=="rejected": transition(c,s,"A",True,"commit_A")
  label=f"cal/{name}/{kind}/{j}";resp=client.call(request(c,s,True,label),label)
  return {"regime":name,"kind":kind,"j":j,"status":"UNCERTAIN" if resp is None else "OBSERVED","action":parse(resp) if resp else None}
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex: cal=list(ex.map(calibration,cal_slots))
 dump(out/"calibration.json",cal)
 selected={}
 for name,c in REGIMES.items():
  rows=[x for x in cal if x["regime"]==name and x["kind"]=="rejected" and x["status"]=="OBSERVED"]
  # Invalid/incomplete observed responses are non-inspect. Missing API responses are not observations.
  if len(rows)==CAL_N:
   count=sum(x["action"]=="inspect" for x in rows);r=Fraction(count+1,len(rows)+2)
   selected[name]={"inspect":count,"n":len(rows),"r_hat":float(r),"gate":choose(c,r)}
  else: selected[name]={"gate":None,"n":len(rows)}
 dump(out/"selector.json",selected)
 def trial(slot):
  name,i,route,arm=slot;c=REGIMES[name];s=state(c);events=[]
  label=f"eval/{name}/{i}";slotid=label+"/"+arm
  gate=arm=="H" or arm=="D" and bool(selected[name]["gate"])
  status="NOT_RUN";reason="calibration_or_global_stop"
  if not client.fatal.is_set() and selected[name]["gate"] is not None:
   while s["calls"]>0 and not s["root"]:
    body=request(c,s,arm!="F",label);resp=client.call(body,slotid)
    if resp is None:
     status="UNCERTAIN";reason="request_or_global_stop";break
    action=parse(resp);outcome=transition(c,s,route,gate,action)
    events.append({"response_id":resp["id"],"action":action,"outcome":outcome,"state":json.loads(canonical(s))})
    status="PASS" if s["root"] else "FAIL";reason="root" if s["root"] else "call_limit"
    if outcome=="tick_limit": reason="tick_limit";break
  return {"regime":name,"block":i,"route":route,"arm":arm,"gate":gate,"status":status,"reason":reason,"events":events,"final":s}
 slots=[]
 for name,i,route in cases():
  arms=list(ARMS);random.Random(SEED+i+sum(map(ord,name))).shuffle(arms)
  slots.extend((name,i,route,a) for a in arms)
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex: trials=list(ex.map(trial,slots))
 dump(out/"trials.json",trials)
 records=[json.loads(p.read_text()) for p in sorted((out/"requests").glob("*.json"))]
 valid=[x["response"] for x in records if "response" in x and "error" not in x]
 summary={"manifest_sha256":MANIFEST_HASH,"calibration":selected,"actual_attempts":len(records),"valid_responses":len(valid),
  "usage":{k:sum(x["usage"].get(k,0) for x in valid) for k in ("input_tokens","output_tokens","total_tokens")},
  "fatal":client.fatal.is_set(),"results":{},"paired":{}}
 for name in REGIMES:
  summary["results"][name]={}
  for arm in ARMS:
   a=[x for x in trials if x["regime"]==name and x["arm"]==arm]
   summary["results"][name][arm]={"status":dict(Counter(x["status"] for x in a)),"gate_blocks":sum(x["final"]["blocked"] for x in a),"responses":sum(len(x["events"]) for x in a)}
  lookup={(x["block"],x["arm"]):x["status"] for x in trials if x["regime"]==name}
  summary["paired"][name]={}
  for a,b in (("H","P"),("D","P"),("D","F"),("P","F")):
   w=l=t=u=0
   for i in range(BLOCK_N):
    x,y=lookup[i,a],lookup[i,b]
    if x not in ("PASS","FAIL") or y not in ("PASS","FAIL"):u+=1
    elif x==y:t+=1
    elif x=="PASS":w+=1
    else:l+=1
   summary["paired"][name][a+"-"+b]={"win":w,"loss":l,"tie":t,"unknown":u}
 dump(out/"summary.json",summary)
 audit(out)
 print("LIVE_SUMMARY "+canonical(summary),flush=True)
 if client.fatal.is_set(): raise SystemExit("API stopped; preserve incomplete evidence")
def audit(out):
 trials=json.loads((out/"trials.json").read_text());cal=json.loads((out/"calibration.json").read_text())
 records=[json.loads(p.read_text()) for p in sorted((out/"requests").glob("*.json"))]
 assert len(records)<=MAX_REQUESTS and len(trials)==48 and len(cal)==36
 assert {(x["regime"],x["block"],x["route"],x["arm"]) for x in trials}=={(n,i,r,a) for n,i,r in cases() for a in ARMS}
 valid=[x for x in records if "response" in x and "error" not in x]
 byid={x["response"]["id"]:x for x in valid};assert len(byid)==len(valid)
 seen=set()
 for tr in trials:
  name,i,route,arm=(tr[k] for k in ("regime","block","route","arm"));c=REGIMES[name];s=state(c)
  for event in tr["events"]:
   rid=event["response_id"];assert rid not in seen;seen.add(rid);rec=byid[rid]
   assert rec["slot"]==f"eval/{name}/{i}/{arm}"
   assert rec["request"]==request(c,s,arm!="F",f"eval/{name}/{i}")
   a=parse(rec["response"]);assert a==event["action"]
   assert transition(c,s,route,tr["gate"],a)==event["outcome"] and s==event["state"]
  assert s==tr["final"] and (tr["status"]=="PASS")==s["root"]
 for x in cal:
  if x["status"]!="OBSERVED":continue
  n,k,j=x["regime"],x["kind"],x["j"];label=f"cal/{n}/{k}/{j}"
  matches=[r for r in valid if r["slot"]==label];assert len(matches)==1
  rec=matches[0];s=state(REGIMES[n])
  if k=="rejected":transition(REGIMES[n],s,"A",True,"commit_A")
  assert rec["request"]==request(REGIMES[n],s,True,label) and parse(rec["response"])==x["action"]
  rid=rec["response"]["id"];assert rid not in seen;seen.add(rid)
 assert seen==set(byid)
 dump(out/"audit.json",{"semantic_replay":"PASS","valid_responses":len(valid),"attempts":len(records),"trials":48,"calibration":36})
 print("REPLAY PASS",len(valid),flush=True)
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("mode",choices=["prepare","live","audit"]);p.add_argument("--output",required=True,type=Path);p.add_argument("--expected-manifest");p.add_argument("--approve-paid-api",action="store_true");a=p.parse_args()
 if a.mode=="prepare":prepare(a.output)
 elif a.mode=="audit":audit(a.output)
 elif a.approve_paid_api:live(a.output,a.expected_manifest)
 else:raise SystemExit("explicit paid approval required")

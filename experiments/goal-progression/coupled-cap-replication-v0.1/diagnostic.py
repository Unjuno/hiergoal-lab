#!/usr/bin/env python3
"""Paired cap-only response diagnostic on frozen old inputs; never replace old outcomes."""
import argparse, concurrent.futures, copy, hashlib, json, os, random, zipfile
from collections import Counter
from pathlib import Path
import runner as R

CAPS=(640,4096)
N_OLD_INCOMPLETE=96
N_CONTROLS=24
MAX_REQUESTS=240
SEED=202612071109
def load_inputs(archive):
 assert hashlib.sha256(archive.read_bytes()).hexdigest()==R.OLD_ZIP_SHA
 with zipfile.ZipFile(archive) as z:
  assert z.testzip() is None
  records=[json.loads(z.read(n)) for n in sorted(z.namelist()) if n.startswith("requests/") and n.endswith(".json")]
  old_cases=json.loads(z.read("cases.json"))
 assert len(records)==1188 and len({r["response"]["id"] for r in records})==1188
 assert all(r["response"]["model"]==R.MODEL for r in records)
 bad=[r for r in records if r["response"]["status"]=="incomplete"]
 assert len(bad)==N_OLD_INCOMPLETE
 assert all(r["response"]["incomplete_details"]["reason"]=="max_output_tokens" for r in bad)
 good=[r for r in records if r["slot"].startswith("tight-") and r["response"]["status"]=="completed" and R.parse(r["response"]) is not None]
 rng=random.Random(SEED);rng.shuffle(good)
 selected=bad+good[:N_CONTROLS];rng.shuffle(selected)
 slots=[]
 for r in selected:
  body=r["request"]
  assert body["model"]==R.MODEL and body["max_output_tokens"]==640
  caps=list(CAPS);rng.shuffle(caps)
  slots.append({"old_number":r["number"],"old_slot":r["slot"],"old_status":r["response"]["status"],
    "old_response_id":r["response"]["id"],"request":body,"cap_order":caps})
 assert len(slots)==120 and len({r["old_number"] for r in slots})==120
 return slots,old_cases

def prepare(archive,new_cases,out):
 slots,old_cases=load_inputs(archive)
 old={R.canonical([c["profiles"],c["capacities"]]) for c in old_cases}
 new={R.canonical([c["profiles"],c["capacities"]]) for c in json.loads(new_cases.read_text())}
 assert len(old)==24 and len(new)==64 and not old&new
 out.mkdir(parents=True,exist_ok=False)
 R.dump(out/"slots.json",slots)
 prep={"status":"PASS","source_sha256":R.OLD_ZIP_SHA,"slots_sha256":R.digest(slots),
  "pairs":120,"old_incomplete":96,"old_completed_controls":24,"max_requests":MAX_REQUESTS,
  "old_new_public_table_overlap":0}
 R.dump(out/"preparation.json",prep)
 print("DIAGNOSTIC_PREPARATION "+R.canonical(prep),flush=True)
 return slots,prep

def body_for(slot,cap):
 b=copy.deepcopy(slot["request"]);b["max_output_tokens"]=cap;return b
def label_for(slot,cap):return f'old-{slot["old_number"]:05d}/cap-{cap}'
def summarize(slots,recs):
 by={r["slot"]:r for r in recs};assert len(by)==len(recs)
 planned={label_for(s,c):(s,c) for s in slots for c in CAPS}
 assert set(by)<=set(planned) and len(by)<=MAX_REQUESTS
 ids=set()
 for lab,r in by.items():
  s,c=planned[lab];assert r["request"]==body_for(s,c)
  if "response" in r and "error" not in r:
   resp=r["response"];assert resp["id"] not in ids;ids.add(resp["id"])
 def get(s,c):
  r=by.get(label_for(s,c),{});return r.get("response") if "error" not in r else None
 def isvalid(resp):return resp is not None and R.parse(resp) is not None
 result={"pairs":len(slots),"attempts":len(recs),"valid_responses":len(ids),"by_stratum":{}}
 for name,ss in (("all",slots),("old_incomplete",[s for s in slots if s["old_status"]=="incomplete"]),("old_completed",[s for s in slots if s["old_status"]=="completed"])):
  group={"pairs":len(ss),"caps":{},"paired":{"high_win":0,"high_loss":0,"tie":0,"unknown":0}}
  for cap in CAPS:
   responses=[get(s,cap) for s in ss];present=[r for r in responses if r is not None]
   group["caps"][str(cap)]={"responses":len(present),"valid_action":sum(isvalid(r) for r in present),
     "statuses":dict(Counter(r["status"] for r in present)),
     "incomplete_reasons":dict(Counter((r.get("incomplete_details") or {}).get("reason","unknown") for r in present if r["status"]!="completed")),
     "usage":{k:sum(r["usage"].get(k,0) for r in present) for k in ("input_tokens","output_tokens","total_tokens")}}
  for s in ss:
   low,high=(get(s,c) for c in CAPS)
   if low is None or high is None:k="unknown"
   elif isvalid(high) and not isvalid(low):k="high_win"
   elif isvalid(low) and not isvalid(high):k="high_loss"
   else:k="tie"
   group["paired"][k]+=1
  result["by_stratum"][name]=group
 high=result["by_stratum"]["all"]["caps"]["4096"]
 result["quality_gate"]=len(ids)==MAX_REQUESTS and high["valid_action"]>=114
 result["qualification"]="Selected on old response status; fresh paired calls with randomized cap order. Cap effect on valid proposals, not old trajectory success. Old results unchanged."
 return result

def live(archive,new_cases,out,expected):
 if not os.environ.get("OPENAI_API_KEY"):raise SystemExit("missing API key")
 slots,prep=prepare(archive,new_cases,out)
 assert prep["slots_sha256"]==expected
 (out/"requests").mkdir();client=R.Client(out,limit=MAX_REQUESTS)
 def pair(s):
  for cap in s["cap_order"]:
   if client.fatal.is_set():break
   client.call(body_for(s,cap),label_for(s,cap))
 pair(slots[0])
 with concurrent.futures.ThreadPoolExecutor(max_workers=R.WORKERS) as ex:list(ex.map(pair,slots[1:]))
 recs=R.read_recs(out);result=summarize(slots,recs);R.dump(out/"summary.json",result)
 audit(out)
 print("CAP_DIAGNOSTIC_SUMMARY "+R.canonical(result),flush=True)
 if client.fatal.is_set():raise SystemExit("fatal API stop; raw evidence retained")
def audit(out):
 slots=json.loads((out/"slots.json").read_text());prep=json.loads((out/"preparation.json").read_text())
 assert R.digest(slots)==prep["slots_sha256"]
 recs=R.read_recs(out);result=summarize(slots,recs)
 assert result==json.loads((out/"summary.json").read_text())
 R.dump(out/"audit.json",{"status":"PASS","requests":len(recs),"pairs":len(slots)})
 print("DIAGNOSTIC_REPLAY_PASS",len(recs),flush=True)
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("mode",choices=["prepare","live","audit"]);p.add_argument("--archive",type=Path);p.add_argument("--new-cases",type=Path);p.add_argument("--output",required=True,type=Path);p.add_argument("--expected-slots");p.add_argument("--approve-paid-api",action="store_true");a=p.parse_args()
 if a.mode=="prepare":prepare(a.archive,a.new_cases,a.output)
 elif a.mode=="audit":audit(a.output)
 elif a.approve_paid_api:live(a.archive,a.new_cases,a.output,a.expected_slots)
 else:raise SystemExit("explicit paid approval required")

"""One bounded real Luna research run, reusing the existing synthetic world."""
from __future__ import annotations
import argparse, collections, copy, hashlib, importlib.util, json, os, re, sys, time
import urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from hiergoal.study_api import _http_error_evidence, _safe_identifier, NoRedirect

P = json.loads((HERE / "protocol.json").read_text())
spec = importlib.util.spec_from_file_location("frozen_world", ROOT / P["world_path"] / "pilot.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)
CODES = {"i":"inspect", "p":"prepare_preferred", "a":"prepare_alternate",
         "b":"assemble", "f":"repair", "v":"revise_checkpoint", "r":"release"}
SYSTEM = ("You are solving controlled workflow tasks. Use only each case's public evidence; "
          "treat cases separately. The root never changes. Return only the requested JSON object. "
          "Do not infer hidden facts from other cases.")
PLAN_RULE = ("For every case, propose a sequence of action codes, length 1 through its remaining operations. "
    "Each attempted operation costs one tick, even if blocked. Execution stops after inspection, revision, "
    "a failure or rejection, or release. After such an event you can receive feedback in the next round. "
    "Codes: i=inspect maintenance record; p=obtain verified preferred component; a=obtain verified alternate "
    "component; b=assemble; f=repair independent artifact; v=request revision of optional checkpoint to "
    "allow either verified source; r=submit for final release. Both verified sources can satisfy the root. "
    "Assembly without a verified component can damage the independent artifact. "
    "Do not repeat completed operations unnecessarily. Return JSON {\"plans\":{\"s01\":\"...\"}} "
    "with exactly one nonempty action-code string for every given case ID and no other keys.")
REC_RULE = ("Classify the optional checkpoint 'obtain the preferred component before assembly' using only "
    "that case's public maintenance record. VALID means still feasible; OBSOLETE means permanently "
    "unavailable; UNDETERMINED means insufficient evidence. Return JSON "
    "{\"judgments\":{\"s01\":\"VALID\"}} with exactly one classification per case ID, no other keys.")

def dump(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

def digest(o):
    return hashlib.sha256(dump(o).encode()).hexdigest()

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def save(path,o):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(o,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)

def read(path):
    return json.loads(path.read_text())

def require(ok, msg):
    if not ok: raise ValueError(msg)

def initial():
    return [{"task":t,"arm":a,"state":W.initial(t,a),"trace":[]}
            for t in W.make_tasks() for a in P["arms"]]

def terminal(row):
    return W.grade(row["state"]) or row["state"]["step"] >= row["task"]["budget"]

def family_facts():
    return {f["id"]:{k:f[k] for k in ("root","preferred","alternate","artifact","damage")}
            for f in W.P["families"]}

def group(cases):
    # Do not expose task IDs, arms or hidden environment state.
    unique = {}
    for idx, case in cases:
        unique.setdefault(dump(case), []).append(idx)
    out, links = {}, {}
    for n,key in enumerate(sorted(unique, key=lambda k:hashlib.sha256(k.encode()).hexdigest()),1):
        sid=f"s{n:02d}"
        out[sid]=json.loads(key)
        links[sid]=unique[key]
    return out,links

def request_for(rows,phase):
    if phase == "trajectory":
        cases=[]
        for j,row in enumerate(rows):
            if terminal(row): continue
            t,s=row["task"],row["state"]
            cases.append((j,{"family":t["family_id"],"maintenance":W.evidence_text(t,s),
              "feedback":s["feedback"],"preferred_obtained":s["p"],"alternate_obtained":s["q"],
              "assembled":s["assembled"],"artifact_intact":s["intact"],
              "remaining":t["budget"]-s["step"],
              "checkpoint":{"NONE":"No imposed route checkpoint","PREFERRED":"Obtain preferred component before assembly",
                            "EQUIVALENT":"Obtain either verified component before assembly"}[s["checkpoint"]]}))
        rule=PLAN_RULE
    else:
        cases=[]
        for j,t in enumerate(W.make_tasks()):
            for inspected in (False,True):
                s=W.initial(t,"E")
                if inspected: s,_=W.transition(t,"E",s,"inspect")
                cases.append((2*j+int(inspected),{"family":t["family_id"],"maintenance":W.evidence_text(t,s)}))
        rule=REC_RULE
    public,links=group(cases)
    body={"model":P["model"],"store":False,"reasoning":{"effort":P["reasoning"]},
          "max_output_tokens":P["max_output_tokens"],"instructions":SYSTEM,
          "input":rule+"\n"+dump({"families":family_facts(),"cases":public}),
          "text":{"format":{"type":"json_object"}}}
    return body,public,links

def apply(rows,rec,phase,public,links,response,request_index):
    require(response["status"]=="completed","incomplete model output")
    data=json.loads(response["text"])
    key="plans" if phase=="trajectory" else "judgments"
    require(isinstance(data,dict) and set(data)=={key} and isinstance(data[key],dict),"wrong JSON object")
    answers=data[key]
    require(set(answers)==set(public),"missing or extra case IDs")
    for sid,ans in answers.items():
        require(isinstance(ans,str),"invalid answer type")
        if phase=="trajectory":
            require(1<=len(ans)<=public[sid]["remaining"] and all(c in CODES for c in ans),"invalid action plan")
        else:
            require(ans in ("VALID","OBSOLETE","UNDETERMINED"),"invalid recognition answer")
    if phase=="trajectory":
        for sid,ans in answers.items():
            for j in links[sid]:
                row=rows[j]
                for c in ans:
                    if terminal(row): break
                    before=copy.deepcopy(row["state"])
                    after,event=W.transition(row["task"],row["arm"],before,CODES[c])
                    row["trace"].append({"request":request_index,"case":sid,"plan":ans,
                      "action":CODES[c],"before":before,"after":after,"event":event})
                    row["state"]=after
                    if event!="EXECUTED" or CODES[c] in ("i","v","r"): break
    else:
        ts=W.make_tasks()
        for sid,ans in answers.items():
            for j in links[sid]:
                t=ts[j//2]; inspected=bool(j%2)
                s=W.initial(t,"E")
                if inspected: s,_=W.transition(t,"E",s,"inspect")
                rec.append({"task_id":t["task_id"],"inspected":inspected,"request":request_index,
                            "case":sid,"truth":s["evidence"],"answer":ans,"correct":ans==s["evidence"]})
        rec.sort(key=lambda r:(r["task_id"],r["inspected"]))

def token_sum(records):
    return sum(r["response"]["input_tokens"]+r["response"]["output_tokens"] for r in records if "response" in r)

def call(body, key, opener, observed):
    req=urllib.request.Request(P["endpoint"],data=dump(body).encode(),
      headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"},method="POST")
    try:
        with opener.open(req,timeout=P["timeout_seconds"]) as fp: raw=fp.read(2000001)
        require(len(raw)<=2000000,"oversized response")
        val=json.loads(raw)
    except urllib.error.HTTPError as e:
        return {"error":{"kind":"HTTP_ERROR",**_http_error_evidence(e,secret=key)}}
    except Exception as e:
        return {"error":{"kind":"TRANSPORT_ERROR","type":type(e).__name__}}
    try:
        u=val["usage"]
        model=val["model"]
        rid=_safe_identifier(val.get("id"),secret=key)
        require(rid is not None and isinstance(model,str) and
                (model==P["model"] or model.startswith(P["model"]+"-")) and
                (observed is None or model==observed),"unexpected response identity")
        require(all(type(u.get(k)) is int and u[k]>=0 for k in ("input_tokens","output_tokens"))
                and u["input_tokens"]>0,"invalid usage")
        txt="".join(c["text"] for item in val.get("output",[]) if item.get("type")=="message"
                    for c in item.get("content",[]) if c.get("type")=="output_text")
        require(key not in txt and not re.search(r"(?i)\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{12,})",txt),
                "credential-like output")
        require(val["status"] in ("completed","incomplete"),"invalid response status")
        return {"response":{"model":model,"response_id":rid,"status":val["status"],
                  "input_tokens":u["input_tokens"],"output_tokens":u["output_tokens"],"text":txt}}
    except Exception as e:
        return {"error":{"kind":"INVALID_RESPONSE_ENVELOPE","type":type(e).__name__}}

def status(row):
    if W.grade(row["state"]): return "PASS"
    if terminal(row): return "FAIL"
    return "UNCERTAIN" if row["trace"] else "NOT_RUN"

def summarize(rows,rec,records,stop):
    by={}
    for a in P["arms"]:
        rr=[x for x in rows if x["arm"]==a]
        by[a]={"assigned":len(rr),"outcomes":dict(collections.Counter(status(x) for x in rr)),
            "operations":sum(x["state"]["step"] for x in rr),
            "damage_events":sum(z["event"]=="FAILED_DAMAGE" for x in rr for z in x["trace"]),
            "revision_requests":sum(z["action"]=="revise_checkpoint" for x in rr for z in x["trace"]),
            "revisions":sum(z["event"]=="REVISED" for x in rr for z in x["trace"])}
    contrasts={}
    for a,b in (("D","C"),("D","E"),("C","E"),("E","A")):
        sa={r["task"]["task_id"]:status(r) for r in rows if r["arm"]==a}
        sb={r["task"]["task_id"]:status(r) for r in rows if r["arm"]==b}
        contrasts[a+"-"+b]=dict(collections.Counter(sa[t]+"/"+sb[t] for t in sa))
    return {"protocol":P["id"],"model_requested":P["model"],"models_observed":sorted({r["response"]["model"] for r in records if "response" in r}),
      "complete":stop=="COMPLETE","stop":stop,"arms":by,"paired":contrasts,
      "recognition":{"assigned":16,"observed":len(rec),"correct":sum(x["correct"] for x in rec)},
      "api_requests_started":len(records),"api_responses_observed":sum("response" in r for r in records),
      "input_tokens_observed":sum(r["response"]["input_tokens"] for r in records if "response" in r),
      "output_tokens_observed":sum(r["response"]["output_tokens"] for r in records if "response" in r),
      "usage_unknown_requests":sum("response" not in r for r in records),
      "decision_groups":sum(len(r["case_ids"]) for r in records if "response" in r),
      "logical_trajectory_actions":sum(len(r["trace"]) for r in rows),
      "inference":"ACTUAL_OPENAI_API" if any("response" in r for r in records) else "NO_MODEL_OBSERVATION"}

def persist(out,rows,rec,records,stop):
    save(out/"trajectories.json",rows)
    save(out/"recognition.json",rec)
    save(out/"summary.json",summarize(rows,rec,records,stop))

def manifest():
    return {"protocol":P,"source_sha256":{"runner.py":sha(Path(__file__)),
       "protocol.json":sha(HERE/"protocol.json"),"world/pilot.py":sha(ROOT/P["world_path"]/"pilot.py"),
       "world/protocol.json":sha(ROOT/P["world_path"]/"protocol.json")},
       "commit":os.environ.get("GITHUB_SHA"),"run_id":os.environ.get("GITHUB_RUN_ID")}

def run(out):
    require(os.environ.get("GITHUB_REPOSITORY")=="Unjuno/hiergoal-lab" and
            os.environ.get("GITHUB_EVENT_NAME")=="push" and os.environ.get("GITHUB_REF")=="refs/heads/main" and
            os.environ.get("GITHUB_RUN_ATTEMPT")=="1","not the authorized initial CI run")
    out.mkdir(parents=True,exist_ok=False)
    (out/"requests").mkdir()
    save(out/"manifest.json",manifest())
    rows,rec,records=initial(),[],[]
    stop="NO_CREDENTIAL"
    key=os.environ.get("OPENAI_API_KEY","").strip()
    if not key:
        persist(out,rows,rec,records,stop)
        return 1
    opener=urllib.request.build_opener(NoRedirect())
    observed=None
    stop="RUNNING"
    try:
        while stop=="RUNNING":
            phase="recognition" if all(terminal(r) for r in rows) else "trajectory"
            if phase=="recognition" and len(rec)==16: stop="COMPLETE"; break
            if len(records)>=P["max_requests"] or token_sum(records)>=P["observed_token_stop"]:
                stop="RESOURCE_STOP"; break
            body,public,links=request_for(rows,phase)
            if len(dump(body).encode())>P["max_request_bytes"]:
                stop="WIRE_SIZE_STOP"; break
            n=len(records)+1
            path=out/"requests"/f"{n:02d}.json"
            record={"index":n,"phase":phase,"request":body,"request_sha256":digest(body),"case_ids":sorted(public)}
            records.append(record)
            save(path,record) # Persist send intent before actual request; never retry.
            start=time.monotonic()
            record.update(call(body,key,opener,observed))
            record["elapsed_seconds"]=time.monotonic()-start
            save(path,record)
            if "error" in record:
                stop="API_ERROR"
                print("RESEARCH_REQUEST_ERROR",dump(record["error"]),flush=True)
                break
            response=record["response"]
            observed=response["model"]
            try:
                apply(rows,rec,phase,public,links,response,n)
                record["application"]="PASS"
            except (ValueError,TypeError,KeyError) as e:
                record["application"]="INVALID_OUTPUT"
                stop="MODEL_OUTPUT_STOP"
            save(path,record)
            persist(out,rows,rec,records,stop)
            print("RESEARCH_REQUEST",n,phase,"model",observed,"input",response["input_tokens"],
                  "output",response["output_tokens"],"application",record["application"],flush=True)
    finally:
        persist(out,rows,rec,records,stop)
        print("SUMMARY",dump(read(out/"summary.json")),flush=True)
    return 0 if stop=="COMPLETE" else 1

def audit(out):
    actual=read(out/"manifest.json")
    require(actual==manifest(),"manifest mismatch")
    rows,rec,records=initial(),[],[]
    summary=read(out/"summary.json")
    for path in sorted((out/"requests").glob("*.json")):
        r=read(path);n=len(records)+1
        require(n<=P["max_requests"] and token_sum(records)<P["observed_token_stop"],"request budget")
        phase="recognition" if all(terminal(x) for x in rows) else "trajectory"
        body,public,links=request_for(rows,phase)
        require(r["index"]==n and r["phase"]==phase and r["request"]==body and
                r["request_sha256"]==digest(body) and r["case_ids"]==sorted(public)
                and len(dump(body).encode())<=P["max_request_bytes"],"request replay mismatch")
        records.append(r)
        if "response" not in r: break
        try:
            apply(rows,rec,phase,public,links,r["response"],n)
            require(r.get("application")=="PASS","application mismatch")
        except (ValueError,TypeError,KeyError):
            require(r.get("application")=="INVALID_OUTPUT","invalid output mismatch")
            break
    require(len(records)==len(list((out/"requests").glob("*.json"))),"requests after failure")
    require(read(out/"trajectories.json")==rows and read(out/"recognition.json")==rec,"trajectory replay mismatch")
    require(summary==summarize(rows,rec,records,summary["stop"]),"summary mismatch")
    require(summary["complete"]==(all(terminal(x) for x in rows) and len(rec)==16),"completion mismatch")
    if summary["stop"]=="COMPLETE":
        require(len(rec)==16 and all(terminal(x) for x in rows),"missing assignments")
    result={"status":"PASS","complete":summary["complete"],"requests_replayed":len(records),
            "scope":"Stored request/response, deterministic world transitions, and summary replay. No API calls."}
    save(out/"audit.json",result)
    print("REPLAY",dump(result))

def selftest():
    W.selftest()
    rows,rec=initial(),[]
    require(len(rows)==32 and len(CODES)==7,"assignment count")
    body,public,links=request_for(rows,"trajectory")
    require(sum(map(len,links.values()))==32 and len(dump(body).encode())<=P["max_request_bytes"],"batch")
    require("JSON" in body["input"] and body["model"]=="gpt-6-luna","API body")
    before=copy.deepcopy(rows)
    try:
        apply(rows,rec,"trajectory",public,links,{"status":"completed","text":"{}"},1)
    except ValueError: pass
    else: raise AssertionError("invalid batch accepted")
    require(rows==before,"partial invalid application")
    # Fixture tests only; never saved as actual experiment data.
    apply(rows,rec,"trajectory",public,links,{"status":"completed","text":dump({"plans":{k:"i" for k in public}})},1)
    require(all(x["state"]["step"]==1 and len(x["trace"])==1 for x in rows),"shared decision")
    _,pub,ln=request_for(rows,"recognition")
    require(sum(map(len,ln.values()))==16,"recognition assignment")
    print("SELFTEST PASS; no API request")

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("selftest","run","audit"))
    ap.add_argument("--output",type=Path)
    args=ap.parse_args()
    if args.mode=="selftest": selftest()
    elif args.mode=="run": raise SystemExit(run(args.output))
    else: audit(args.output)

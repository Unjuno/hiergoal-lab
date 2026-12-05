"""Conditional achieved-state recovery pilot, on historical public checkpoints.

New inference only after frozen manifest and offline acceptance. No oracle in live
controller; no archived suffix or original outcome is supplied to any model.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile
from collections import Counter

import analyze

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(HERE.parent/"replication-v0.1"))
import runner as rep
base,physics,factorial=rep.base,rep.allocation,rep.factorial
canonical,digest,write_json=rep.canonical,rep.digest,rep.write_json
PROTOCOL=json.loads((HERE/"protocol.json").read_text())
OLD=HERE.parent/"live-replication-v0.1/run-47470777537-attempt-1/evidence.zip"
ARMS=("F","C","P","H")
MAX_REQUESTS=336
ACT="""Return exactly {"actions":[one to twelve physical action strings],"notes":"optional text up to 500 characters"}.
The immutable root is the only terminal acceptance condition. No further authoritative environment changes will occur in this continuation.
All listed physical actions can be proposed. Use the current observed offers and remaining resources; never assume an unobserved offer.
If a public_extension_diagnostic is present, it counts optimistic complete assignments extending every current assignment:
unknown offers are assumed available and consume zero cost/units. A zero count means the current commitments cannot all survive
in a valid final result; a positive count is NOT proof of an actual solution or enough remaining budget.
If a recovery_stage is present, it specifies an intermediate achieved-state objective. When active, work toward its attainment
before adding new assignments. It leaves the root unchanged. The controller may reject a new assignment during that stage;
read actual operation results. All physical validation and observation boundaries are common across conditions.
Every action, including wait and rejection, consumes one operation tick. A batch stops at rejection, notice, terminal state,
tick limit or just before an assignment that uses offers first revealed within the same batch. Discarded suffixes are not executed.
No free retry, no external solver, no hidden facts or future trajectory. Return only the action object."""
original_body=rep.body

def body(role,payload,domain,concrete=False):
    assert role=="act" and domain=="allocation" and not concrete
    r=original_body(role,payload,domain,concrete)
    r["instructions"]=rep.COMMON+"\n"+physics.COMMON_INSTRUCTIONS+"\n"+ACT
    return r

def public_count(case,state):
    return analyze.public_relaxation(physics.root_contract(case),state["assignments"],state["known"])

def new_commitment(state,action):
    p=action.split(":")
    return p[0]=="assign" and p[1] not in state["assignments"]

class Adapter:
    def __getattr__(self,name):
        return getattr(physics,name)
    def observation(self,case,state,plan,arm):
        v=physics.observation(case,state,None,"F")
        v.pop("permitted_actions",None)
        v["suggested_actions"]=physics.physical_actions(case)
        if arm!="F":
            n=public_count(case,state)
            v["public_extension_diagnostic"]={"optimistic_extensions":n,"no_extension":n==0}
        if arm in ("P","H"):
            v["recovery_stage"]={"active":n==0,"goal":"At least one optimistic complete assignment extends every current assignment.",
                "achieved":n>0,"guidance":"While active, acquire information or change/clear existing assignments before adding a new assignment. Preserve valid work where useful; the root is still the only terminal target."}
        return v
    def step(self,case,state,plan,arm,action):
        use_stage=arm in ("P","H")
        before=public_count(case,state) if use_stage else None
        if arm=="H" and before==0 and new_commitment(state,action):
            trial=copy.deepcopy(state)
            hypothetical=physics.step(case,trial,None,"F",action)
            if hypothetical["status"]=="executed":
                # Common physical validator would accept this action. Only the
                # recovery-stage gate blocks it, at the usual one-tick cost.
                event=physics.step(case,state,None,"F","wait")
                assert event["notice"] is None and not event["root"]
                event.update(action=action,status="scope_reject",reason="recovery_stage_not_achieved",
                             blocked_physically_legal=True,redundant=False)
            else:
                event=physics.step(case,state,None,"F",action)
        else:
            event=physics.step(case,state,None,"F",action)
        if use_stage:
            event["stage_before"]=0 if before==0 else 1
            event["stage_after"]=None if event["root"] else (0 if public_count(case,state)==0 else 1)
        return event

module=Adapter()

def reconstruct(case,events):
    """Find earliest archived F public certificate, regardless of old outcome."""
    old=rep.adapter("allocation","F")
    state=old.initial(case); notes=""; source_label=f"{case['id']}/{case['condition']}/F"
    for line,e in enumerate(events,1):
        if e.get("label")!=source_label:continue
        if e["kind"]=="response":
            value,mode=base.base.parse_reply(e["record"]["text"])
            if isinstance(value,dict):notes=value.get("notes","")
        if e["kind"]!="transition":continue
        for expected in e["events"]:
            actual=old.step(case,state,None,"F",expected["action"])
            assert actual==expected,(case["id"],line,"prefix mismatch")
        assert old.observation(case,state,None,"F")==e["public_state"]
        if public_count(case,state)==0:
            r=e["row"];assert r["ticks"]==state["tick"]
            return {"case":case,"state":copy.deepcopy(state),"prefix_row":copy.deepcopy(r),
                    "notes":notes,"last":copy.deepcopy(e["events"]),"journal_line":line,
                    "stationary":case["notice"] is None or state["notice_seen"],
                    "eligible":10-r["calls"]>=4 and (case["notice"] is None or state["notice_seen"])}
    return None

def load():
    assert hashlib.sha256(OLD.read_bytes()).hexdigest()==analyze.ARCHIVE_SHA
    with tempfile.TemporaryDirectory() as name:
        folder=Path(name)
        with zipfile.ZipFile(OLD) as z:z.extractall(folder)
        m=json.loads((folder/"manifest.json").read_text())
        assert rep.digest(m)==analyze.MANIFEST_SHA and m==rep.manifest()
        result=json.loads((folder/"summary.json").read_text())
        assert result["schedule_completed"] and len(result["rows"])==480
        cases=sorted((c for c in m["cases"] if c["domain"]=="allocation"),key=lambda c:c["replication_index"])
        inventory=[];eligible=[]
        for case in cases:
            p=folder/"cases"/case["id"]/"journal.jsonl"
            es=rep.read_events(p)
            cp=reconstruct(case,es)
            item={"case":case["id"],"condition":case["condition"],"first_public_certificate":cp is not None,
                  "eligible":False,"selected":False}
            if cp is not None:
                cp["source_journal_sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
                item.update(eligible=cp["eligible"],prefix_calls=cp["prefix_row"]["calls"],
                            prefix_ticks=cp["state"]["tick"],stationary=cp["stationary"],
                            journal_line=cp["journal_line"],source_journal_sha256=cp["source_journal_sha256"])
                if cp["eligible"]:eligible.append(cp)
            inventory.append(item)
        # Cost-limited pilot: first six eligible task indices in each condition.
        selected=[]
        for condition in ("stable","change"):
            selected.extend([cp for cp in eligible if cp["case"]["condition"]==condition][:6])
        assert len(eligible)==33 and len(selected)==12
        for cp in selected:
            cid=cp["case"]["id"]
            a=rep.audit_case(cp["case"],folder/"cases"/cid)
            assert a["audit"]=="PASS"
            cp["source_audit_requests"]=a["requests_replayed"]
        chosen={cp["case"]["id"] for cp in selected}
        for item in inventory:item["selected"]=item["case"] in chosen
        return selected,inventory

def make_rows(cps):
    result=[]
    for cp in cps:
        for arm in ARMS:
            r=base.make_row(cp["case"],arm)
            old=cp["prefix_row"]
            r.update(calls=old["calls"],tokens=old["tokens"],ticks=old["ticks"],
                     prefix_calls=old["calls"],prefix_tokens=old["tokens"],prefix_ticks=old["ticks"],
                     checkpoint_sha256=digest(cp["state"]),source_journal_sha256=cp["source_journal_sha256"],
                     incomplete_model_responses=0)
            result.append(r)
    return result

def manifest():
    cps,inventory=load()
    paths=sorted(p for p in HERE.iterdir() if p.suffix in (".py",".json",".md"))
    paths.append(ROOT/".github/workflows/goal-progression-extension-control-v01.yml")
    return {"protocol":PROTOCOL,"source_archive_sha256":analyze.ARCHIVE_SHA,
            "source_manifest_sha256":analyze.MANIFEST_SHA,"inventory":inventory,
            "checkpoints":cps,"assigned_rows":make_rows(cps),"limits":rep.LIMITS,
            "max_actual_requests":sum((10-c["prefix_row"]["calls"])*4 for c in cps),
            "source_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
            "instructions":ACT}

def candidate_witness(cp):
    """Search a restricted family of clear-mismatches then build witnesses.

    Oracle is offline ONLY. Failure to find a witness is not unreachability.
    """
    case=cp["case"];state=cp["state"];remaining=10-cp["prefix_row"]["calls"]
    assert cp["stationary"] and public_count(case,state)==0
    best=None
    for solution in analyze.feasible(case,state["notice_seen"]):
        target=dict(zip(case["jobs"],solution));s=copy.deepcopy(state);acts=[]
        def add(action):
            event=physics.step(case,s,None,"F",action)
            if event["status"]!="executed":raise ValueError("witness operation rejected")
            acts.append(action)
        try:
            for j in case["jobs"]:
                if j in s["assignments"] and s["assignments"][j]!=target[j]:add("clear:"+j)
            assert public_count(case,s)>0
            for j in case["jobs"]:
                if s["assignments"].get(j)==target[j]:continue
                if j not in s["known"]:add("survey:"+j)
                add(f"assign:{j}:{target[j]}")
            if not physics.grade(case,s):continue
            w=factorial._offline_actions(module,case,copy.deepcopy(state),None,"H",acts)
            if not w["root"]:continue
            key=(w["action_calls"],w["ticks"])
            if best is None or key<(best["action_calls"],best["ticks"]):best={**w}
        except (ValueError,AssertionError):
            continue
    legal=[]
    for a in physics.physical_actions(case):
        if new_commitment(state,a):
            s=copy.deepcopy(state)
            e=physics.step(case,s,None,"F",a)
            if e["status"]=="executed":legal.append(a)
    return {"case":case["id"],"witness_found":best is not None,
            "fits_remaining_calls":best is not None and best["action_calls"]<=remaining,
            "witness_action_calls":None if best is None else best["action_calls"],
            "witness_final_ticks":None if best is None else best["ticks"],
            "initial_legal_new_commitments":legal,
            "not_model_result":True}

@contextmanager
def runtime():
    old_body,old_cap=rep.body,rep.CASE_MAX_REQUESTS
    try:
        rep.body,rep.CASE_MAX_REQUESTS=body,MAX_REQUESTS
        with rep.runtime():yield
    finally:
        rep.body,rep.CASE_MAX_REQUESTS=old_body,old_cap

def run(m,backend,emit,origin="SCRIPTED_TEST_ONLY"):
    rows=copy.deepcopy(m["assigned_rows"])
    table={(r["case"],r["arm"]):r for r in rows}
    coord=rep.Coordinator(paced=origin=="LIVE_OPENAI",cap=m["max_actual_requests"])
    ledger=rep.Ledger(backend,emit,coord)
    stop="complete";transitions=[]
    def record(event):
        if event["kind"]=="transition":transitions.append(event)
        emit(event)
    record({"kind":"begin","origin":origin,"assigned":copy.deepcopy(rows)})
    with runtime():
        try:
            for index,cp in enumerate(m["checkpoints"]):
                case=cp["case"]
                order=ARMS[index%4:]+ARMS[:index%4]
                for arm in order:
                    row=table[case["id"],arm];state=copy.deepcopy(cp["state"])
                    context={"notes":cp["notes"],"last":copy.deepcopy(cp["last"]),"used_evidence":set()}
                    record({"kind":"branch_start","label":row["label"],"state":copy.deepcopy(state),
                            "row":copy.deepcopy(row),"notes":context["notes"],"last":copy.deepcopy(context["last"])})
                    try:
                        base.execute(module,case,arm,state,None,row,ledger,record,context=context,call_limit=10)
                    except rep.IncompleteResponse:
                        row.update(status="FAIL",reason="incomplete_model_response")
                        base.end_row(module,case,state,None,row,record)
        except rep.Halt as exc:stop=str(exc)
    for r in rows:
        if r["status"]=="NOT_RUN":r["reason"]="not_started_after_"+stop
        for field in ("calls","tokens","ticks"):r["new_"+field]=r[field]-r["prefix_"+field]
        es=[e for e in transitions if e["label"]==r["label"]]
        counts=[analyze.public_relaxation(e["public_state"]["root"],e["public_state"]["assignments"],e["public_state"]["known"]) for e in es]
        r["public_extension_recovered"]=any(v>0 for v in counts)
        r["first_recovery_new_call"]=next((e["row"]["calls"]-r["prefix_calls"] for e,v in zip(es,counts) if v>0),None)
        r["legal_new_commitments_blocked"]=sum(x.get("blocked_physically_legal",False) for e in es for x in e["events"])
    pairs={}
    for left,right in (("C","F"),("P","C"),("H","P"),("H","F")):
        counts={"wins":0,"losses":0,"ties":0,"unknown":0}
        for cp in m["checkpoints"]:
            a,b=table[cp["case"]["id"],left]["status"],table[cp["case"]["id"],right]["status"]
            counts["unknown" if a not in ("PASS","FAIL") or b not in ("PASS","FAIL") else
                   "ties" if a==b else "wins" if a=="PASS" else "losses"]+=1
        pairs[f"{left}-{right}"]=counts
    groups={a:{"outcomes":dict(Counter(r["status"] for r in rows if r["arm"]==a)),
               "new_calls":sum(r["new_calls"] for r in rows if r["arm"]==a),
               "new_tokens":sum(r["new_tokens"] for r in rows if r["arm"]==a),
               "new_ticks":sum(r["new_ticks"] for r in rows if r["arm"]==a),
               "extension_recovered":sum(r["public_extension_recovered"] for r in rows if r["arm"]==a),
               "legal_new_commitments_blocked":sum(r["legal_new_commitments_blocked"] for r in rows if r["arm"]==a)}
            for a in ARMS}
    result={"origin":origin,"stop":stop,"complete":all(r["status"] in ("PASS","FAIL") for r in rows),
            "groups":groups,"pairs":pairs,"rows":rows,"api_requests_started":ledger.requests,
            "api_responses_observed":ledger.responses,"input_tokens":ledger.input_tokens,
            "output_tokens":ledger.output_tokens,"observed_tokens":ledger.tokens,
            "unknown_usage_requests":ledger.unknown,
            "inference":"Conditional exploratory continuation of selected archived checkpoints; no general efficacy decision."}
    assert ledger.requests<=m["max_actual_requests"]
    record({"kind":"summary","result":result})
    return result

def audit(out,m):
    assert json.loads((out/"manifest.json").read_text())==m
    events=rep.read_events(out/"journal.jsonl");index=0
    def emit(e):
        nonlocal index
        if index>=len(events) or events[index]!=e:raise ValueError("Replay mismatch at "+str(index))
        index+=1
    def backend(request):
        e=events[index]
        if e["kind"]=="error":raise rep.APIError("recorded",evidence=e["evidence"])
        assert e["kind"]=="response"
        return e["record"]
    old=rep.Coordinator
    def coordinator(*args,**kw):
        kw["paced"]=False;return old(*args,**kw)
    rep.Coordinator=coordinator
    try:r=run(m,backend,emit,events[0]["origin"])
    finally:rep.Coordinator=old
    assert index==len(events) and r==json.loads((out/"summary.json").read_text())
    return {"audit":"PASS","api_requests":0,"requests_replayed":r["api_requests_started"],"complete":r["complete"]}

def acceptance(m):
    witnesses=[candidate_witness(cp) for cp in m["checkpoints"]]
    # No favorable model response, failure outcome or replacement selection.
    # If fixed population cannot be tested, retain the entire preparation.
    eligible=all(w["fits_remaining_calls"] for w in witnesses) and sum(bool(w["initial_legal_new_commitments"]) for w in witnesses)>=4
    return {"apparatus":"PASS" if eligible else "NOT_READY","api_requests":0,
            "manifest_sha256":digest(m),"assigned":len(m["assigned_rows"]),
            "candidate_count":sum(x["eligible"] for x in m["inventory"]),
            "max_actual_requests":m["max_actual_requests"],"witnesses":witnesses}

def main():
    p=argparse.ArgumentParser();p.add_argument("mode",choices=("prepare","run","audit"))
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--expected-manifest");p.add_argument("--approve-paid-api",action="store_true");a=p.parse_args()
    m=manifest()
    if a.mode=="audit":
        r=audit(a.output,m);write_json(a.output/"audit.json",r);print(canonical(r));return
    if a.mode=="run":
        if not a.approve_paid_api or a.expected_manifest!=digest(m):raise ValueError("Explicit matching authorization required")
        if acceptance(m)["apparatus"]!="PASS":raise ValueError("Offline acceptance not met")
    a.output.mkdir(parents=True,exist_ok=False);write_json(a.output/"manifest.json",m)
    if a.mode=="prepare":
        analysis=analyze.analyze(OLD,a.output/"historical_analysis")
        r=acceptance(m);write_json(a.output/"preparation.json",r)
        print(canonical({"historical_analysis":analysis,"preparation":r}));return
    with (a.output/"journal.jsonl").open("x",encoding="utf8") as f:
        def emit(e):f.write(canonical(e)+"\n");f.flush()
        result=run(m,rep.live_backend(),emit,origin="LIVE_OPENAI")
    write_json(a.output/"summary.json",result)
    print(canonical({k:v for k,v in result.items() if k!="rows"}))
if __name__=="__main__":main()

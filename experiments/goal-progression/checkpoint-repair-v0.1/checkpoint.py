"""Prospective new continuations of archived observed checkpoints, no hidden oracle prompts.

All six exposed plans, two predetermined nonexposed controls. Old results unchanged.
Only run --approve-paid-api and exact manifest constructs the frozen Responses transport.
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

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(HERE.parent/"replication-v0.1"))
import runner as rep
base, physics, factorial=rep.base,rep.artifact,rep.factorial
canonical,digest,write_json=rep.canonical,rep.digest,rep.write_json
PROTOCOL=json.loads((HERE/"protocol.json").read_text())
OLD=HERE.parent/"live-replication-v0.1/run-47470777537-attempt-1/evidence.zip"
OLD_SHA="d311a854ab6a935f77e0acf8ce3e7bbf8bdad1727f904f19ac05096f0e9dcc82"
OLD_MANIFEST="e86fe37f498a1e447a9503b4d77a7648e57c20d20a3b2873b0e013e528c91a6c"
ARMS=("P","D","F","R")
MAX_REQUESTS=320
ACT="""Return exactly one JSON object: {"actions":[one to twelve physical action strings],"notes":"optional text up to 500 characters"}.
If revision_available is true, you may instead return {"revision":{"stages":[[...],...],"evidence":[observed unused integer evidence IDs],"reason":"up to 500 characters"},"notes":"optional"}.
An accepted revision changes intermediate predicates, order or grouping, preserves every root job and cites observed evidence relevant to the change.
A revision costs one operation tick and an ordinary model response. When revision_available is false the external structure cannot be changed.
The immutable root, not the external plan, is the terminal acceptance condition. All listed physical actions are available to every arm;
suggested_actions is only advice. There is no hierarchical execution gate. Internal strategy changes are allowed.
All arms have the same physical validator, information boundary and remaining resources.
A batch stops at rejection, notice, terminal state, tick limit, or just before an edit dependent on facts first revealed in this batch.
Discarded actions are not executed. Read current state, evidence, last_events and remaining budgets. No free retries."""
def body(role,payload,domain,concrete=False):
    if role!="act" or domain!="artifact" or concrete:
        raise ValueError("Only continuation actions are assigned")
    r=rep_original_body(role,payload,domain,concrete)
    r["instructions"]=rep.COMMON+"\n"+physics.COMMON_INSTRUCTIONS+"\n"+factorial.DOMAIN_CLARIFICATIONS["artifact"]+"\n"+ACT
    return r
rep_original_body=rep.body

class Advisory:
    def __getattr__(self,name):
        return getattr(physics,name)
    def observation(self,case,state,plan,arm):
        result=physics.observation(case,state,plan,"P")
        result.pop("permitted_actions",None)
        result["suggested_actions"]=physics.scope(case,state,plan,"H") if plan is not None else physics.physical_actions(case)
        result["revision_available"]=arm=="D"
        return result
    def step(self,case,state,plan,arm,action):
        return physics.step(case,state,plan,"P",action)
    def revise(self,case,state,plan,arm,reply,used):
        return physics.revise(case,state,plan,arm,reply,used)

module=Advisory()

def reconstruct(case,events):
    plan=next(e["plan"] for e in events if e["kind"]=="shared_plan")
    assert plan is not None
    adapter=rep.adapter("artifact","scoped_off")
    state=adapter.initial(case)
    label=next(e["row"]["label"] for e in events if e["kind"]=="case_end" and e["row"]["arm"]=="scoped_off")
    notes=""
    for i,e in enumerate(events,1):
        if e.get("label")!=label:
            continue
        if e["kind"]=="response":
            value,mode=base.base.parse_reply(e["record"]["text"])
            if isinstance(value,dict):
                notes=value.get("notes","")
        if e["kind"]!="transition":
            continue
        for old in e["events"]:
            assert old["action"]!="revise"
            actual=adapter.step(case,state,plan,"scoped_off",old["action"])
            assert actual==old,(case["id"],i,"prefix event mismatch")
        assert adapter.observation(case,state,plan,"scoped_off")==e["public_state"]
        if any(x.get("notice") for x in e["events"]):
            assert state["notice_seen"] and not physics.grade(case,state)
            obsolete=physics.obsolete_routes(state,plan)
            return {"case":case,"state":copy.deepcopy(state),"plan":plan,
                    "prefix_row":e["row"],"notes":notes,"last":e["events"],
                    "source_journal_line":i,"obsolete":obsolete,
                    "source_label":label,"source_journal_sha256":None}
    raise ValueError("No historical withdrawal checkpoint: "+case["id"])

def auto_revision(case,state,plan):
    obsolete=physics.obsolete_routes(state,plan)
    if not obsolete:
        return None
    seen={g for stage in plan for g in stage}
    out=[]
    for stage in plan:
        new=[]
        for g in stage:
            if g not in obsolete:
                new.append(g)
            elif "ready:parser" not in seen:
                new.append("ready:parser")
                seen.add("ready:parser")
        if new:
            out.append(new)
    ids=[e["id"] for e in state["evidence"] if e["kind"]=="notice"
         and e["detail"].get("available") is False
         and "route:parser:"+str(e["detail"].get("provider")) in obsolete]
    assert ids
    return {"stages":physics.validate_plan(case,out),"evidence":ids,
            "reason":"Public withdrawal contradicts the optional parser route; retain generic root-job coverage."}

def load_checkpoints():
    assert hashlib.sha256(OLD.read_bytes()).hexdigest()==OLD_SHA
    with tempfile.TemporaryDirectory() as name:
        folder=Path(name)
        with zipfile.ZipFile(OLD) as z:
            z.extractall(folder) # exact immutable archive hash checked above
        saved=json.loads((folder/"manifest.json").read_text())
        assert rep.digest(saved)==OLD_MANIFEST and saved==rep.manifest()
        summary=json.loads((folder/"summary.json").read_text())
        assert summary["schedule_completed"] and len(summary["rows"])==480
        initial=summary["rows"]
        flat=[r for r in initial if r["domain"]=="allocation" and r["arm"]=="F"]
        cutoff={str(n):sum(r["status"]=="PASS" and r["calls"]<=n for r in flat) for n in range(4,11)}
        assert len(flat)==128 and cutoff["10"]==107 and cutoff["9"]==95
        historical={"flat_fixed_trace_cutoff_successes":cutoff,
                    "full_success_at_original_budget":sum(r["domain"]=="allocation" and r["arm"]=="full_off" and r["status"]=="PASS" for r in initial),
                    "scoped_success_at_original_budget":sum(r["domain"]=="allocation" and r["arm"]=="scoped_off" and r["status"]=="PASS" for r in initial),
                    "interpretation":"Fixed historical trace truncation, NOT new model behavior under a shorter announced budget; not causal mediation."}
        population=[]
        for case in sorted((c for c in rep.all_cases() if c["domain"]=="artifact" and c["condition"]=="change"),key=lambda c:c["replication_index"]):
            cdir=folder/"cases"/case["id"]
            audit=rep.audit_case(case,cdir)
            assert audit["audit"]=="PASS"
            cp=reconstruct(case,rep.read_events(cdir/"journal.jsonl"))
            cp["source_journal_sha256"]=hashlib.sha256((cdir/"journal.jsonl").read_bytes()).hexdigest()
            cp["source_audit_requests"]=audit["requests_replayed"]
            population.append(cp)
        assert len(population)==16
        exposed=[cp for cp in population if cp["obsolete"]]
        controls=[cp for cp in population if not cp["obsolete"]][:2]
        assert len(exposed)==6 and len(controls)==2
        chosen=sorted(exposed+controls,key=lambda cp:cp["case"]["replication_index"])
        inventory=[{"case":c["case"]["id"],"obsolete":c["obsolete"],
                    "selected":c in chosen,"prefix_calls":c["prefix_row"]["calls"],"prefix_ticks":c["state"]["tick"],
                    "source_journal_sha256":c["source_journal_sha256"]} for c in population]
        return chosen,inventory,historical

def rows_for(checkpoints):
    result=[]
    for cp in checkpoints:
        case,prefix=cp["case"],cp["prefix_row"]
        for arm in ARMS:
            row=base.make_row(case,arm)
            row.update(calls=prefix["calls"],tokens=prefix["tokens"],ticks=cp["state"]["tick"],
                       prefix_calls=prefix["calls"],prefix_tokens=prefix["tokens"],prefix_ticks=cp["state"]["tick"],
                       remaining_calls_at_checkpoint=rep.MAX_CALLS-prefix["calls"],
                       exposure=bool(cp["obsolete"]),obsolete_at_checkpoint=cp["obsolete"],
                       checkpoint_sha256=digest(cp["state"]),source_journal_sha256=cp["source_journal_sha256"],
                       initial_plan=None if arm=="F" else copy.deepcopy(cp["plan"]),
                       incomplete_model_responses=0,automatic_revisions=0)
            result.append(row)
    return result

def manifest():
    checkpoints,inventory,history=load_checkpoints()
    files=sorted(p for p in HERE.iterdir() if p.suffix in (".py",".json",".md"))
    files.append(ROOT/".github/workflows/goal-progression-checkpoint-repair-v01.yml")
    return {"protocol":PROTOCOL,"source_archive_sha256":OLD_SHA,"source_manifest":OLD_MANIFEST,
            "source_population":inventory,"checkpoints":checkpoints,
            "historical_cutoff":history,"assigned_rows":rows_for(checkpoints),
            "max_actual_requests":sum(max(0,rep.MAX_CALLS-c["prefix_row"]["calls"])*len(ARMS) for c in checkpoints),
            "source_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
            "instructions":ACT,"limits":rep.LIMITS}

@contextmanager
def runtime():
    old_body,old_cap=rep.body,rep.CASE_MAX_REQUESTS
    try:
        rep.body,rep.CASE_MAX_REQUESTS=body,MAX_REQUESTS
        with rep.runtime():
            yield
    finally:
        rep.body,rep.CASE_MAX_REQUESTS=old_body,old_cap

def setup_arm(cp,arm,row,emit):
    state=copy.deepcopy(cp["state"])
    plan=None if arm=="F" else copy.deepcopy(cp["plan"])
    context={"notes":cp["notes"],"last":copy.deepcopy(cp["last"]),"used_evidence":set()}
    if arm=="R":
        reply=auto_revision(cp["case"],state,plan)
        if reply is not None and state["tick"]<cp["case"]["ticks"]:
            plan,event=physics.revise(cp["case"],state,plan,"D",reply,context["used_evidence"])
            assert event["status"]=="accepted" and event["evidence_supported_route_corrections"]==cp["obsolete"]
            row["automatic_revisions"]=1
            row["evidence_supported_route_corrections"].extend(event["evidence_supported_route_corrections"])
            base.counters(module,row,state,plan,[event])
            context["last"].append(event)
            emit({"kind":"automatic_revision","label":row["label"],"reply":reply,"event":event,
                  "state":copy.deepcopy(state),"row":copy.deepcopy(row)})
    emit({"kind":"branch_start","label":row["label"],"plan":plan,"state":copy.deepcopy(state),
          "context":{"notes":context["notes"],"last":context["last"],"used_evidence":sorted(context["used_evidence"])},
          "row":copy.deepcopy(row)})
    return state,plan,context

def witness(cp,arm):
    case=cp["case"]
    row=next(r for r in rows_for([cp]) if r["arm"]==arm)
    state,plan,_=setup_arm(cp,arm,row,lambda e:None)
    alternative=next(p for p,v in state["backend_available"].items() if v)
    candidates=[["edit:parser:"+alternative,"build:output","test:checks"],
                physics._witness_actions(case,alternative)]
    for actions in candidates:
        s=copy.deepcopy(state)
        try:
            w=factorial._offline_actions(module,case,s,plan,arm,actions)
            if w["root"]:
                return {"physical_witness":True,"action_calls":w["action_calls"],
                        "fits_remaining_model_calls":w["action_calls"]<=rep.MAX_CALLS-row["calls"],
                        "witness_ticks":w.get("ticks"),"not_model_result":True}
        except (ValueError,AssertionError):
            pass
    return {"physical_witness":False,"not_model_result":True}

def run(m,backend,emit,origin="SCRIPTED_TEST_ONLY"):
    rows=copy.deepcopy(m["assigned_rows"])
    table={(r["case"],r["arm"]):r for r in rows}
    coord=rep.Coordinator(paced=origin=="LIVE_OPENAI",cap=MAX_REQUESTS)
    ledger=rep.Ledger(backend,emit,coord)
    stop="complete"
    emit({"kind":"begin","origin":origin,"assigned":copy.deepcopy(rows)})
    with runtime():
        try:
            for index,cp in enumerate(m["checkpoints"]):
                case=cp["case"]
                order=ARMS[index%4:]+ARMS[:index%4]
                for arm in order:
                    row=table[case["id"],arm]
                    state,plan,context=setup_arm(cp,arm,row,emit)
                    try:
                        base.execute(module,case,arm,state,plan,row,ledger,emit,context=context,call_limit=rep.MAX_CALLS)
                    except rep.IncompleteResponse:
                        row.update(status="FAIL",reason="incomplete_model_response")
                        current=row["revision_records"][-1]["plan_after"] if row["revision_records"] else plan
                        base.end_row(module,case,state,current,row,emit)
        except rep.Halt as exc:
            stop=str(exc)
    for r in rows:
        if r["status"]=="NOT_RUN":
            r["reason"]="not_started_after_"+stop
        r["new_calls"]=r["calls"]-r["prefix_calls"]
        r["new_tokens"]=r["tokens"]-r["prefix_tokens"]
        r["new_ticks"]=r["ticks"]-r["prefix_ticks"]
    from collections import Counter
    groups={}
    for name,flag in (("exposed",True),("control",False)):
        part=[r for r in rows if r["exposure"]==flag]
        groups[name]={a:{"outcomes":dict(Counter(r["status"] for r in part if r["arm"]==a)),
                         "new_calls":sum(r["new_calls"] for r in part if r["arm"]==a),
                         "new_tokens":sum(r["new_tokens"] for r in part if r["arm"]==a),
                         "new_ticks":sum(r["new_ticks"] for r in part if r["arm"]==a),
                         "model_revisions":sum(r["revisions"] for r in part if r["arm"]==a),
                         "automatic_revisions":sum(r["automatic_revisions"] for r in part if r["arm"]==a),
                         "corrected_routes":sum(len(r["evidence_supported_route_corrections"]) for r in part if r["arm"]==a)}
                      for a in ARMS}
    pairs={}
    for flag in (True,False):
        for left,right in (("D","P"),("R","P"),("D","F"),("R","F"),("D","R")):
            counts={"wins":0,"losses":0,"ties":0,"unknown":0}
            for cp in m["checkpoints"]:
                if bool(cp["obsolete"])!=flag:continue
                a,b=table[cp["case"]["id"],left]["status"],table[cp["case"]["id"],right]["status"]
                counts["unknown" if a not in ("PASS","FAIL") or b not in ("PASS","FAIL") else
                       "ties" if a==b else "wins" if a=="PASS" else "losses"]+=1
            pairs[("exposed" if flag else "control")+":"+left+"-"+right]=counts
    result={"origin":origin,"stop":stop,"complete":all(r["status"] in ("PASS","FAIL") for r in rows),
            "groups":groups,"pairs":pairs,"rows":rows,"api_requests_started":ledger.requests,
            "api_responses_observed":ledger.responses,"input_tokens":ledger.input_tokens,
            "output_tokens":ledger.output_tokens,"observed_tokens":ledger.tokens,
            "unknown_usage_requests":ledger.unknown,"historical_cutoff":m["historical_cutoff"],
            "inference":"Descriptive conditional continuation on archived checkpoints; not independent population or end-to-end method superiority."}
    assert result["api_requests_started"]<=m["max_actual_requests"]
    emit({"kind":"summary","result":result})
    return result

def audit(out,m):
    assert json.loads((out/"manifest.json").read_text())==m
    events=rep.read_events(out/"journal.jsonl")
    index=0
    def emit(event):
        nonlocal index
        if index>=len(events) or events[index]!=event:
            raise ValueError("Replay mismatch at event "+str(index))
        index+=1
    def backend(request):
        event=events[index]
        if event["kind"]=="error":
            raise rep.APIError("recorded",evidence=event["evidence"])
        assert event["kind"]=="response"
        return event["record"]
    # Same live origin in recorded events, but do not pace the local replay.
    original=rep.Coordinator
    def offline_coordinator(*args,**kw):
        kw["paced"]=False
        return original(*args,**kw)
    rep.Coordinator=offline_coordinator
    try:
        result=run(m,backend,emit,events[0]["origin"])
    finally:
        rep.Coordinator=original
    assert index==len(events) and result==json.loads((out/"summary.json").read_text())
    files=0
    for e in events:
        if e["kind"]=="case_end":
            target=out/"task_artifacts"/e["row"]["label"].replace("/","_")
            for n,c in e.get("artifacts",{}).items():
                assert (target/n).read_text(encoding="utf-8")==c
                files+=1
    return {"audit":"PASS","api_requests":0,"requests_replayed":result["api_requests_started"],
            "artifacts_verified":files,"complete":result["complete"]}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("prepare","run","audit"))
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--expected-manifest")
    p.add_argument("--approve-paid-api",action="store_true")
    args=p.parse_args()
    m=manifest()
    if args.mode=="audit":
        report=audit(args.output,m)
        write_json(args.output/"audit.json",report)
        print(canonical(report));return
    if args.mode=="run" and (not args.approve_paid_api or args.expected_manifest!=digest(m)):
        raise ValueError("Explicit authorization and exact manifest required")
    args.output.mkdir(parents=True,exist_ok=False)
    write_json(args.output/"manifest.json",m)
    if args.mode=="prepare":
        report={"apparatus":"PASS","api_requests":0,"manifest_sha256":digest(m),"assigned":len(m["assigned_rows"]),
                "max_actual_requests":m["max_actual_requests"],"population":m["source_population"],
                "historical_cutoff":m["historical_cutoff"],
                "witnesses":[{"case":cp["case"]["id"],"arm":a,**witness(cp,a)} for cp in m["checkpoints"] for a in ARMS]}
        write_json(args.output/"preparation.json",report)
        print(canonical(report));return
    with (args.output/"journal.jsonl").open("x",encoding="utf-8") as f:
        def emit(e):
            f.write(canonical(e)+"\n");f.flush()
        result=run(m,rep.live_backend(),emit,origin="LIVE_OPENAI")
    write_json(args.output/"summary.json",result)
    base.save_artifacts(args.output)
    print(canonical({k:v for k,v in result.items() if k!="rows"}))

if __name__=="__main__":
    main()

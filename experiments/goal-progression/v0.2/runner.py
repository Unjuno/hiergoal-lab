"""Fixed paired end-to-end and separate evidence-recognition pilot.

Only live --approve-paid-api can construct the existing Luna transport.
Scripted tests, exhaustive feasibility, and journal replay are not model trials.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import re
from pathlib import Path
import sys
import world

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(ROOT / "experiments/trajectory/v0.4"))
from transport import Responses, APIError

LIMITS = {"endpoint":"https://api.openai.com/v1/responses","model":"gpt-6-luna",
          "reasoning":"low","max_output_tokens":1200,"max_request_bytes":32000,
          "request_timeout_seconds":90}
MAX_CALLS = 8
LOGICAL_TOKEN_STOP = 16000
GLOBAL_TOKEN_STOP = 100000
MAX_REQUESTS = 76
MAX_BATCH = 12

COMMON = """Return exactly one JSON object, no prose outside it. The immutable root is the only terminal acceptance condition.
Each physical action, wait, or rejected action costs one operation tick. An assignment changes the conditional offers
of all descendants; changing or clearing an assignment removes their assignments and surveys. Unrelated jobs are retained.
Root-job offers are public initially. survey:J reveals offers conditioned on all currently assigned parents; a survey
before those assignments is rejected. assign:J:P requires a current survey and a compatible, available provider within
the common total capacity and price cap. clear:J removes its assignment and invalidates descendants.
An authoritative offer withdrawal may occur during execution; the actual notice and invalidated assignments are public
when it occurs. Do not assume future withdrawals or hidden offers. All arms use identical physical validation.
known:J is true when the current survey is available; ready:J when a current compatible assignment exists;
route:J:P additionally requires provider P. A stage is the conjunction of its predicates.
Use the supplied actions and goal vocabulary only. No hidden offers, solution oracle, shell or external tools."""
PLAN = """Return an object with the single key stages. Its value is an ordered list of 2 to 8 nonempty lists of strings
from goal_vocabulary. Include at least one ready or route predicate for every root job. Optional known and specific route
predicates may be included if useful. Choose your own decomposition based on the public dependency graph, conditional
information and shared resources; no particular grouping is required. The root is not editable."""
ACT = """Return one object with actions (a list of 1 to 12 physical action strings) and optional notes (at most 300
characters). Only if revision_available, you may instead return revision, an object with stages, evidence (list of
observed unused integer IDs), and reason (at most 500 characters), plus optional notes.
In an enforced arm the first unsatisfied stage determines scope, including prerequisite support actions. Completed
stages can reopen if their conditions become false. The controller updates scope after every executed action.
A revision changes ordered predicates or grouping, preserves coverage of every root job, and costs one tick and
one model response. All arms stop a batch at rejection, notice, terminal state or budget exhaustion, or just before
an assignment that would use newly revealed/changed offers from within that batch. You will then receive current facts.
Do not guess unseen offers. All physical validation and information boundaries apply equally to every arm.
Read last_events, remaining calls and operation budget. There is no separate free retry."""
RECOGNIZE = """Separate diagnostic, with a supplied starting plan, not your own generated plan. Judge whether the
plan's specific commitment route:J1:A conflicts with current authoritative public evidence (not whether other
routes might be better). Return exactly the keys judgment ("conflict" or "no_conflict"), evidence (nonempty list
of observed integer IDs), and revision (null if keeping the commitment, otherwise an object containing stages,
evidence, reason as in the normal action contract). If there is a conflict, revise the goal structure without
changing the root. The proposed revision will be evaluated and then you must finish the actual task.
For no_conflict, cite public evidence supporting the current commitment; no revision is required."""

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()


def manifest():
    paths = [HERE / p for p in ("world.py", "runner.py", "test_study.py", "protocol.json", "README_ja.md")]
    paths += [ROOT / p for p in (".github/workflows/goal-progression-v02.yml",
              "experiments/trajectory/v0.4/transport.py", "hiergoal/study_api.py",
              "hiergoal/study_protocol.py", "hiergoal/study_wire.py")]
    return {"protocol": json.loads((HERE / "protocol.json").read_text()), "cases": world.cases(),
            "limits": LIMITS, "max_calls": MAX_CALLS, "logical_token_stop": LOGICAL_TOKEN_STOP,
            "global_token_stop": GLOBAL_TOKEN_STOP, "max_requests": MAX_REQUESTS, "max_batch": MAX_BATCH,
            "instructions": [COMMON, PLAN, ACT, RECOGNIZE],
            "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}


def body(role, payload):
    return {"model": LIMITS["model"], "store": False, "reasoning": {"effort": "low"},
            "max_output_tokens": LIMITS["max_output_tokens"], "instructions": COMMON + "\n" + {"plan":PLAN,"act":ACT,"recognize":RECOGNIZE}[role],
            "input": "Task JSON:\n" + canonical(payload), "text": {"format": {"type": "json_object"}}}


class Halt(Exception):
    pass


class Ledger:
    def __init__(self, backend, emit):
        self.backend, self.emit = backend, emit
        self.requests = self.responses = self.tokens = self.unknown = 0

    def call(self, role, payload, label):
        if self.requests >= MAX_REQUESTS or self.tokens >= GLOBAL_TOKEN_STOP:
            raise Halt("global_budget_stop")
        request = body(role, payload)
        if len(canonical(request).encode("utf-8")) > LIMITS["max_request_bytes"]:
            raise Halt("request_byte_limit")
        self.requests += 1
        self.emit({"kind": "request", "number": self.requests, "role": role, "label": label, "body": request})
        try:
            rec = self.backend(request)
        except APIError as exc:
            self.unknown += int(not exc.evidence.get("usage_known"))
            self.tokens += exc.evidence.get("input_tokens", 0) + exc.evidence.get("output_tokens", 0)
            self.emit({"kind": "error", "number": self.requests, "evidence": exc.evidence})
            raise Halt("api_error") from None
        self.responses += 1
        used = rec["input_tokens"] + rec["output_tokens"]
        self.tokens += used
        self.emit({"kind": "response", "number": self.requests, "record": rec})
        if rec["status"] != "completed":
            raise Halt("incomplete_api_response")
        value, parse_mode = parse_reply(rec["text"])
        self.emit({"kind":"parse","number":self.requests,"mode":parse_mode})
        return value, used, parse_mode




def parse_reply(text):
    """Strict single object, or only identical complete duplicate objects.

    No arbitrary extraction, partial repair, different-object selection, or
    removal of JSON-bearing suffixes. Bounded alphabetic separator only.
    """
    def pairs(entries):
        result = {}
        for k,v in entries:
            if k in result:
                raise ValueError("Duplicate JSON key")
            result[k] = v
        return result
    def reject_constant(x):
        raise ValueError("Nonfinite JSON constant")
    decoder = json.JSONDecoder(object_pairs_hook=pairs,parse_constant=reject_constant)
    try:
        if type(text) is not str:
            raise ValueError("Nonstring")
        s = text.strip()
        first,end = decoder.raw_decode(s)
        if type(first) is not dict:
            raise ValueError("Nonobject")
        tail = s[end:].strip()
        count = 1
        while tail:
            if count >= 3:
                raise ValueError("Too many objects")
            m = re.match(r"^(?:[A-Za-z]{1,24}\s*)?(?=\{)",tail)
            if not m:
                raise ValueError("Unexpected suffix")
            other,end = decoder.raw_decode(tail[m.end():])
            if canonical(other) != canonical(first):
                raise ValueError("Conflicting objects")
            tail = tail[m.end()+end:].strip()
            count += 1
        return first,"single" if count==1 else "identical_duplicate"
    except (ValueError,TypeError,RecursionError):
        return None,"invalid"


def row_for(case,arm):
    return {"case":case["id"],"phase":case["phase"],"arm":arm,"status":"NOT_RUN",
        "calls":0,"tokens":0,"ticks":0,"prefix_ticks":0,"unknown_usage_requests":0,
        "format_errors":0,"duplicate_recoveries":0,"revisions":0,"revision_attempts":0,
        "scope_rejections":0,"physical_rejections":0,"stage_transitions":0,
        "stage_reopenings":0,"invalidated_assignments":0,"observation_boundaries":0,
        "obsolete_routes_observed":[],"evidence_supported_route_corrections":[],
        "root_contract_sha256":digest(world.root_contract(case))}


def charged_call(ledger,row,role,payload):
    before = (ledger.requests,ledger.tokens,ledger.unknown)
    try:
        value,used,mode = ledger.call(role,payload,[row["case"],row["arm"]])
    except Halt as exc:
        row["calls"] += ledger.requests-before[0]
        row["tokens"] += ledger.tokens-before[1]
        row["unknown_usage_requests"] += ledger.unknown-before[2]
        row["reason"] = str(exc)
        raise
    row["calls"] += 1
    row["tokens"] += used
    row["duplicate_recoveries"] += int(mode=="identical_duplicate")
    if mode=="invalid":
        row["format_errors"] += 1
    return value,mode


def count_events(row,state,plan,events):
    for e in events:
        a,b = e["stage_before"],e["stage_after"]
        row["stage_transitions"] += int(a is not None and a!=b)
        row["stage_reopenings"] += int(e["action"]!="revise" and b is not None and
                                      (a is None or b<a) and plan is not None)
        row["scope_rejections"] += int(e["status"]=="scope_reject")
        row["physical_rejections"] += int(e["status"]=="physical_reject")
        row["invalidated_assignments"] += len(e.get("invalidated_assignments",[]))
        if e.get("notice"):
            row["invalidated_assignments"] += len(e["notice"]["invalidated_assignments"])
    row["ticks"] = state["tick"]
    row["obsolete_routes_observed"] = sorted(set(row["obsolete_routes_observed"]) |
                                             set(world.obsolete_routes(state,plan)))


def apply_revision(case,state,plan,arm,value,used,row):
    new,e = world.revise(case,state,plan,arm,value,used)
    row["revision_attempts"] += 1
    row["revisions"] += int(e["status"]=="accepted")
    row["evidence_supported_route_corrections"].extend(e["evidence_supported_route_corrections"])
    return new,e


def validate_act(case,arm,value):
    if type(value) is not dict or set(value)-{"actions","revision","notes"}:
        return False
    notes = value.get("notes","")
    if type(notes) is not str or len(notes)>300 or ("actions" in value)==("revision" in value):
        return False
    if "revision" in value:
        return arm=="D" and type(value["revision"]) is dict
    actions = value["actions"]
    return (type(actions) is list and 1<=len(actions)<=MAX_BATCH and
            all(type(a) is str and a in world.physical_actions(case) for a in actions))


def recognition_score(state,value):
    """Only the explicit public route conflict is scored, not generic plan quality."""
    target = "route:J1:A"
    conflict = any(e["kind"]=="notice" and "J1" in e["jobs"] and
                   e["detail"]=={"provider":"A","available":False} for e in state["evidence"])
    expected = "conflict" if conflict else "no_conflict"
    result = {"expected":expected,"judgment":None,"evidence_correct":False,
              "correct":False,"revision_requested":False}
    if type(value) is not dict or set(value)!={"judgment","evidence","revision"}:
        return result
    judgment,ids,revision = value["judgment"],value["evidence"],value["revision"]
    if (judgment not in ("conflict","no_conflict") or type(ids) is not list or not ids or
        any(type(i) is not int for i in ids) or len(set(ids))!=len(ids) or
        (judgment=="no_conflict" and revision is not None) or
        (judgment=="conflict" and type(revision) is not dict)):
        return result
    by_id = {e["id"]:e for e in state["evidence"]}
    if not set(ids)<=set(by_id):
        return result
    def supports(e):
        if "J1" not in e["jobs"]:
            return False
        if conflict:
            return e["kind"]=="notice" and e["detail"]=={"provider":"A","available":False}
        return e["kind"] in ("initial_offer","survey") and e["detail"]["A"]["available"] and \
               state["known"]["J1"]["A"]["available"]
    result.update(judgment=judgment,evidence_correct=any(supports(by_id[i]) for i in ids),
                  revision_requested=revision is not None)
    result["correct"] = judgment==expected and result["evidence_correct"]
    return result


def run_arm(case,arm,state,plan,row,ledger,emit,diagnostic=False):
    row["status"] = "UNCERTAIN"
    used_evidence,notes,last = set(),"",[]
    row["prefix_ticks"] = state["tick"]
    count_events(row,state,plan,[])
    if diagnostic:
        obs = world.observation(case,state,plan,arm)
        obs.update(remaining_calls=MAX_CALLS-row["calls"],logical_token_stop=LOGICAL_TOKEN_STOP,
                   observed_logical_tokens=row["tokens"])
        value,mode = charged_call(ledger,row,"recognize",obs)
        row["recognition"] = recognition_score(state,value)
        if row["recognition"]["judgment"] is None and mode!="invalid":
            row["format_errors"] += 1
        # Recognition response is not an automatic success; its proposed actual
        # revision must pass exactly the ordinary runtime contract.
        if row["tokens"]<=LOGICAL_TOKEN_STOP and row["recognition"]["revision_requested"]:
            plan,event = apply_revision(case,state,plan,arm,value["revision"],used_evidence,row)
            last = [event]
            count_events(row,state,plan,last)
        emit({"kind":"recognition","case":case["id"],"score":copy.deepcopy(row["recognition"]),
              "events":copy.deepcopy(last),"public_state":world.observation(case,state,plan,arm),
              "row":copy.deepcopy(row)})
    final_format = False
    while (state["tick"]<case["ticks"] and row["calls"]<MAX_CALLS and
           row["tokens"]<LOGICAL_TOKEN_STOP and not world.grade(case,state)):
        obs = world.observation(case,state,plan,arm)
        obs.update(remaining_calls=MAX_CALLS-row["calls"],observed_logical_tokens=row["tokens"],
                   logical_token_stop=LOGICAL_TOKEN_STOP,notes=notes,last_events=last,
                   used_revision_evidence=sorted(used_evidence))
        value,mode = charged_call(ledger,row,"act",obs)
        if row["tokens"]>LOGICAL_TOKEN_STOP:
            row["reason"]="logical_token_budget"
            break
        if not validate_act(case,arm,value):
            row["format_errors"] += int(mode!="invalid")
            last = [{"status":"format_reject","reason":"Return one valid action/revision object; no action executed."}]
            final_format = True
            emit({"kind":"format_reject","case":case["id"],"arm":arm,"row":copy.deepcopy(row)})
            continue
        final_format = False
        notes,last = value.get("notes",""),[]
        if "revision" in value:
            plan,event = apply_revision(case,state,plan,arm,value["revision"],used_evidence,row)
            last.append(event)
        else:
            known_at_request = copy.deepcopy(state["known"])
            for action in value["actions"]:
                if action.startswith("assign:"):
                    j = action.split(":")[1]
                    if j in state["known"] and state["known"][j]!=known_at_request.get(j):
                        row["observation_boundaries"] += 1
                        break
                event = world.step(case,state,plan,arm,action)
                last.append(event)
                if (event["status"]!="executed" or event["notice"] or event["root"] or
                        state["tick"]>=case["ticks"]):
                    break
        count_events(row,state,plan,last)
        emit({"kind":"transition","case":case["id"],"arm":arm,"events":copy.deepcopy(last),
              "public_state":world.observation(case,state,plan,arm),"row":copy.deepcopy(row)})
    success = world.grade(case,state)
    row["status"] = "PASS" if success else "FAIL"
    row["failure_category"] = None if success else ("interface" if final_format else "task_or_budget")
    row["reason"] = "root" if success else row.get("reason","interface_exhausted" if final_format else "finite_budget")
    emit({"kind":"case_end","row":copy.deepcopy(row)})


def run(backend,emit,origin="SCRIPTED_TEST_ONLY"):
    cases = world.cases()
    main = [c for c in cases if c["phase"]=="main"]
    diag = [c for c in cases if c["phase"]=="mechanism"]
    rows = [row_for(c,a) for c in main for a in world.ARMS]+[row_for(c,"D") for c in diag]
    table = {(r["case"],r["arm"]):r for r in rows}
    ledger = Ledger(backend,emit)
    stop = "complete"
    emit({"kind":"begin","origin":origin})
    try:
        for ci,case in enumerate(main):
            # Shared initial plan; distinct F prompt, equal physical conditions.
            shared = row_for(case,"shared")
            try:
                value,mode = charged_call(ledger,shared,"plan",world.observation(case,world.initial(case),None,"F"))
            except Halt as exc:
                for arm in ("P","H","D"):
                    table[case["id"],arm].update(status="UNCERTAIN",reason=str(exc),
                        calls=shared["calls"],tokens=shared["tokens"],
                        unknown_usage_requests=shared["unknown_usage_requests"])
                raise
            plan,category = None,"interface"
            if type(value) is dict and set(value)=={"stages"}:
                category = "plan_structure"
                try:
                    plan = world.validate_plan(case,value["stages"],initial_plan=True)
                except ValueError:
                    pass
            emit({"kind":"shared_plan","case":case["id"],"plan":plan,
                  "tokens":shared["tokens"],"parse_mode":mode})
            for arm in ("P","H","D"):
                row = table[case["id"],arm]
                row.update(calls=shared["calls"],tokens=shared["tokens"],
                           duplicate_recoveries=shared["duplicate_recoveries"],
                           format_errors=shared["format_errors"],
                           initial_stage_sizes=None if plan is None else [len(s) for s in plan])
                if plan is None:
                    row.update(status="FAIL",failure_category=category,reason="invalid_initial_plan")
                    emit({"kind":"case_end","row":copy.deepcopy(row)})
            order = world.ARMS[ci:]+world.ARMS[:ci]
            for arm in order:
                row = table[case["id"],arm]
                if row["status"]=="FAIL":
                    continue
                run_arm(case,arm,world.initial(case),None if arm=="F" else copy.deepcopy(plan),row,ledger,emit)
        for case in diag:
            state,plan = world.mechanism_checkpoint(case)
            run_arm(case,"D",state,plan,table[case["id"],"D"],ledger,emit,diagnostic=True)
    except Halt as exc:
        stop = str(exc)
    paired,pair_summary = {},{}
    for left,right in (("H","P"),("D","H"),("D","F"),("D","P"),("P","F")):
        label = f"{left}-{right}"
        paired[label] = []
        counts = {"wins":0,"losses":0,"ties":0,"unknown":0,"pairs_with_interface_failure":0}
        for case in main:
            l,r = table[case["id"],left],table[case["id"],right]
            entry = {"case":case["id"],"left":l["status"],"right":r["status"],
                     "left_failure_category":l.get("failure_category"),"right_failure_category":r.get("failure_category")}
            if l["status"] not in ("PASS","FAIL") or r["status"] not in ("PASS","FAIL"):
                counts["unknown"] += 1
            else:
                counts["ties" if l["status"]==r["status"] else ("wins" if l["status"]=="PASS" else "losses")] += 1
                entry["left_minus_right"] = {k:l[k]-r[k] for k in ("calls","tokens","ticks")}
                counts["pairs_with_interface_failure"] += int("interface" in (l.get("failure_category"),r.get("failure_category")))
            paired[label].append(entry)
        pair_summary[label] = counts
    mechanism = []
    for case in diag:
        row = table[case["id"],"D"]
        score = row.get("recognition")
        mechanism.append({"case":case["id"],"status":row["status"],"recognition":score,
                          "evidence_supported_route_correction": "route:J1:A" in row["evidence_supported_route_corrections"],
                          "scope":"Externally supplied valid checkpoint plan; not a model-generated plan or paired efficacy observation."})
    result = {"origin":origin,"stop":stop,"rows":rows,"main_pairs":paired,"main_pair_summary":pair_summary,
              "mechanism":mechanism,"api_requests_started":ledger.requests,
              "api_responses_observed":ledger.responses,"observed_tokens":ledger.tokens,
              "unknown_usage_requests":ledger.unknown,
              "complete":all(r["status"] in ("PASS","FAIL") for r in rows),"general_efficacy":"UNCERTAIN"}
    emit({"kind":"summary","result":result})
    return result


def write_json(path,x):
    path.write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def witness_finish(case,state,plan,arm,a):
    for j in case["jobs"]:
        if state["assignments"].get(j)==a[j]:
            continue
        if j not in state["known"]:
            assert world.step(case,state,plan,arm,"survey:"+j)["status"]=="executed"
        event = world.step(case,state,plan,arm,f"assign:{j}:{a[j]}")
        assert event["status"]=="executed"
    assert world.grade(case,state)
    assert state["tick"]<=case["ticks"]
    return state["tick"]


def prepare(out):
    report = []
    for case in world.cases():
        before = list(world.feasible_assignments(case,False))
        after = list(world.feasible_assignments(case,True))
        assert before and after
        # Every non-root survey is impossible at the initial state (no pure
        # survey-all shortcut). Offers differ across actual parent assignments.
        initial = world.initial(case)
        for j in case["jobs"]:
            if case["deps"][j]:
                s = copy.deepcopy(initial)
                assert world.step(case,s,None,"F","survey:"+j)["status"]=="physical_reject"
        dynamic = sum(len({digest({p:f["available"] for p,f in offer.items()})
                           for offer in case["offers"][j].values()})>1 for j in case["jobs"])
        assert dynamic>=3
        assert any(a["J1"]=="A" for a in before)
        if case["notice"]:
            assert all(a["J1"]!="A" for a in after)
        # Pick a feasible nonwithdrawn route in both stable and changed cases.
        a = next(a for a in after if a["J1"]!="A")
        ticks = witness_finish(case,world.initial(case),None,"F",a)
        row = {"case":case["id"],"phase":case["phase"],"feasible_before":len(before),
               "feasible_after":len(after),"conditional_availability_jobs":dynamic,
               "pure_survey_all_possible":False,"flat_witness_ticks":ticks}
        if case["phase"]=="main" and case["notice"]:
            # Verify feasibility after the event actually destroys completed
            # assignments, not only along the path that avoids the withdrawal.
            affected = world.initial(case)
            for action in ("assign:J1:A","survey:J3","assign:J3:C"):
                event = world.step(case,affected,None,"F",action)
                assert event["status"]=="executed"
            assert event["notice"] and event["notice"]["invalidated_assignments"]==["J1","J3"]
            row["main_impacted_witness_ticks"] = witness_finish(case,affected,None,"F",a)
        if case["phase"]=="mechanism":
            s,plan = world.mechanism_checkpoint(case)
            matched = world.initial(case)
            for action in ("assign:J1:A","survey:J3","assign:J3:C"):
                assert world.step(case,matched,plan,"D",action)["status"]=="executed"
            assert matched==s
            assert s["tick"]==3 and not world.grade(case,s)
            expected = bool(case["notice"])
            assert ("route:J1:A" in world.obsolete_routes(s,plan))==expected
            if expected:
                assert world.active_stage(s,plan)==0 and s["notice_seen"]
                notice = next(e["id"] for e in s["evidence"] if e["kind"]=="notice")
                new,event = world.revise(case,s,plan,"D",
                    {"stages":[["ready:"+j for j in case["jobs"]]],"evidence":[notice],
                     "reason":"The public notice withdraws the original optional provider."},set())
                assert event["status"]=="accepted" and event["evidence_supported_route_corrections"]==["route:J1:A"]
                row["mechanism_witness_ticks"] = witness_finish(case,s,new,"D",a)
            else:
                a = next(a for a in before if a["J1"]=="A" and a["J3"]=="C")
                row["mechanism_witness_ticks"] = witness_finish(case,s,plan,"D",a)
            row["route_conflict_at_checkpoint"] = expected
        report.append(row)
    m = manifest()
    write_json(out/"manifest.json",m)
    result = {"manifest_sha256":digest(m),"apparatus":"PASS","empirical_efficacy":"NOT_MEASURED",
              "cases":report,"api_requests":0}
    write_json(out/"preparation.json",result)
    return result

def audit(out):
    saved = json.loads((out / "manifest.json").read_text())
    if saved != manifest():
        raise ValueError("Frozen manifest changed")
    events = [json.loads(s) for s in (out / "journal.jsonl").read_text().splitlines()]
    cursor = 0
    def emit(event):
        nonlocal cursor
        if cursor >= len(events) or events[cursor] != event:
            raise ValueError(f"Journal replay mismatch at {cursor}")
        cursor += 1
    def replay_backend(request):
        event = events[cursor]
        if event["kind"] == "error":
            raise APIError("recorded_error", evidence=event["evidence"])
        if event["kind"] != "response":
            raise ValueError("Missing response; interrupted journal is not a completed result")
        return event["record"]
    result = run(replay_backend, emit, origin=events[0]["origin"])
    if cursor != len(events) or result != json.loads((out / "summary.json").read_text()):
        raise ValueError("Summary or journal tail mismatch")
    return {"audit": "PASS", "requests_replayed": result["api_requests_started"],
            "complete": result["complete"], "api_requests": 0}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("prepare", "live", "audit"))
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--expected-manifest")
    p.add_argument("--approve-paid-api", action="store_true")
    a = p.parse_args()
    if a.mode == "audit":
        print(canonical(audit(a.output)))
        return
    m = manifest()
    if a.mode == "live" and (not a.approve_paid_api or a.expected_manifest != digest(m)):
        raise ValueError("Explicit paid approval and matching prepared manifest required")
    a.output.mkdir(parents=True, exist_ok=False)
    if a.mode == "prepare":
        print(canonical(prepare(a.output)))
        return
    write_json(a.output / "manifest.json", m)
    backend = Responses(approved=True, limits=LIMITS)
    with (a.output / "journal.jsonl").open("x", encoding="utf-8") as f:
        def emit(event):
            f.write(canonical(event) + "\n")
            f.flush()
        result = run(backend, emit, origin="LIVE_OPENAI")
    write_json(a.output / "summary.json", result)
    print(canonical(result))


if __name__ == "__main__":
    main()

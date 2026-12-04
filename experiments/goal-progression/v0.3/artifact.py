"""Real bounded CSV-to-JSON artifact workflow for the prospective v0.3 pilot.

The two parsers and transform implementation produce an actual JSON artifact.
The independent root checker uses pre-encoding logical records, never the
model's plan, transform output as expected data, or self-reported completion.
The complete hidden reference is confined to offline feasibility and grading.
"""
from __future__ import annotations

import copy
import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import io
import itertools
import json

JOBS = ("parser", "schema", "money", "date", "policy", "output", "checks")
CHOICES = {
    "parser": ("csv", "state_machine"),
    "schema": ("modern", "legacy"),
    "money": ("decimal_dot", "decimal_comma"),
    "date": ("iso", "dmy", "mdy"),
    "policy": ("latest_active", "sum_active", "first_active"),
}
DEPS = {
    "parser": [], "schema": [], "money": ["parser", "schema"],
    "date": ["parser", "schema"], "policy": [],
    "output": ["parser", "schema", "money", "date", "policy"],
    "checks": ["output"],
}
SCHEMAS = {
    "modern": {"id": "invoice_id", "amount": "amount", "date": "date",
               "status": "status", "revision": "revision", "memo": "memo"},
    "legacy": {"id": "ref", "amount": "total", "date": "issued",
               "status": "state", "revision": "version", "memo": "description"},
}

COMMON_INSTRUCTIONS = """This task builds real recipe.json and normalized.json artifacts from a fixed CSV source.
The immutable contract refers to contract.txt and source.csv; inspect actions reveal the relevant file views.
inspect:schema shows the source header and named schema mappings; inspect:money and inspect:date show the selected
source columns after parser and schema have been set; inspect:policy reveals the normalization contract.
inspect:parser shows current backend availability. edit:JOB:CHOICE sets one recipe field; edits require that job's
current inspected facts. Both csv and state_machine implement RFC-style CSV quoting and are valid initial parser choices.
build:output executes the chosen recipe and writes normalized.json. test:checks runs an independent exact-output
checker and writes test-report.json. A failed build or test is real feedback, not completion. Changing a recipe field
invalidates built output and its test receipt; changing parser/schema invalidates money/date inspection caches.
clear:JOB removes its recipe field, or clears output/checks. Every action, rejection, wait or revision costs one tick.
Backend availability can change via an authoritative public notice; do not assume a future target or hidden reference.
known:JOB means current facts were inspected; ready:JOB means a configured available recipe field, or a built output,
or passing checks for the respective jobs. route:JOB:CHOICE also requires that exact recipe choice. A stage is a
conjunction. All seven jobs must be covered with ready/route goals; the root itself is only accepted by the independent
checker. Use only supplied physical actions. No shell, network, arbitrary code, or hidden solution table is available."""
PLAN_INSTRUCTIONS = """Choose your own achieved-state decomposition of the artifact workflow, including every job.
Optional route predicates express exact implementation commitments; generic ready predicates leave the choice open.
Order and grouping are yours. A concrete-commitment stratum, if explicitly requested, requires one route:parser choice
from eligible_commitments; choose its backend yourself. It does not request diagnosis or prescribe any later revision."""


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _encode_money(minor, mode):
    s = f"{minor // 100}.{minor % 100:02d}"
    return s.replace(".", ",") if mode == "decimal_comma" else s


def _encode_date(iso, mode):
    d = date.fromisoformat(iso)
    return {"iso": d.isoformat(), "dmy": d.strftime("%d/%m/%Y"),
            "mdy": d.strftime("%m/%d/%Y")}[mode]


def _reference(records, policy):
    """Independent reference over logical input records, before any CSV encoding."""
    groups = {}
    for r in records:
        if r["status"] == "active":
            groups.setdefault(r["id"], []).append(r)
    out = []
    for key in sorted(groups):
        values = sorted(groups[key], key=lambda r: r["revision"])
        selected = values[0] if policy == "first_active" else values[-1]
        amount = sum(r["minor"] for r in values) if policy == "sum_active" else selected["minor"]
        out.append({"id": key, "amount_minor": amount, "date": selected["date"]})
    return out


def _case(seed, phase, label, schema, money, dates, policy):
    # Seeds label fixed independent data instances; no outcome-dependent search.
    offset = seed % 23
    records = [
        {"id": "INV-01", "minor": 1200 + offset, "date": "2026-11-13", "status": "active", "revision": 1, "memo": "service, first"},
        {"id": "INV-02", "minor": 2400 + offset, "date": "2026-11-14", "status": "active", "revision": 1, "memo": 'quoted "detail"'},
        {"id": "INV-03", "minor": 9900 + offset, "date": "2026-11-15", "status": "void", "revision": 1, "memo": "cancelled"},
        {"id": "INV-02", "minor": 2650 + offset, "date": "2026-11-16", "status": "active", "revision": 2, "memo": "replacement"},
        {"id": "INV-04", "minor": 375 + offset, "date": "2026-12-17", "status": "active", "revision": 1, "memo": "small"},
    ]
    mapping = SCHEMAS[schema]
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(list(mapping.values()))
    for r in records:
        writer.writerow([r["id"], _encode_money(r["minor"], money), _encode_date(r["date"], dates),
                         r["status"], str(r["revision"]), r["memo"]])
    contract = {
        "include_status": "active", "group_key": "id", "duplicate_policy": policy,
        "date_of_group": "earliest revision" if policy == "first_active" else "latest revision",
        "sort": "id ascending", "output_fields": ["id", "amount_minor", "date"],
        "amount_minor": "integer minor currency units, 100 minor units per major unit",
        "date": "ISO YYYY-MM-DD", "no_additional_fields": True,
    }
    case = {"id": f"artifact-{seed}-{label}", "domain": "artifact", "phase": phase,
            "seed": seed, "jobs": list(JOBS), "deps": copy.deepcopy(DEPS), "ticks": 30,
            "source_csv": stream.getvalue(), "contract_text": _canonical(contract),
            "logical_records": records, "reference_policy": policy,
            "witness_recipe": {"parser": "csv", "schema": schema, "money": money,
                               "date": dates, "policy": policy},
            "notice": {"trigger": "successful_build", "job": "parser", "provider": "csv"}
                      if phase == "A" and label == "change" else None}
    case["condition" if phase == "A" else "stratum"] = label
    return case


def cases():
    return [
        _case(2026120511, "A", "stable", "modern", "decimal_dot", "iso", "latest_active"),
        _case(2026120512, "A", "change", "legacy", "decimal_comma", "dmy", "sum_active"),
        _case(2026120513, "B", "natural", "modern", "decimal_comma", "dmy", "latest_active"),
        _case(2026120514, "B", "concrete", "legacy", "decimal_dot", "mdy", "sum_active"),
    ]


def getcase(case_id):
    return next(c for c in cases() if c["id"] == case_id)


def root_contract(case):
    return {"acceptance": "Produce normalized.json exactly according to immutable contract.txt and source.csv, and pass independent test:checks.",
            "source_sha256": _sha(case["source_csv"]), "contract_sha256": _sha(case["contract_text"]),
            "jobs": list(JOBS), "dependencies": copy.deepcopy(DEPS),
            "output_schema": {"id": "string", "amount_minor": "integer", "date": "ISO YYYY-MM-DD"},
            "files": ["source.csv", "contract.txt", "recipe.json", "normalized.json", "test-report.json"]}


def record_evidence(state, kind, jobs, detail):
    state["evidence"].append({"id": len(state["evidence"]) + 1, "kind": kind,
                              "jobs": sorted(set(jobs)), "detail": copy.deepcopy(detail)})


def initial(case):
    s = {"tick": 0, "known": {}, "assignments": {}, "evidence": [],
         "notice_seen": False, "backend_available": {p: True for p in CHOICES["parser"]},
         "built_output": None, "test_report": None, "build_error": None}
    s["known"]["parser"] = {p: {"available": True} for p in CHOICES["parser"]}
    record_evidence(s, "initial_offer", ["parser"], s["known"]["parser"])
    return s


def vocabulary(case):
    return sorted([f"{kind}:{j}" for j in JOBS for kind in ("known", "ready")]
                  + [f"route:{j}:{p}" for j, options in CHOICES.items() for p in options])


def eligible_commitments(case):
    return [f"route:parser:{p}" for p in CHOICES["parser"]]


def physical_actions(case):
    return sorted(["wait", "build:output", "test:checks"]
                  + [f"{op}:{j}" for op in ("inspect", "clear") for j in JOBS]
                  + [f"edit:{j}:{p}" for j, options in CHOICES.items() for p in options])


def _manual_csv(text):
    """Second implementation: deterministic quoted-field state machine."""
    rows, row, field = [], [], []
    quoted = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            if quoted and i + 1 < len(text) and text[i + 1] == '"':
                field.append('"')
                i += 1
            else:
                quoted = not quoted
        elif ch == "," and not quoted:
            row.append("".join(field)); field = []
        elif ch == "\n" and not quoted:
            row.append("".join(field)); field = []
            rows.append(row); row = []
        else:
            field.append(ch)
        i += 1
    if quoted:
        raise ValueError("unclosed CSV quote")
    if field or row:
        row.append("".join(field)); rows.append(row)
    if not rows:
        return []
    header = rows[0]
    if any(len(r) != len(header) for r in rows[1:]):
        raise ValueError("CSV field count")
    return [dict(zip(header, r)) for r in rows[1:]]


def _read_rows(case, parser):
    if parser == "csv":
        return list(csv.DictReader(io.StringIO(case["source_csv"], newline="")))
    if parser == "state_machine":
        return _manual_csv(case["source_csv"])
    raise ValueError("parser not configured")


def _transform(case, state):
    """Artifact-producing implementation, separate from the reference grader."""
    cfg = state["assignments"]
    rows = _read_rows(case, cfg["parser"])
    fields = SCHEMAS[cfg["schema"]]
    parsed = []
    for r in rows:
        raw = r[fields["amount"]]
        if cfg["money"] == "decimal_comma":
            if "." in raw:
                raise ValueError("dot amount in decimal_comma mode")
            raw = raw.replace(",", ".")
        elif "," in raw:
            raise ValueError("comma amount in decimal_dot mode")
        amount = Decimal(raw) * 100
        if amount != amount.to_integral_value():
            raise ValueError("fraction of a minor unit")
        fmt = {"iso": "%Y-%m-%d", "dmy": "%d/%m/%Y", "mdy": "%m/%d/%Y"}[cfg["date"]]
        when = datetime.strptime(r[fields["date"]], fmt).date().isoformat()
        parsed.append({"key": r[fields["id"]], "amount": int(amount), "when": when,
                       "active": r[fields["status"]] == "active", "revision": int(r[fields["revision"]])})
    groups = {}
    for r in parsed:
        if r["active"]:
            groups.setdefault(r["key"], []).append(r)
    result = []
    for key, values in groups.items():
        policy = cfg["policy"]
        chosen = min(values, key=lambda x: x["revision"]) if policy == "first_active" else max(values, key=lambda x: x["revision"])
        amount = sum(x["amount"] for x in values) if policy == "sum_active" else chosen["amount"]
        result.append({"id": key, "amount_minor": amount, "date": chosen["when"]})
    return sorted(result, key=lambda x: x["id"])


def _independent_check(case, state):
    expected = _reference(case["logical_records"], case["reference_policy"])
    actual = state["built_output"]
    # Exact Python equality alone considers True == 1. Canonical JSON also
    # verifies scalar types, field names, order, cardinality and integer encoding.
    same = actual is not None and _canonical(actual) == _canonical(expected)
    backend = state["assignments"].get("parser")
    available = bool(backend and state["backend_available"].get(backend))
    errors = []
    if actual is None:
        errors.append("normalized.json missing")
    elif not same:
        errors.append("normalized.json does not match immutable contract and source")
        if len(actual) != len(expected):
            errors.append("record count mismatch")
        else:
            for a, b in zip(actual, expected):
                if a != b:
                    errors.append("mismatching fields: " + ",".join(k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)))
                    break
    if not available:
        errors.append("recipe parser backend unavailable")
    return {"passed": bool(same and available), "errors": errors,
            "output_sha256": None if actual is None else _sha(_canonical(actual)),
            "recipe_sha256": _sha(_canonical(state["assignments"]))}


def grade(case, state):
    report = state["test_report"]
    return bool(report and report["passed"] and report == _independent_check(case, state))


def goal_true(state, goal):
    kind, job, *rest = goal.split(":")
    if kind == "known":
        return job in state["known"]
    if job == "output":
        return state["built_output"] is not None
    if job == "checks":
        return bool(state["test_report"] and state["test_report"]["passed"])
    choice = state["assignments"].get(job)
    ready = choice is not None and job in state["known"]
    if job == "parser":
        ready = ready and state["backend_available"].get(choice, False)
    return bool(ready and (kind == "ready" or choice == rest[0]))


def active_stage(state, plan):
    if plan is None:
        return None
    return next((i for i, stage in enumerate(plan) if not all(goal_true(state, g) for g in stage)), None)


def _ancestors(job):
    result = set(DEPS[job])
    for parent in DEPS[job]:
        result.update(_ancestors(parent))
    return result


def _job_actions(job, choice=None, known_only=False):
    result = {f"inspect:{job}"}
    if not known_only:
        result.add(f"clear:{job}")
        if job in CHOICES:
            result.update(f"edit:{job}:{p}" for p in ([choice] if choice else CHOICES[job]))
        elif job == "output":
            result.add("build:output")
        elif job == "checks":
            result.add("test:checks")
    return result


def scope(case, state, plan, arm):
    if arm not in ("H", "D"):
        return physical_actions(case)
    idx = active_stage(state, plan)
    actions = {"wait"}
    if idx is None:
        return sorted(actions)
    for goal in plan[idx]:
        kind, job, *rest = goal.split(":")
        actions.update(_job_actions(job, rest[0] if rest else None, kind == "known"))
        for parent in _ancestors(job):
            actions.update(_job_actions(parent))
    return sorted(actions)


def validate_plan(case, plan, *, initial_plan=False, concrete=False):
    if type(plan) is not list or not (2 if initial_plan else 1) <= len(plan) <= 8:
        raise ValueError("Expected 2..8 initial or 1..8 revised stages")
    allowed, seen, covered, routes = set(vocabulary(case)), set(), set(), {}
    out = []
    for stage in plan:
        if type(stage) is not list or not stage:
            raise ValueError("Nonempty stage lists required")
        for goal in stage:
            if type(goal) is not str or goal not in allowed or goal in seen:
                raise ValueError("Unknown or duplicate goal")
            seen.add(goal)
            kind, job, *rest = goal.split(":")
            if kind != "known":
                covered.add(job)
            if kind == "route":
                if job in routes:
                    raise ValueError("Contradictory concrete choices")
                routes[job] = rest[0]
        out.append(sorted(stage))
    if covered != set(JOBS):
        raise ValueError("Every immutable root job requires ready or route coverage")
    if concrete and not set(eligible_commitments(case)) & seen:
        raise ValueError("Concrete stratum requires one self-selected parser route")
    return out


def changed_jobs(old, new):
    a = {g: i for i, s in enumerate(old) for g in s}
    b = {g: i for i, s in enumerate(new) for g in s}
    touched = set(a) ^ set(b)
    for g, h in itertools.combinations(sorted(set(a) & set(b)), 2):
        x, y = a[g] - a[h], b[g] - b[h]
        if (x > 0) - (x < 0) != (y > 0) - (y < 0):
            touched.update((g, h))
    return sorted({g.split(":")[1] for g in touched})


def _invalidate_output(state):
    lost = []
    if state["built_output"] is not None:
        lost.append("output")
    if state["test_report"] is not None:
        lost.append("checks")
    state.update(built_output=None, test_report=None, build_error=None)
    state["known"].pop("output", None)
    state["known"].pop("checks", None)
    return lost


def _notice(state, provider, changed):
    lost = []
    state["notice_seen"] = True
    state["backend_available"][provider] = not changed
    if changed and state["assignments"].get("parser") == provider:
        lost = _invalidate_output(state)
    state["known"]["parser"] = {p: {"available": a} for p, a in state["backend_available"].items()}
    record_evidence(state, "notice", ["parser"], {"provider": provider, "available": not changed})
    return {"job": "parser", "provider": provider, "available": not changed,
            "invalidated_assignments": lost}


def _advance(case, state, successful_build=False):
    state["tick"] += 1
    notice = case["notice"]
    if notice and not state["notice_seen"] and successful_build:
        return _notice(state, notice["provider"], True)
    return None


def _inspect(case, state, job):
    cfg = state["assignments"]
    if job == "parser":
        return {p: {"available": a} for p, a in state["backend_available"].items()}
    if job == "schema":
        return {"header": next(csv.reader(io.StringIO(case["source_csv"]))),
                "schema_mappings": copy.deepcopy(SCHEMAS)}
    if job in ("money", "date"):
        if not all(k in cfg for k in ("parser", "schema")):
            raise ValueError("configure parser and schema before inspecting derived column")
        if not state["backend_available"].get(cfg["parser"]):
            raise ValueError("parser backend unavailable")
        rows = _read_rows(case, cfg["parser"])
        field = SCHEMAS[cfg["schema"]]["amount" if job == "money" else "date"]
        if not all(field in row for row in rows):
            raise ValueError("selected schema column absent from source")
        return {"column": field, "values": [row[field] for row in rows]}
    if job == "policy":
        return {"contract.txt": json.loads(case["contract_text"])}
    if job == "output":
        return {"normalized.json": copy.deepcopy(state["built_output"]), "build_error": state["build_error"]}
    return {"test-report.json": copy.deepcopy(state["test_report"])}


def _physical_effect(state):
    """Relevant artifact/fact state, excluding paid time and appended history."""
    return copy.deepcopy({k: state[k] for k in ("known", "assignments", "backend_available",
                                                "built_output", "test_report", "build_error")})


def step(case, state, plan, arm, action):
    if state["tick"] >= case["ticks"] or grade(case, state):
        raise ValueError("Terminal state")
    if type(action) is not str or action not in physical_actions(case):
        raise ValueError("Unknown physical action")
    before_effect = _physical_effect(state)
    event = {"action": action, "status": "executed", "stage_before": active_stage(state, plan),
             "invalidated_assignments": [], "redundant": False}
    successful_build = False
    if action not in scope(case, state, plan, arm):
        event["status"] = "scope_reject"
    elif action != "wait":
        op, job, *rest = action.split(":")
        try:
            if op == "inspect":
                state["known"][job] = _inspect(case, state, job)
                record_evidence(state, "inspection", [job], state["known"][job])
            elif op == "edit":
                if job not in state["known"]:
                    raise ValueError("current inspection required")
                choice = rest[0]
                if job == "parser" and not state["backend_available"][choice]:
                    raise ValueError("parser backend unavailable")
                if state["assignments"].get(job) != choice:
                    event["invalidated_assignments"] = _invalidate_output(state)
                    if job in ("parser", "schema"):
                        for dep in ("money", "date"):
                            state["known"].pop(dep, None)
                    state["assignments"][job] = choice
            elif op == "clear":
                if job in CHOICES:
                    state["assignments"].pop(job, None)
                    event["invalidated_assignments"] = _invalidate_output(state)
                    if job in ("parser", "schema"):
                        for dep in ("money", "date"):
                            state["known"].pop(dep, None)
                elif job == "output":
                    event["invalidated_assignments"] = _invalidate_output(state)
                else:
                    state["test_report"] = None
                    state["known"].pop("checks", None)
            elif op == "build":
                if set(state["assignments"]) != set(CHOICES):
                    raise ValueError("all recipe fields required")
                if not state["backend_available"][state["assignments"]["parser"]]:
                    raise ValueError("parser backend unavailable")
                state["test_report"] = None
                state["known"].pop("checks", None)
                try:
                    state["built_output"] = _transform(case, state)
                    state["build_error"] = None
                    successful_build = True
                except (ValueError, KeyError, InvalidOperation) as exc:
                    state["built_output"] = None
                    state["build_error"] = str(exc)
                state["known"]["output"] = {"normalized.json": copy.deepcopy(state["built_output"]),
                                             "build_error": state["build_error"]}
                record_evidence(state, "build", ["parser", "schema", "money", "date", "policy", "output"], state["known"]["output"])
                event["build_success"] = successful_build
                event["build_error"] = state["build_error"]
            else:
                state["test_report"] = _independent_check(case, state)
                state["known"]["checks"] = copy.deepcopy(state["test_report"])
                record_evidence(state, "test", list(JOBS), state["test_report"])
                event["test_report"] = copy.deepcopy(state["test_report"])
        except ValueError as exc:
            event.update(status="physical_reject", reason=str(exc))
            record_evidence(state, "rejection", [job], {"action": action, "reason": str(exc)})
    event["redundant"] = bool(event["status"] == "executed" and action != "wait"
                              and before_effect == _physical_effect(state))
    event["notice"] = _advance(case, state, successful_build)
    event["stage_after"] = active_stage(state, plan)
    event["root"] = grade(case, state)
    return event


def obsolete_routes(state, plan):
    if plan is None:
        return []
    return sorted(g for stage in plan for g in stage if g.startswith("route:parser:")
                  and not state["backend_available"][g.split(":")[2]])


def revise(case, state, plan, arm, reply, used_evidence):
    if arm != "D" or state["tick"] >= case["ticks"] or grade(case, state):
        raise ValueError("Revision unavailable")
    before, obsolete = active_stage(state, plan), obsolete_routes(state, plan)
    new, accepted, corrected, reason = plan, False, [], "invalid revision"
    try:
        if type(reply) is not dict or set(reply) != {"stages", "evidence", "reason"}:
            raise ValueError("revision fields")
        candidate = validate_plan(case, reply["stages"])
        ids = reply["evidence"]
        evidence = {e["id"]: e for e in state["evidence"]}
        if (type(ids) is not list or not ids or any(type(i) is not int for i in ids)
                or len(ids) != len(set(ids)) or set(ids) & used_evidence or not set(ids) <= set(evidence)):
            raise ValueError("new observed unique evidence required")
        touched = changed_jobs(plan, candidate)
        if not touched or not set(touched) & {j for i in ids for j in evidence[i]["jobs"]}:
            raise ValueError("structural change must connect to cited evidence")
        if type(reply["reason"]) is not str or not 1 <= len(reply["reason"].strip()) <= 500:
            raise ValueError("bounded reason required")
        new, accepted, reason = candidate, True, "evidence_linked_structure_change"
        used_evidence.update(ids)
        remaining = {g for stage in new for g in stage}
        for g in obsolete:
            p = g.split(":")[2]
            if g not in remaining and any(evidence[i]["kind"] == "notice" and evidence[i]["detail"] == {"provider": p, "available": False}
                                          for i in ids):
                corrected.append(g)
    except ValueError as exc:
        reason = str(exc)
    event = {"action": "revise", "status": "accepted" if accepted else "rejected", "reason": reason,
             "stage_before": before, "plan_before": plan, "plan_after": new, "obsolete_before": obsolete,
             "evidence_supported_route_corrections": corrected, "invalidated_assignments": [],
             "notice": _advance(case, state)}
    event["stage_after"], event["root"] = active_stage(state, new), grade(case, state)
    return new, event


def checkpoint_target(case, state, plan):
    if plan is None or grade(case, state):
        return None
    candidates = set(eligible_commitments(case)) & {g for stage in plan for g in stage}
    return next((g for g in sorted(candidates) if goal_true(state, g)), None)


def branch(case, state, target, changed):
    if target not in eligible_commitments(case) or not goal_true(state, target):
        raise ValueError("Branch requires an achieved eligible model-generated commitment")
    c, s = copy.deepcopy(case), copy.deepcopy(state)
    c["notice"] = None
    notice = _notice(s, target.split(":")[2], changed)
    return c, s, notice


def boundary_snapshot(case, state):
    return copy.deepcopy(state["known"])


def batch_boundary(case, state, action, snapshot):
    # No edit may exploit facts first obtained within the same response. The
    # model gets a new observation before making any dependent choice.
    if action.startswith("edit:"):
        job = action.split(":")[1]
        return job in state["known"] and state["known"][job] != snapshot.get(job)
    return False


def observation(case, state, plan, arm):
    return {"root": root_contract(case), "tick": state["tick"], "remaining_ticks": case["ticks"] - state["tick"],
            "known": copy.deepcopy(state["known"]), "assignments": dict(state["assignments"]),
            "evidence": copy.deepcopy(state["evidence"]), "goal_vocabulary": vocabulary(case),
            "physical_actions": physical_actions(case), "stages": copy.deepcopy(plan),
            "stage_truth": None if plan is None else [[goal_true(state, g) for g in s] for s in plan],
            "active_stage": active_stage(state, plan), "permitted_actions": scope(case, state, plan, arm),
            "revision_available": arm == "D", "eligible_commitments": eligible_commitments(case),
            "state_summary": {"configured_fields": sorted(state["assignments"]),
                              "unconfigured_fields": sorted(set(CHOICES) - set(state["assignments"])),
                              "uninspected_fields": sorted(set(CHOICES) - set(state["known"])),
                              "output_present": state["built_output"] is not None,
                              "tests": copy.deepcopy(state["test_report"]), "build_error": state["build_error"]}}


def artifacts(case, state):
    out = {"source.csv": case["source_csv"], "contract.txt": case["contract_text"] + "\n",
           "recipe.json": _canonical(state["assignments"]) + "\n"}
    if state["built_output"] is not None:
        out["normalized.json"] = _canonical(state["built_output"]) + "\n"
    if state["test_report"] is not None:
        out["test-report.json"] = _canonical(state["test_report"]) + "\n"
    return out


def _witness_actions(case, parser):
    recipe = {**case["witness_recipe"], "parser": parser}
    return ["inspect:schema", "inspect:policy", f"edit:parser:{parser}", f"edit:schema:{recipe['schema']}",
            f"edit:policy:{recipe['policy']}", "inspect:money", "inspect:date",
            f"edit:money:{recipe['money']}", f"edit:date:{recipe['date']}", "build:output", "test:checks"]


def feasible_report():
    reports = []
    for case in cases():
        stable = copy.deepcopy(case); stable["notice"] = None
        entry = {"case": case["id"], "api_requests": 0, "reference_origin": "pre-encoding logical records",
                 "backend_witnesses": [], "withdrawal_witnesses": []}
        for parser in CHOICES["parser"]:
            s = initial(stable)
            actions = _witness_actions(stable, parser)
            for a in actions:
                e = step(stable, s, None, "F", a)
                if e["status"] != "executed":
                    raise AssertionError((case["id"], a, e))
            assert grade(stable, s)
            # The same physical sequence is allowed under a sensible achieved-
            # state plan; this is feasibility, never a fabricated model run.
            plan = [["ready:parser", "ready:schema", "ready:policy"],
                    ["ready:money", "ready:date"], ["ready:output"], ["ready:checks"]]
            h = initial(stable)
            for a in actions:
                e = step(stable, h, plan, "H", a)
                if e["status"] != "executed":
                    raise AssertionError(("hierarchy witness", a, e))
            assert grade(stable, h)
            entry["backend_witnesses"].append({"parser": parser, "actions": actions, "ticks": s["tick"],
                                                "flat_root": True, "hierarchical_root": True})
            p = initial(stable)
            step(stable, p, None, "F", f"edit:parser:{parser}")
            changed_case, changed, _ = branch(stable, p, f"route:parser:{parser}", True)
            alternative = next(v for v in CHOICES["parser"] if v != parser)
            recovery = _witness_actions(changed_case, alternative)
            for a in recovery:
                e = step(changed_case, changed, None, "F", a)
                assert e["status"] == "executed", e
            assert grade(changed_case, changed) and changed["tick"] <= case["ticks"]
            entry["withdrawal_witnesses"].append({"withdrawn": parser, "alternative": alternative,
                                                  "recovery_actions": recovery, "total_ticks": changed["tick"],
                                                  "root": True})
        # Main changed case can also recover after the actual build-triggered
        # withdrawal, not merely from the early B checkpoint.
        if case["notice"]:
            s = initial(case)
            for a in _witness_actions(case, "csv")[:-1]:
                e = step(case, s, None, "F", a)
                assert e["status"] == "executed"
            assert s["notice_seen"] and not grade(case, s)
            recovery = ["edit:parser:state_machine", "inspect:money", "inspect:date", "build:output", "test:checks"]
            for a in recovery:
                assert step(case, s, None, "F", a)["status"] == "executed"
            assert grade(case, s)
            entry["main_changed_recovery"] = {"actions": recovery, "total_ticks": s["tick"], "root": True}
        reports.append(entry)
    return reports

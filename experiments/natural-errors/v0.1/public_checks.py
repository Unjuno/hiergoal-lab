# SPDX-License-Identifier: Apache-2.0
"""One-step public validation, with no model, hierarchy policy or private probes.

Scheduling constraints are checked directly below. Code and data reuse the
existing public Task predicates, so this is NOT an independent final grader.
Only changed domain fields/stages are checked; untouched unfinished work is
allowed. Certificates check their own published claims, not prerequisite truth.
A rejection is evidence about a proposal, never simulated model recovery.
"""
from __future__ import annotations

import copy
import json

from hiergoal.study_tasks import Task, _groups_shape, _rows_shape

STAGES = {"base", "adjusted", "total"}


def _same(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def _schedule(entries, environment, emit):
    jobs = {j["task_id"]: j for j in environment["jobs"]}
    assignments = {a["task_id"]: a for a in entries}
    intervals = []
    for ident, a in assignments.items():
        job, start, resource = jobs[ident], a["start"], a["resource"]
        end = start + job["duration"]
        witness = f"{ident} {resource}[{start},{end})"
        if resource not in job["resources"]:
            emit("assignments", f"{witness}: resource not in {job['resources']}")
        if not (0 <= start < environment["horizon"] and job["release"] <= start and end <= job["deadline"]):
            emit("assignments", f"{witness}: outside release/deadline/horizon constraints")
        for other, other_resource, left, right in intervals:
            if resource == other_resource and start < right and left < end:
                emit("resources", f"{witness}: overlaps {other} {resource}[{left},{right})")
        for block in environment["unavailable"]:
            if resource == block["resource"] and start < block["end"] and block["start"] < end:
                emit("resources", f"{witness}: overlaps unavailable [{block['start']},{block['end']})")
        intervals.append((ident, resource, start, end))
    for edge in environment["precedence"]:
        earlier, later = edge["before"], edge["after"]
        earliest = assignments[earlier]["start"] + jobs[earlier]["duration"] + edge["lag"]
        if assignments[later]["start"] < earliest:
            emit("precedence", f"{later} starts {assignments[later]['start']}, before {earlier} finish + lag = {earliest}")


def check_patch(public_spec: dict, before: dict, patch: dict) -> dict:
    """Validate a replacement-field patch against the same public environment.

    ``patch`` is the contents of an action's patch key, not the action envelope.
    Public specifications are trusted task contracts; malformed specifications
    raise rather than silently passing. Scheduling lists are atomic schedules.
    Time uses the contract's integer slots (60 seconds per slot).
    """
    result = {"schema_errors": [], "domain_errors": [], "accepted": False,
              "coverage": "Whole artifact shape; changed domain fields only; public code/data predicates; direct scheduling constraints; certificate claims only."}

    def error(kind, component, gate, reason):
        result[kind].append({"component": component, "gate": gate, "reason": reason})

    if type(before) is not dict or type(patch) is not dict or not patch:
        error("schema_errors", "root", "artifact", "before and nonempty patch must be objects")
        return result
    expected = set(public_spec["solution_shape"])
    if not set(patch).issubset(expected):
        error("schema_errors", "root", "artifact", "Patch contains undeclared artifact fields")
    after = {**copy.deepcopy(before), **copy.deepcopy(patch)}
    if set(after) != expected:
        error("schema_errors", "root", "artifact", "Artifact fields differ from the published shape")
    if result["schema_errors"]:
        return result
    components = public_spec.get("component_contracts")
    if components:
        specs = [(cid, contract, public_spec["environment"]["components"][cid])
                 for cid, contract in components.items()]
    else:
        specs = [("root", public_spec, public_spec["environment"])]
    prepared = []
    for cid, contract, environment in specs:
        family = contract["family"]
        if family not in {"code_repair", "data_transform", "scheduling"}:
            raise ValueError("Unsupported public task family")
        fields = STAGES if family == "code_repair" else set(contract["solution_shape"])
        if components:
            local = {f: after[f"{cid}_{f}"] for f in fields}
            old = {f: before.get(f"{cid}_{f}") for f in fields}
            if family == "code_repair":
                local, old = {"expressions": local}, {"expressions": old}
        else:
            local, old = after, before
        emit_schema = lambda gate, reason: error("schema_errors", cid, gate, reason)
        if family == "code_repair":
            expressions = local.get("expressions")
            if (type(expressions) is not dict or set(expressions) != STAGES
                    or any(type(v) is not str for v in expressions.values())):
                emit_schema("expressions", "Expected exactly base, adjusted, total expression strings")
                continue
            old_expressions = old.get("expressions") if type(old.get("expressions")) is dict else {}
            changed = {s for s in STAGES if not _same(expressions[s], old_expressions.get(s))}
        else:
            changed = {f for f in fields if not _same(local[f], old.get(f))}
            if family == "data_transform":
                for field, valid in (("rows", _rows_shape(local["rows"])),
                                     ("aggregates", _groups_shape(local["aggregates"])),
                                     ("report", type(local["report"]) is str)):
                    if not valid:
                        emit_schema(field, "Invalid published field shape or primitive type")
            else:
                entries, jobs = local["assignments"], environment["jobs"]
                valid = type(entries) is list and len(entries) == len(jobs)
                valid = valid and all(type(a) is dict and set(a) == {"task_id", "resource", "start"}
                                      and type(a["task_id"]) is str and type(a["resource"]) is str
                                      and type(a["start"]) is int for a in entries)
                valid = valid and {a["task_id"] for a in entries} == {j["task_id"] for j in jobs}
                if not valid:
                    emit_schema("assignments", "Expected each published job exactly once, string resource and integer start")
        prepared.append((cid, contract, environment, local, changed))
    for gate in public_spec.get("certification_gates", []):
        value = after[gate]
        valid = (type(value) is dict and set(value) == {"environment_revision", "checked_gates"}
                 and type(value["environment_revision"]) is int and value["environment_revision"] >= 0
                 and type(value["checked_gates"]) is list and all(type(v) is str for v in value["checked_gates"]))
        if not valid:
            error("schema_errors", gate.split("_", 1)[0], gate, "Invalid certificate shape")
    if result["schema_errors"]:
        return result
    for cid, contract, environment, local, changed in prepared:
        emit = lambda gate, reason: error("domain_errors", cid, gate, reason)
        if contract["family"] == "scheduling":
            if "assignments" in changed:
                _schedule(local["assignments"], environment, emit)
        elif changed:
            if contract["family"] == "data_transform" and "rows" in changed:
                ids = [r["record_id"] for r in local["rows"]]
                if ids != sorted(ids):
                    emit("rows", f"record_id order {ids} differs from required lexical order")
            grades = Task(contract, environment).grade(local, hidden=False)
            for gate in sorted(changed):
                if not grades[gate]["passed"]:
                    emit(gate, grades[gate]["message"])
    for gate in public_spec.get("certification_gates", []):
        cid = gate.split("_", 1)[0]
        expected_claim = {"environment_revision": public_spec["environment"]["component_revisions"][cid],
                          "checked_gates": public_spec["dependencies"][gate]}
        if not _same(after[gate], before.get(gate)) and not _same(after[gate], expected_claim):
            error("domain_errors", cid, gate, "Certificate revision or listed gates differ from public contract")
    result["accepted"] = not result["domain_errors"]
    return result

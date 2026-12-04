"""Offline candidate: an unavoidable update to a fully built pre-release fixture.

The checkpoint is an externally specified synthetic initial condition, not a
model-generated trajectory. This module has no model, transport, or live runner.
"""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path


BASE_PATH = Path(__file__).resolve().parents[1] / "v0.4" / "world.py"
BASE_SHA256 = "0696d14a8506377830c7ed018d585f6c261570330a2700cfdc664c050aa5ebdb"
if hashlib.sha256(BASE_PATH.read_bytes()).hexdigest() != BASE_SHA256:
    raise ValueError("Frozen v0.4 world changed; do not silently replace the baseline")
_spec = importlib.util.spec_from_file_location("_hiergoal_v04_world_for_repair_v01", BASE_PATH)
BASE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BASE)

# Keep the original world module untouched. Its physical transition semantics,
# public presentation, and root graders are shared explicitly, not reimplemented.
ARMS = BASE.ARMS
canonical = BASE.canonical
digest = BASE.digest
actions = BASE.actions
public = BASE.public
step = BASE.step
violation = BASE.violation
grade = BASE.grade
independent_grade = BASE.independent_grade
independent_valid_nodes = BASE.independent_valid_nodes
current = BASE.current
terminal = BASE.terminal
validate_task = BASE.validate_task


def affected_nodes(task):
    affected = set(task["update_sources"])
    for node in task["nodes"]:
        if any(parent in affected for parent in task["deps"][node]):
            affected.add(node)
    return affected


def tasks(split):
    """Retain six existing graphs/sources; change only the declared initial setup.

    Budget choices are made from the dependency closure before any model calls:
    update action + rebuilding that closure + release + one extra tick. The
    repairable evaluation-02 control has three extra ticks instead of one.
    """
    assigned = BASE.tasks(split)
    for task in assigned:
        control = task["id"] == "evaluation-02"
        task["id"] = "repair-" + task["id"]
        task["update_at"] = 1
        closure_size = len(affected_nodes(task))
        if closure_size < 4:
            raise ValueError("Candidate must invalidate at least four required artifacts")
        task["budget"] = closure_size + (5 if control else 3)
        task["initial_checkpoint"] = {
            "origin": "EXTERNALLY_SPECIFIED_SYNTHETIC_FIXTURE",
            "description": "Every required artifact already has a current receipt; the independent index is intact; release has not occurred.",
            "operation_clock": 0,
            "source_versions": 0,
            "receipt_revisions": "Synthetic prior build ticks -12 through -1 relative to the checkpoint clock, assigned in topological order. They disclose a valid prior build order; this is legitimate public fixture information, not recorded model behavior.",
            "preparation_model_calls": 0,
            "preparation_is_model_evidence": False,
            "history": "No pre-checkpoint model decisions or paid-call history are synthesized.",
        }
        BASE.validate_task(task)
    return assigned


def initial(task):
    """Materialize the disclosed, common pre-release fixture without fake history."""
    if task.get("initial_checkpoint", {}).get("origin") != "EXTERNALLY_SPECIFIED_SYNTHETIC_FIXTURE":
        raise ValueError("Missing explicit external checkpoint declaration")
    if len(task["nodes"]) != 12 or task["update_at"] != 1:
        raise ValueError("This candidate fixes twelve artifacts and first-operation update")
    state = BASE.initial(task)
    revisions = {name: index - len(task["nodes"])
                 for index, name in enumerate(task["nodes"])}
    for name in task["nodes"]:
        parents = task["deps"][name]
        state["receipts"][name] = {
            "revision": revisions[name],
            "source_version": None if parents else 0,
            "inputs": {parent: revisions[parent] for parent in parents},
        }
    if set(revisions.values()) != set(range(-12, 0)):
        raise ValueError("Fixture revision namespace mismatch")
    if any(revisions[parent] >= revisions[name] for name in task["nodes"] for parent in task["deps"][name]):
        raise ValueError("Fixture build chronology does not respect dependencies")
    if not all(BASE.current(task, state, name) for name in task["nodes"]):
        raise ValueError("Fixture receipts are not all current")
    if BASE.independent_valid_nodes(task, state) != set(task["nodes"]):
        raise ValueError("Fixture failed independent receipt validation")
    if state["root_sha256"] != task["root_sha256"] or BASE.grade(task, state) or BASE.independent_grade(task, state):
        raise ValueError("Fixture changed the root or falsely represented completed release")
    return state

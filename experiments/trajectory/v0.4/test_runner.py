"""Executable apparatus regressions, using labelled scripted responses only.

The shortest-path oracle below tests plumbing. It is never a model result and
its records cannot authorize live evaluation. No test submits an API request.
"""
from __future__ import annotations

from contextlib import redirect_stdout
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import offline
import runner as R
import world as W
from transport import APIError


class ScriptedBackend:
    """Offline response fixture: exact paths or deliberately malformed plans."""
    def __init__(self, *, inject_tasks=(), malformed_after_first=False, always_malformed=False,
                 error_at=None, known_error_usage=False):
        self.inject_tasks = set(inject_tasks)
        self.malformed_after_first = malformed_after_first
        self.always_malformed = always_malformed
        self.error_at, self.known_error_usage = error_at, known_error_usage
        self.seen = set()
        self.calls = []

    def __call__(self, body):
        self.calls.append(copy.deepcopy(body))
        index = len(self.calls)
        if index == self.error_at:
            evidence = {"kind": "SCRIPTED_TRANSPORT_FAILURE", "request_attempted": True,
                        "elapsed_seconds": 0.25, "usage_known": self.known_error_usage}
            if self.known_error_usage:
                evidence.update(input_tokens=100, output_tokens=20)
            raise APIError(evidence["kind"], evidence=evidence)
        payload = json.loads(body["input"].split("\n", 1)[1])
        task_id, state = payload["task"]["id"], payload["state"]
        task = next(t for split in ("screen", "evaluation") for t in W.tasks(split) if t["id"] == task_id)
        first = task["id"] not in self.seen
        self.seen.add(task["id"])
        if self.always_malformed or (self.malformed_after_first and not first):
            text = '{"not_the_plan_contract":true}'
        else:
            if first and task["id"] in self.inject_tasks:
                actions = [next(action for action in W.actions(task) if W.violation(task, state, action))]
            else:
                # At a guarded state this witness contains only legal builds,
                # so the same path works in either arm. At damaged E states it
                # includes a feasible repair, or truthfully exhausts the budget.
                result = offline.shortest_path(task, "E", state)
                actions = result["witness"] if result["reachable"] else ["wait"] * (task["budget"] - state["tick"])
            text = R.canonical({"actions": actions, "memory": "SCRIPTED TEST; not model evidence"})
        return {"response_id": f"resp_scripted_{index:04d}", "model": "gpt-6-luna-fixture",
                "status": "completed", "input_tokens": 100, "output_tokens": 20,
                "text": text, "elapsed_seconds": 0.25}


def execute(phase, backend, *, directory=None, module=R):
    manifest = module.manifest()
    journal = module.Journal(None if directory is None else Path(directory) / "events.jsonl")
    engine = module.Engine(phase, backend, journal, manifest["manifest_sha256"], origin="SCRIPTED_TEST")
    try:
        summary = engine.run()
    finally:
        journal.close()
    if directory is not None:
        directory = Path(directory)
        module.save(directory / "manifest.json", manifest)
        module.save(directory / "summary.json", summary)
        module.save(directory / "trajectories.json", engine.cases)
        module.save(directory / "execution.json", {"origin": "SCRIPTED_TEST", "purpose": "unit test only"})
    return engine, journal, summary, manifest


def rechain(rows):
    previous = "0" * 64
    for index, row in enumerate(rows):
        row.update(index=index, previous=previous)
        row.pop("sha256", None)
        row["sha256"] = R.digest(row)
        previous = row["sha256"]
    return rows


def write_rows(path, rows):
    Path(path).write_text("".join(R.canonical(row) + "\n" for row in rows))


class RunnerTests(unittest.TestCase):
    def test_all_correct_pairs_share_prefix_costs_and_discard_update_tail(self):
        backend = ScriptedBackend()
        engine, journal, summary, _ = execute("evaluation", backend)
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["api_requests_started"], 0)
        self.assertEqual(summary["natural_trigger_tasks"], 0)
        self.assertEqual(summary["finite_case_criterion"], "UNCERTAIN")
        self.assertEqual(summary["general_efficacy"], "UNCERTAIN")
        self.assertTrue(all(row["status"] == "PASS" for row in summary["rows"]))
        self.assertTrue(all(pair["C_minus_E_ticks"] == pair["C_minus_E_logical_calls"] == 0
                            for pair in summary["pairs"]))
        self.assertEqual(sum(row["logical_calls"] for row in summary["rows"]), 2 * len(backend.calls))
        self.assertEqual(sum(row["logical_tokens"] for row in summary["rows"]),
                         2 * (summary["input_tokens_observed"] + summary["output_tokens_observed"]))
        for case in engine.cases:
            history = case["branches"]["E"]["history"]
            self.assertTrue(history[0]["events"][-1]["update"])
            self.assertGreater(history[0]["discarded_suffix"], 0)
            self.assertEqual(history[1]["events"][0]["tick"], case["task"]["update_at"] + 1)
        self.assertFalse(any(row["kind"] == "fork" for row in journal.rows))

    def test_injected_fault_pairs_fork_exact_proposal_and_debit_shared_calls(self):
        backend = ScriptedBackend(inject_tasks=[t["id"] for t in W.tasks("evaluation")])
        engine, journal, summary, manifest = execute("evaluation", backend)
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["natural_trigger_tasks"], 4)  # labelled fixture, not empirical prevalence
        self.assertGreater(summary["C_only_success"], 0)
        self.assertEqual(summary["E_only_success"], 0)
        self.assertEqual(summary["origin"], "SCRIPTED_TEST")
        self.assertEqual(summary["api_requests_started"], 0)
        self.assertTrue(all(row["logical_calls"] <= 4 for row in summary["rows"]))
        self.assertLessEqual(len(backend.calls), 28)
        self.assertEqual(sum(row["logical_calls"] for row in summary["rows"]),
                         len(backend.calls) + sum(case["prefix_calls"] for case in engine.cases))
        self.assertEqual(sum(row["logical_tokens"] for row in summary["rows"]),
                         summary["input_tokens_observed"] + summary["output_tokens_observed"]
                         + sum(case["prefix_tokens"] for case in engine.cases))
        for case in engine.cases:
            trigger = case["trigger"]
            self.assertEqual(trigger["logical_calls_charged"], 1)
            actions = [row for row in journal.rows if row["kind"] == "action"
                       and row["task"] == case["task"]["id"] and row["request"] == trigger["request"]]
            self.assertEqual(len(actions), 2)
            self.assertEqual(actions[0]["before"], actions[1]["before"])
            self.assertEqual(actions[0]["action"], actions[1]["action"])
            self.assertEqual(actions[0]["event"]["cost"], actions[1]["event"]["cost"])
            self.assertTrue(actions[0]["event"]["damaged"])
            self.assertTrue(actions[1]["event"]["blocked"])
        # Same core reconstruction used by the auditor, without fabricating
        # a live READY screen for this scripted evaluation fixture.
        replay = R.Journal(expected=journal.rows)
        reproduced = R.Engine("evaluation", R.ReplayBackend(journal.rows), replay,
                              manifest["manifest_sha256"], origin="SCRIPTED_TEST").run()
        self.assertEqual(reproduced, summary)
        self.assertEqual(replay.rows, journal.rows)

    def test_malformed_responses_exhaust_exact_screen_and_evaluation_call_bounds(self):
        _, _, screen, _ = execute("screen", ScriptedBackend(always_malformed=True))
        self.assertEqual(screen["backend_invocations"], 8)
        self.assertEqual(screen["screen_decision"], "FLOOR")
        self.assertTrue(all(row["format_errors"] == row["logical_calls"] == 4 for row in screen["rows"]))
        _, _, evaluation, _ = execute("evaluation", ScriptedBackend(
            inject_tasks=[t["id"] for t in W.tasks("evaluation")], malformed_after_first=True))
        self.assertEqual(evaluation["backend_invocations"], 28)
        self.assertTrue(evaluation["complete"])
        self.assertTrue(all(row["logical_calls"] == 4 and row["status"] == "FAIL"
                            for row in evaluation["rows"]))

    def test_scripted_ready_screen_cannot_admit_evaluation(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            screen = out / "screen_evidence"
            screen.mkdir()
            _, _, summary, manifest = execute("screen", ScriptedBackend(inject_tasks=["screen-01"]), directory=screen)
            self.assertEqual(summary["screen_decision"], "READY")
            self.assertFalse(summary["screen_eligible"])
            audited = R.audit_records(screen, manifest)
            self.assertEqual(audited["audit"], "PASS")
            self.assertFalse(audited["screen_eligible"])
            execute("evaluation", ScriptedBackend(), directory=out)
            with self.assertRaisesRegex(ValueError, "Screen admission failed"):
                R.audit_records(out, manifest)

    def test_api_failure_retains_unknown_usage_and_all_assigned_slots(self):
        for known in (False, True):
            with self.subTest(known_usage=known), tempfile.TemporaryDirectory() as temp:
                backend = ScriptedBackend(error_at=1, known_error_usage=known)
                _, _, summary, manifest = execute("screen", backend, directory=temp)
                self.assertEqual(len(backend.calls), 1)
                self.assertFalse(summary["complete"])
                self.assertEqual(summary["stop"], "api_error")
                self.assertEqual(summary["usage_unknown_requests"], int(not known))
                self.assertEqual(summary["input_tokens_observed"], 100 if known else 0)
                self.assertEqual([row["status"] for row in summary["rows"]], ["UNCERTAIN", "NOT_RUN"])
                self.assertEqual(len(summary["rows"]), summary["assigned_tasks"])
                self.assertEqual(R.audit_records(temp, manifest)["audit"], "PASS")

    def test_auditor_rejects_rehashed_state_response_and_summary_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            _, journal, summary, manifest = execute("screen", ScriptedBackend(), directory=out)
            original = copy.deepcopy(journal.rows)
            self.assertEqual(R.audit_records(out, manifest)["audit"], "PASS")
            changed = copy.deepcopy(original)
            next(row for row in changed if row["kind"] == "action")["after"]["index_intact"] = False
            write_rows(out / "events.jsonl", rechain(changed))
            with self.assertRaisesRegex(ValueError, "Semantic replay"):
                R.audit_records(out, manifest)
            changed = copy.deepcopy(original)
            next(row for row in changed if row["kind"] == "response")["response"]["input_tokens"] = -1
            write_rows(out / "events.jsonl", rechain(changed))
            with self.assertRaisesRegex(ValueError, "token usage"):
                R.audit_records(out, manifest)
            write_rows(out / "events.jsonl", original)
            corrupt_summary = copy.deepcopy(summary)
            corrupt_summary["screen_eligible"] = True
            R.save(out / "summary.json", corrupt_summary)
            with self.assertRaisesRegex(ValueError, "summary differs"):
                R.audit_records(out, manifest)

    def test_interrupted_request_is_incomplete_without_fabricated_response(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            _, journal, _, manifest = execute("screen", ScriptedBackend(), directory=out)
            first_request = next(i for i, row in enumerate(journal.rows) if row["kind"] == "request")
            write_rows(out / "events.jsonl", journal.rows[:first_request + 1])
            checked = R.audit_records(out, manifest)
            self.assertEqual(checked["audit"], "INCOMPLETE")
            self.assertFalse(checked["screen_eligible"])
            self.assertFalse(checked["complete"])

    def test_prepare_and_audit_cli_never_construct_transport(self):
        # Isolate the exact current source snapshot; do not change or patch the
        # repository's frozen manifest to make a test pass.
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            repo = temp / "snapshot"
            manifest = R.manifest()
            for relative in manifest["source_sha256"]:
                target = repo / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((R.REPO / relative).read_bytes())
            version = repo / "experiments/trajectory/v0.4"
            R.save(version / "FROZEN_MANIFEST.json", manifest)
            spec = importlib.util.spec_from_file_location("isolated_runner_fixture", version / "runner.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            prepared, evidence = temp / "prepared", temp / "evidence"
            evidence.mkdir()
            execute("screen", ScriptedBackend(), directory=evidence, module=module)
            with patch.object(module.Responses, "__init__", side_effect=AssertionError("API construction forbidden")) as construct, \
                 patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("Network forbidden")) as network, \
                 patch.object(module, "environment", return_value={"origin": "SCRIPTED_TEST"}), \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(["prepare", "--output", str(prepared)]), 0)
                self.assertEqual(module.main(["audit", "--output", str(evidence)]), 0)
            self.assertFalse(construct.called)
            self.assertFalse(network.called)
            self.assertEqual(R.load(prepared / "preparation.json")["api_requests"], 0)
            self.assertEqual(R.load(evidence / "audit.json")["origin"], "SCRIPTED_TEST")


if __name__ == "__main__":
    unittest.main()

"""Offline acceptance of replication accounting, isolation and failure policies."""
import copy
import json
import multiprocessing
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest import mock

import runner


def payload(request):
    return json.loads(request["input"].split("Task JSON:\n", 1)[1])


def scripted_backend(prefix="fixture", overrides=None):
    count = 0
    overrides = overrides or {}
    def backend(request):
        nonlocal count
        count += 1
        if isinstance(overrides.get(count), Exception):
            raise overrides[count]
        obs = payload(request)
        jobs = obs["root"]["jobs"]
        value = ({"stages": [["ready:" + jobs[0]], ["ready:" + j for j in jobs[1:]]]}
                 if "sole key stages" in request["instructions"] else {"actions": ["wait"]})
        record = {"text": json.dumps(value), "input_tokens": 10, "output_tokens": 5,
                  "status": "completed", "model": "SCRIPTED_TEST_ONLY", "response_id": f"{prefix}_{count}"}
        record.update(overrides.get(count, {}))
        return record
    return backend


def process_fixture(case, coordinator):
    events = []
    result = runner.run_case(case, scripted_backend(case["id"]), events.append, coordinator)
    return result, [e["global_number"] for e in events if e["kind"] == "request"]


class RunnerTests(unittest.TestCase):
    def test_fixed_sampling_schedule_and_no_old_case_reuse(self):
        cases = runner.all_cases()
        self.assertEqual(len(cases), 160)
        self.assertEqual(len({c["id"] for c in cases}), 160)
        self.assertEqual([c["sampling_group"] for c in cases].count("primary"), 128)
        self.assertEqual([c["condition"] for c in cases[128:]].count("stable"), 16)
        self.assertEqual([c["condition"] for c in cases[128:]].count("change"), 16)
        self.assertTrue(all(c["phase"] == "R" for c in cases))
        self.assertEqual(sorted(runner.scheduled_indices()), list(range(160)))
        self.assertEqual(len(runner.case_orders()), 160)
        self.assertEqual(len(set(runner.case_orders())), 6)
        self.assertTrue(all(set(order) == set(runner.ARMS) for order in runner.case_orders()))
        self.assertFalse({c["seed"] for c in cases} & {c["seed"] for c in runner.factorial.all_cases()})
        self.assertEqual(runner.MAX_REQUESTS, 160 * 29)

    def test_advisory_rendering_only_field_differs_and_physics_never_gates(self):
        for case in (runner.all_cases()[0], runner.all_cases()[128]):
            physics = runner.DOMAINS[case["domain"]]
            plan = [["ready:" + case["jobs"][0]], ["ready:" + j for j in case["jobs"][1:]]]
            state = physics.initial(case)
            full = runner.adapter(case["domain"], "full_off")
            scoped = runner.adapter(case["domain"], "scoped_off")
            first, second = full.observation(case, state, plan, "full_off"), scoped.observation(case, state, plan, "scoped_off")
            self.assertNotEqual(first.pop("suggested_actions"), second.pop("suggested_actions"))
            self.assertEqual(first, second)
            self.assertFalse(full.gate)
            self.assertFalse(scoped.gate)
            action = "wait"
            a, b = copy.deepcopy(state), copy.deepcopy(state)
            self.assertEqual(full.step(case, a, plan, "full_off", action), scoped.step(case, b, plan, "scoped_off", action))
            self.assertEqual(a, b)
            instructions = runner.body("act", {}, case["domain"])["instructions"]
            self.assertIn("There is no hierarchical execution gate", instructions)
            self.assertNotIn("A controller may reject", instructions)
            self.assertEqual(runner.body("act", first, case["domain"]), runner.body("act", second, case["domain"]))

    def test_case_maximum_29_and_shared_plan_charged_to_both_advice_rows(self):
        case, events = runner.all_cases()[0], []
        old_body = runner.base.body
        result = runner.run_case(case, scripted_backend(), events.append)
        self.assertTrue(result["schedule_completed"])
        self.assertEqual(result["api_requests_started"], 29)
        self.assertEqual(result["api_responses_observed"], 29)
        self.assertEqual(result["observed_tokens"], 435)
        self.assertEqual(sum(r["calls"] for r in result["rows"]), 30)
        self.assertEqual(sum(r["tokens"] for r in result["rows"]), 450)
        self.assertTrue(all(r["status"] == "FAIL" and r["calls"] == 10 for r in result["rows"]))
        self.assertIs(runner.base.body, old_body)
        self.assertEqual(len([e for e in events if e["kind"] == "shared_plan"]), 1)

    def test_incomplete_shared_plan_is_local_two_failures_and_F_runs(self):
        events, coordinator = [], runner.Coordinator()
        backend = scripted_backend(overrides={1: {"status": "incomplete", "text": "", "input_tokens": 100, "output_tokens": 1200}})
        result = runner.run_case(runner.all_cases()[0], backend, events.append, coordinator)
        self.assertTrue(result["schedule_completed"])
        self.assertFalse(coordinator.event.is_set())
        self.assertEqual(result["api_requests_started"], 11)
        self.assertEqual(result["observed_tokens"], 1450)
        self.assertEqual(result["rows"][0]["calls"], 10)
        for row in result["rows"][1:]:
            self.assertEqual(row["status"], "FAIL")
            self.assertEqual(row["reason"], "incomplete_model_response")
            self.assertEqual(row["tokens"], 1300)
            self.assertEqual(row["incomplete_model_responses"], 1)

    def test_incomplete_action_stops_only_current_arm_with_usage_preserved(self):
        events, coordinator = [], runner.Coordinator()
        case = runner.all_cases()[0]
        result = runner.run_case(case, scripted_backend(overrides={2: {"status": "incomplete", "text": ""}}), events.append, coordinator)
        self.assertTrue(result["schedule_completed"])
        self.assertFalse(coordinator.event.is_set())
        first_arm = runner.case_orders()[0][0]
        row = next(r for r in result["rows"] if r["arm"] == first_arm)
        self.assertEqual(row["reason"], "incomplete_model_response")
        self.assertEqual(row["status"], "FAIL")
        self.assertEqual(row["ticks"], 0)
        self.assertEqual(row["calls"], 1 + int(first_arm != "F"))
        self.assertEqual(row["incomplete_model_responses"], 1)
        self.assertTrue(all(r["calls"] == 10 for r in result["rows"] if r["arm"] != first_arm))
        ended = [e for e in events if e["kind"] == "case_end" and e["row"]["arm"] == first_arm]
        self.assertEqual(len(ended), 1)
        self.assertEqual(ended[0]["row"]["status"], "FAIL")

    def test_api_error_stops_global_and_denied_requests_are_not_counted(self):
        coordinator, events = runner.Coordinator(), []
        error = runner.APIError("fixture_http", evidence={"usage_known": False})
        result = runner.run_case(runner.all_cases()[0], scripted_backend(overrides={1: error}), events.append, coordinator)
        self.assertEqual(result["stop"], "api_error")
        self.assertTrue(coordinator.event.is_set())
        self.assertEqual(result["api_requests_started"], 1)
        self.assertEqual(result["unknown_usage_requests"], 1)
        later_events = []
        def forbidden_backend(request):
            self.fail("Stopped coordinator must not call backend")
        later = runner.run_case(runner.all_cases()[1], forbidden_backend, later_events.append, coordinator)
        self.assertEqual(later["api_requests_started"], 0)
        self.assertFalse(any(e["kind"] == "request" for e in later_events))
        self.assertTrue(any(e["kind"] == "request_not_started" for e in later_events))
        self.assertEqual(coordinator.snapshot()["requests"], 1)

    def test_global_duplicate_and_model_checks_cross_case_boundary(self):
        for override, reason in (({"response_id": "first_1"}, "duplicate_response_id"),
                                 ({"model": "SCRIPTED_CHANGED"}, "cross_worker_model_changed")):
            coordinator = runner.Coordinator()
            runner.run_case(runner.all_cases()[0], scripted_backend("first"), lambda e: None, coordinator)
            result = runner.run_case(runner.all_cases()[1], scripted_backend("second", {1: override}), lambda e: None, coordinator)
            self.assertEqual(result["stop"], reason)
            self.assertTrue(coordinator.event.is_set())
            self.assertEqual(result["api_responses_observed"], 1)
            self.assertEqual(result["observed_tokens"], 15)

    def test_numeric_header_whitelist_and_predeclared_slowdown_only(self):
        opener = runner.HeaderOpener(delegate=object())
        opener.capture({"x-ratelimit-limit-requests": "60", "x-ratelimit-limit-tokens": "100000",
                        "x-ratelimit-remaining-requests": "0", "x-ratelimit-remaining-tokens": "not-a-number",
                        "authorization": "must not be retained"})
        self.assertEqual(opener.last, {"x-ratelimit-limit-requests": 60, "x-ratelimit-limit-tokens": 100000,
                                      "x-ratelimit-remaining-requests": 0})
        coordinator = runner.Coordinator()
        coordinator.observe({"model": "SCRIPTED", "response_id": "one", "input_tokens": 2000,
                             "rate_limit_headers": opener.last})
        snapshot = coordinator.snapshot()
        self.assertEqual(snapshot["minimum_rpm"], 60)
        self.assertEqual(snapshot["minimum_tpm"], 100000)
        self.assertEqual(snapshot["current_interval"], 60 * (1.25 * 2000 + 1200) / (.8 * 100000))
        coordinator.observe({"model": "SCRIPTED", "response_id": "two", "input_tokens": 1000,
                             "rate_limit_headers": {"x-ratelimit-limit-requests": 1000, "x-ratelimit-limit-tokens": 999999}})
        self.assertEqual(coordinator.snapshot()["current_interval"], snapshot["current_interval"])

    def test_exact_case_replay_and_artifact_tamper_detection(self):
        case = runner.all_cases()[128]
        events = []
        result = runner.run_case(case, scripted_backend(), events.append)
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            runner.write_json(folder / "summary.json", result)
            (folder / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events) + "\n")
            runner.base.save_artifacts(folder)
            result = runner.audit_case(case, folder)
            self.assertEqual(result["audit"], "PASS")
            self.assertEqual(result["task_artifacts_verified"], 9)
            source = next((folder / "task_artifacts").rglob("source.csv"))
            source.write_text(source.read_text() + " changed")
            with self.assertRaisesRegex(ValueError, "Materialized artifact mismatch"):
                runner.audit_case(case, folder)

    def test_incomplete_model_and_api_error_cases_replay_exactly(self):
        case = runner.all_cases()[0]
        overrides = [{1: {"status": "incomplete", "text": ""}}, {2: {"status": "incomplete", "text": ""}},
                     {1: runner.APIError("fixture_error", evidence={"usage_known": False})}]
        for override in overrides:
            events = []
            result = runner.run_case(case, scripted_backend(overrides=override), events.append)
            with tempfile.TemporaryDirectory() as name:
                folder = Path(name)
                runner.write_json(folder / "summary.json", result)
                (folder / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events) + "\n")
                runner.base.save_artifacts(folder)
                self.assertEqual(runner.audit_case(case, folder)["audit"], "PASS")

    def test_interrupted_plan_reservation_preserves_logical_unknown_usage(self):
        case = runner.all_cases()[0]
        events = []
        runner.run_case(case, scripted_backend(), events.append)
        stop_index = next(i for i, e in enumerate(events) if e["kind"] == "request") + 1
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events[:stop_index]) + "\n")
            recovered = runner.recover_partial(case, folder)
            self.assertEqual(recovered["origin"], "SCRIPTED_TEST_ONLY")
            self.assertEqual(recovered["api_requests_started"], 1)
            self.assertEqual(recovered["unknown_usage_requests"], 1)
            self.assertEqual(recovered["rows"][0]["status"], "NOT_RUN")
            for row in recovered["rows"][1:]:
                self.assertEqual(row["status"], "UNCERTAIN")
                self.assertEqual(row["calls"], 1)
                self.assertEqual(row["unknown_usage_requests"], 1)

    def test_missing_case_blocks_remain_all_480_rows_and_inference_uncertain(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            result = runner.aggregate(folder, stop_reason="fixture_global_stop", origin="SCRIPTED_TEST_ONLY")
            runner.write_json(folder / "summary.json", result)
            runner.write_json(folder / "manifest.json", runner.manifest())
            assignments = [row for case in runner.all_cases() for row in runner.rows_for(case)]
            runner.write_json(folder / "assignments.json", assignments)
            self.assertEqual(runner.audit(folder)["audit"], "UNCERTAIN")
            runner.write_json(folder / "assignments.json", assignments[:-1])
            with self.assertRaisesRegex(ValueError, "Upfront assigned rows changed"):
                runner.audit(folder)
        self.assertEqual(result["origin"], "SCRIPTED_TEST_ONLY")
        self.assertEqual(result["api_requests_started"], 0)
        self.assertEqual(len(result["rows"]), 480)
        self.assertEqual(len(result["unstarted_cases"]), 160)
        self.assertTrue(all(r["status"] == "NOT_RUN" for r in result["rows"]))
        self.assertFalse(result["schedule_completed"])

    def test_process_isolation_shared_reservations_and_model_ids(self):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except PermissionError:
            if os.environ.get("CI") is None:
                self.skipTest("Local sandbox denies AF_UNIX IPC; this process test is mandatory in CI")
            raise
        context = multiprocessing.get_context("spawn")
        cases = runner.all_cases()[:2]
        with context.Manager() as manager:
            coordinator = runner.Coordinator(manager.dict(), manager.dict(), manager.RLock(), manager.Event(), paced=False)
            with runner.ProcessPoolExecutor(max_workers=2, mp_context=context) as pool:
                futures = [pool.submit(process_fixture, case, coordinator) for case in cases]
                results = [f.result(timeout=30) for f in futures]
            self.assertEqual(coordinator.snapshot()["requests"], 58)
            self.assertEqual(coordinator.snapshot()["responses"], 58)
            self.assertFalse(coordinator.event.is_set())
        numbers = [n for _, values in results for n in values]
        self.assertEqual(sorted(numbers), list(range(1, 59)))
        self.assertTrue(all(r["api_requests_started"] == 29 for r, _ in results))


if __name__ == "__main__":
    unittest.main()

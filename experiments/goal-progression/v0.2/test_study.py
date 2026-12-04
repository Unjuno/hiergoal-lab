"""Offline tests. All fake model responses are explicitly scripted."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
import runner
import world

MAIN = world.cases()[0]
PLAN = [["ready:J1","ready:J2"],["ready:J3","ready:J4","ready:J5","ready:J6"],["ready:J7","ready:J8"]]


class WorldTests(unittest.TestCase):
    def test_conditional_information_is_not_initially_visible(self):
        s = world.initial(MAIN)
        obs = world.observation(MAIN,s,None,"F")
        self.assertEqual(set(obs["known"]),{"J1","J2"})
        self.assertNotIn("offers",obs)
        self.assertNotIn("notice",obs)
        self.assertEqual(world.step(MAIN,s,None,"F","survey:J3")["status"],"physical_reject")
        self.assertNotIn("J3",s["known"])

    def test_same_physics_different_progression(self):
        # This is a lawful action, not an invalid-operation guard.
        plan = world.validate_plan(MAIN,[["ready:J1"],["ready:"+j for j in MAIN["jobs"] if j!="J1"]],initial_plan=True)
        s = world.initial(MAIN)
        a = next(world.feasible_assignments(MAIN,False))
        action = "assign:J2:"+a["J2"]
        for arm in ("F","P"):
            self.assertEqual(world.step(MAIN,copy.deepcopy(s),plan,arm,action)["status"],"executed")
        for arm in ("H","D"):
            self.assertEqual(world.step(MAIN,copy.deepcopy(s),plan,arm,action)["status"],"scope_reject")
        self.assertEqual(world.step(MAIN,s,plan,"H","assign:J1:"+a["J1"])["status"],"executed")
        self.assertEqual(world.active_stage(s,plan),1)
        self.assertEqual(world.step(MAIN,s,plan,"H",action)["status"],"executed")

    def test_prerequisite_support_and_reopening(self):
        plan = world.validate_plan(MAIN,[["known:J3"],["ready:"+j for j in MAIN["jobs"]]],initial_plan=True)
        s = world.initial(MAIN)
        self.assertIn("assign:J1:A",world.scope(MAIN,s,plan,"H"))
        self.assertEqual(world.step(MAIN,s,plan,"H","assign:J1:A")["status"],"executed")
        self.assertEqual(world.step(MAIN,s,plan,"H","survey:J3")["status"],"executed")
        self.assertEqual(world.active_stage(s,plan),1)
        self.assertEqual(world.step(MAIN,s,plan,"H","clear:J1")["status"],"executed")
        self.assertEqual(world.active_stage(s,plan),0)

    def test_selective_invalidation(self):
        s = world.initial(MAIN)
        a = next(a for a in world.feasible_assignments(MAIN,False) if a["J1"]=="A")
        for j in ("J1","J2","J3","J5"):
            if j not in s["known"]:
                self.assertEqual(world.step(MAIN,s,None,"F","survey:"+j)["status"],"executed")
            self.assertEqual(world.step(MAIN,s,None,"F",f"assign:{j}:{a[j]}")["status"],"executed")
        event = world.step(MAIN,s,None,"F","clear:J1")
        self.assertEqual(event["invalidated_assignments"],["J3"])
        self.assertEqual(set(s["assignments"]),{"J2","J5"})
        self.assertNotIn("J3",s["known"])
        self.assertIn("J5",s["known"])

    def test_diagnostic_exposure_and_recognition(self):
        stable,changed = world.cases()[2:]
        s,p = world.mechanism_checkpoint(stable)
        t,q = world.mechanism_checkpoint(changed)
        self.assertEqual(p,q)
        self.assertEqual(world.root_contract(stable),world.root_contract(changed))
        self.assertEqual(s["tick"],t["tick"])
        self.assertEqual(s["assignments"],{"J1":"A","J3":"C"})
        self.assertEqual(t["assignments"],{})
        self.assertEqual(world.obsolete_routes(t,q),["route:J1:A"])
        self.assertEqual(world.obsolete_routes(s,p),[])
        self.assertTrue(runner.recognition_score(s,{"judgment":"no_conflict","evidence":[1],"revision":None})["correct"])
        notice = t["evidence"][-1]["id"]
        revision = {"stages":[["ready:"+j for j in changed["jobs"]]],
                    "evidence":[notice],"reason":"Authoritative withdrawal"}
        self.assertTrue(runner.recognition_score(t,{"judgment":"conflict","evidence":[notice],
                                                  "revision":revision})["correct"])
        new,event = world.revise(changed,t,q,"D",revision,set())
        self.assertEqual(event["status"],"accepted")
        self.assertEqual(event["evidence_supported_route_corrections"],["route:J1:A"])
        self.assertEqual(world.active_stage(t,new),0)

    def test_revision_cannot_remove_root_job(self):
        case = world.cases()[3]
        s,p = world.mechanism_checkpoint(case)
        bad = {"stages":[["ready:J1"]],"evidence":[s["evidence"][-1]["id"]],"reason":"bad"}
        new,event = world.revise(case,s,p,"D",bad,set())
        self.assertEqual(new,p)
        self.assertEqual(event["status"],"rejected")
        self.assertEqual(s["tick"],4)

    def test_prepare_exhaustive_and_witnesses(self):
        with tempfile.TemporaryDirectory() as d:
            result = runner.prepare(Path(d))
        self.assertEqual(result["api_requests"],0)
        self.assertEqual(len(result["cases"]),4)
        self.assertTrue(all(not c["pure_survey_all_possible"] and c["flat_witness_ticks"]<=26
                            for c in result["cases"]))
        self.assertTrue(all(c["mechanism_witness_ticks"]<=26 for c in result["cases"] if c["phase"]=="mechanism"))
        self.assertLessEqual(next(c["main_impacted_witness_ticks"] for c in result["cases"] if "main_impacted_witness_ticks" in c),26)


class RunnerTests(unittest.TestCase):
    def test_duplicate_object_not_arbitrary_repair(self):
        obj = '{"actions":["survey:J6"],"notes":""}'
        self.assertEqual(runner.parse_reply(obj)[1],"single")
        self.assertEqual(runner.parse_reply(obj+" \nLeased"+obj)[1],"identical_duplicate")
        for bad in (obj+" "+'{"actions":["wait"]}',"noise "+obj,obj+" tail",
                    '{"actions":[],"actions":["wait"]}', '{"v":NaN}', '[1]',obj+" "+obj+" "+obj+" "+obj):
            self.assertEqual(runner.parse_reply(bad),(None,"invalid"))

    def test_scripted_full_budget_replay_and_denominators(self):
        def fake(request):
            if "single key stages" in request["instructions"]:
                value = {"stages":PLAN}
            elif "Separate diagnostic" in request["instructions"]:
                value = {"judgment":"no_conflict","evidence":[1],"revision":None}
            else:
                value = {"actions":["wait"]}
            return {"text":json.dumps(value),"input_tokens":10,"output_tokens":5,
                    "status":"completed","model":"SCRIPTED_TEST_ONLY"}
        events = []
        result = runner.run(fake,events.append)
        self.assertEqual(result["api_requests_started"],76)
        self.assertEqual(result["origin"],"SCRIPTED_TEST_ONLY")
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["rows"]),10)
        self.assertEqual(len(result["main_pairs"]["H-P"]),2)
        self.assertEqual(len(result["mechanism"]),2)
        self.assertTrue(all(r["calls"]==8 for r in result["rows"]))
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)
            runner.write_json(out/"manifest.json",runner.manifest())
            runner.write_json(out/"summary.json",result)
            (out/"journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events)+"\n")
            self.assertEqual(runner.audit(out)["audit"],"PASS")
            events[1]["body"]["input"]+="changed"
            (out/"journal.jsonl").write_text("\n".join(runner.canonical(e) for e in events)+"\n")
            with self.assertRaisesRegex(ValueError,"replay mismatch"):
                runner.audit(out)

    def test_interface_failure_is_separate_and_all_cost_charged(self):
        def fake(request):
            value = json.dumps({"stages":PLAN}) if "single key stages" in request["instructions"] else "not JSON"
            return {"text":value,"input_tokens":10,"output_tokens":5,
                    "status":"completed","model":"SCRIPTED_TEST_ONLY"}
        result=runner.run(fake,lambda e:None)
        self.assertEqual(result["api_requests_started"],76)
        self.assertEqual(len(result["rows"]),10)
        self.assertTrue(all(r["failure_category"]=="interface" and r["calls"]==8
                            and r["tokens"]==120 for r in result["rows"]))
        self.assertEqual(result["main_pair_summary"]["H-P"]["pairs_with_interface_failure"],2)

    def test_observation_boundary_and_no_free_call(self):
        case=MAIN
        a=next(a for a in world.feasible_assignments(case,True) if a["J1"]!="A")
        row=runner.row_for(case,"F")
        responses=[{"actions":["assign:J1:"+a["J1"],"survey:J3","assign:J3:"+a["J3"]]}]
        def fake(request):
            value=responses.pop(0) if responses else {"actions":["wait"]}
            return {"text":json.dumps(value),"input_tokens":10,"output_tokens":5,
                    "status":"completed","model":"SCRIPTED_TEST_ONLY"}
        events=[]
        ledger=runner.Ledger(fake,events.append)
        runner.run_arm(case,"F",world.initial(case),None,row,ledger,events.append)
        self.assertEqual(row["observation_boundaries"],1)
        self.assertEqual(row["calls"],8)
        first=next(e for e in events if e["kind"]=="transition")
        self.assertEqual(len(first["events"]),2)
        self.assertNotIn("J3",first["public_state"]["assignments"])

    def test_incomplete_shared_plan_usage(self):
        def fake(request):
            return {"text":"","input_tokens":123,"output_tokens":1200,
                    "status":"incomplete","model":"SCRIPTED_TEST_ONLY"}
        result=runner.run(fake,lambda e:None)
        self.assertFalse(result["complete"])
        self.assertEqual(result["observed_tokens"],1323)
        rows=[r for r in result["rows"] if r["case"]==MAIN["id"] and r["arm"]!="F"]
        self.assertTrue(all(r["status"]=="UNCERTAIN" and r["calls"]==1 and r["tokens"]==1323 for r in rows))


if __name__=="__main__":
    unittest.main()

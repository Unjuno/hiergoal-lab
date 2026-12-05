import copy
import json
import tempfile
import unittest
from pathlib import Path
import checkpoint as c

class Acceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=c.manifest()
    def test_population_and_budget(self):
        self.assertEqual(len(self.m["source_population"]),16)
        self.assertEqual(len(self.m["assigned_rows"]),32)
        self.assertEqual(sum(bool(x["obsolete"]) for x in self.m["checkpoints"]),6)
        self.assertLessEqual(self.m["max_actual_requests"],320)
        self.assertEqual(self.m["historical_cutoff"]["flat_fixed_trace_cutoff_successes"]["9"],95)
    def test_revision_and_invariance(self):
        for cp in self.m["checkpoints"]:
            initial=copy.deepcopy(cp)
            rows=c.rows_for([cp])
            observations={}
            for r in rows:
                s,p,ctx=c.setup_arm(cp,r["arm"],r,lambda e:None)
                self.assertEqual(c.physics.root_contract(cp["case"]),c.physics.root_contract(initial["case"]))
                self.assertEqual(c.physics._physical_effect(s),c.physics._physical_effect(cp["state"]))
                self.assertEqual(r["calls"],cp["prefix_row"]["calls"])
                self.assertEqual(r["tokens"],cp["prefix_row"]["tokens"])
                observations[r["arm"]]=c.module.observation(cp["case"],s,p,r["arm"])
                if r["arm"]=="R":
                    self.assertFalse(c.physics.obsolete_routes(s,p))
                    self.assertEqual(s["tick"],cp["state"]["tick"]+bool(cp["obsolete"]))
            a,b=observations["P"],observations["D"]
            self.assertFalse(a.pop("revision_available"));self.assertTrue(b.pop("revision_available"))
            self.assertEqual(a,b)
            self.assertEqual(cp,initial)
    def test_scripted_replay(self):
        counter=0
        def fake(req):
            nonlocal counter
            counter+=1
            return {"text":'{"actions":["wait"]}',"input_tokens":10,"output_tokens":5,
                    "status":"completed","model":"SCRIPTED_TEST_ONLY","response_id":f"fixture-{counter}"}
        events=[]
        result=c.run(self.m,fake,events.append)
        self.assertTrue(result["complete"])
        self.assertEqual(result["origin"],"SCRIPTED_TEST_ONLY")
        self.assertEqual(len(result["rows"]),32)
        self.assertTrue(all(r["status"]=="FAIL" for r in result["rows"]))
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            c.write_json(out/"manifest.json",self.m)
            c.write_json(out/"summary.json",result)
            (out/"journal.jsonl").write_text("\n".join(c.canonical(e) for e in events)+"\n")
            c.base.save_artifacts(out)
            self.assertEqual(c.audit(out,self.m)["audit"],"PASS")
            events[0]["origin"]="altered"
            (out/"journal.jsonl").write_text("\n".join(c.canonical(e) for e in events)+"\n")
            with self.assertRaises((ValueError,AssertionError)):c.audit(out,self.m)
    def test_witness(self):
        for cp in self.m["checkpoints"]:
            for arm in c.ARMS:
                w=c.witness(cp,arm)
                self.assertTrue(w["physical_witness"],(cp["case"]["id"],arm,w))
if __name__=="__main__":unittest.main()

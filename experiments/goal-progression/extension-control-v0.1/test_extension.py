import copy
import itertools
import json
import tempfile
import unittest
from pathlib import Path
import analyze as a
import extension as e

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.m=e.manifest()
    def test_frozen_selection(self):
        self.assertEqual(len(self.m["inventory"]),128)
        self.assertEqual(sum(x["eligible"] for x in self.m["inventory"]),33)
        self.assertEqual(len(self.m["assigned_rows"]),48)
        self.assertLessEqual(self.m["max_actual_requests"],336)
    def test_public_relaxation_matches_brute_force(self):
        for cp in self.m["checkpoints"]:
            case=cp["case"];s=cp["state"];root=e.physics.root_contract(case)
            for state in (s,e.physics.initial(case)):
                x,k=state["assignments"],state["known"];count=0
                for vals in itertools.product(root["providers"],repeat=len(root["jobs"])):
                    q=dict(zip(root["jobs"],vals))
                    if any(q[j]!=p for j,p in x.items()):continue
                    u=dict.fromkeys(root["providers"],0);c=0;ok=True
                    for j in k:
                        f=k[j][q[j]];ok &= f["available"];u[q[j]]+=f["units"];c+=f["cost"]
                    if ok and c<=root["price_cap"] and all(u[p]<=root["capacity"][p] for p in u):count+=1
                self.assertEqual(a.public_relaxation(root,x,k),count)
    def test_same_inputs_and_public_gate(self):
        found=0
        for cp in self.m["checkpoints"]:
            c,s=cp["case"],cp["state"];before=copy.deepcopy(cp)
            obs={arm:e.module.observation(c,s,None,arm) for arm in e.ARMS}
            self.assertEqual(obs["P"],obs["H"])
            self.assertNotIn("public_extension_diagnostic",obs["F"])
            self.assertNotIn("recovery_stage",obs["C"])
            self.assertFalse(any(k in obs["H"] for k in ("offers","notice","witness_recipe")))
            self.assertEqual(obs["C"]["public_extension_diagnostic"]["optimistic_extensions"],0)
            for action in e.physics.physical_actions(c):
                if not e.new_commitment(s,action):continue
                p,h=copy.deepcopy(s),copy.deepcopy(s)
                ep=e.module.step(c,p,None,"P",action);eh=e.module.step(c,h,None,"H",action)
                if ep["status"]=="executed":
                    found+=1;self.assertEqual(eh["status"],"scope_reject")
                    self.assertTrue(eh["blocked_physically_legal"])
                    self.assertEqual(h["assignments"],s["assignments"])
                    self.assertEqual(h["tick"],p["tick"])
                else:self.assertEqual(eh,ep)
            self.assertEqual(cp,before)
        self.assertGreater(found,0)
    def test_scripted_replay(self):
        n=0
        def fake(req):
            nonlocal n;n+=1
            return {"text":'{"actions":["wait"]}',"input_tokens":10,"output_tokens":5,
                    "status":"completed","model":"SCRIPTED_TEST_ONLY","response_id":"test-"+str(n)}
        es=[];r=e.run(self.m,fake,es.append)
        self.assertTrue(r["complete"]);self.assertTrue(all(x["status"]=="FAIL" for x in r["rows"]))
        with tempfile.TemporaryDirectory() as name:
            p=Path(name);e.write_json(p/"manifest.json",self.m);e.write_json(p/"summary.json",r)
            (p/"journal.jsonl").write_text("\n".join(e.canonical(x) for x in es)+"\n")
            self.assertEqual(e.audit(p,self.m)["audit"],"PASS")
if __name__=="__main__":unittest.main()

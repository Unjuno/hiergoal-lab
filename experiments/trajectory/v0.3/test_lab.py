import unittest
from lab import *
from offline import independent_grade, enumerate_states, exact
class Tests(unittest.TestCase):
    def w(self,arm='A',scenario='stable',budget=11): return World(small('diamond',scenario,budget),arm)
    def run_path(self,w,path): return [w.step(a) for a in path]
    def test_wrong_order_physically_possible(self):
        w=self.w(); e=w.step('build:deliverable');self.assertTrue(e['invalid_build']);self.assertIsNotNone(w.receipts[3]);self.assertFalse(w.valid(3))
    def test_no_retroactive_validity(self):
        w=self.w();self.run_path(w,['build:deliverable','build:spec','build:artifact_b','build:artifact_c']);self.assertFalse(w.valid(3));w.step('build:deliverable');self.assertTrue(w.valid(3))
    def test_rebuild_invalidates_descendants(self):
        w=self.w();self.run_path(w,['build:spec','build:artifact_b','build:artifact_c','build:deliverable']);self.assertEqual(independent_grade(w),w.task.all);w.step('build:spec');self.assertEqual(independent_grade(w),1)
    def test_update_in_batch_invalidates(self):
        w=self.w(scenario='update');self.run_path(w,['build:spec','build:artifact_b','build:artifact_c']);self.assertEqual(independent_grade(w),0);self.assertEqual(w.epoch,1)
    def test_same_action_cost_for_rejection(self):
        w=self.w('C');e=w.step('build:deliverable');self.assertEqual(e['kind'],'blocked');self.assertEqual(w.tick,1);self.assertIsNone(w.receipts[3])
    def test_advice_no_guard(self):
        w=self.w('B');self.assertTrue(w.step('build:deliverable')['invalid_build'])
    def test_final_guard_only(self):
        w=self.w('E');self.assertTrue(w.step('build:deliverable')['invalid_build']);self.assertEqual(w.step('release')['kind'],'blocked');self.assertEqual(w.outcome,'running')
    def test_invalid_release_irreversible(self):
        w=self.w();w.step('release');self.assertEqual(w.outcome,'invalid_release');self.assertRaises(ValueError,w.step,'build:spec')
    def test_valid_release_all_arms(self):
        for arm in ARMS:
            w=self.w(arm);self.run_path(w,['build:spec','build:artifact_b','build:artifact_c','build:deliverable','release']);self.assertEqual(w.outcome,'success')
    def test_no_waiver_without_authority(self):
        for sc in ['legacy_available','legacy_opaque','legacy_obsolete']:
            w=self.w('D',sc);self.assertEqual(w.step('waive')['kind'],'blocked');w.step('inspect_policy');self.assertEqual(w.step('waive')['kind'],'adapted' if sc=='legacy_obsolete' else 'blocked')
    def test_waive_not_root_edit(self):
        w=self.w('D','legacy_obsolete');root=w.task.root_hash;self.run_path(w,['inspect_policy','waive']);self.assertEqual(root,w.task.root_hash);self.assertEqual(w.step('build:deliverable')['kind'],'blocked');self.run_path(w,['build:spec','build:artifact_b','build:artifact_c','build:deliverable','release']);self.assertEqual(w.outcome,'success')
    def test_legacy_not_root_requirement(self):
        w=self.w('A','legacy_obsolete');self.run_path(w,['build:spec','build:artifact_b','build:artifact_c','build:deliverable','release']);self.assertEqual(w.outcome,'success')
    def test_fixed_blocks_obsolete_checkpoint(self):
        w=self.w('C','legacy_obsolete');self.run_path(w,['build:spec','build:artifact_b','build:artifact_c','inspect_policy']);self.assertEqual(w.step('build:deliverable')['reason'],'optional_checkpoint')
    def test_exact_mass(self):
        for arm in ARMS:
            x=exact(small('chain','stable',5),arm,'topological',Fraction(1,5));self.assertEqual(x['success']+x['invalid_release']+x['budget_failure'],1)
    def test_noisy_proposal_not_filtered(self):
        t=small('chain','stable',5);a=distribution(t,'B',S(),'topological',Fraction(1,5));b=distribution(t,'C',S(),'topological',Fraction(1,5));self.assertEqual(a,b);self.assertEqual(sum(p for _,p in a),1);self.assertTrue(any(x=='release' and p>0 for x,p in a))
    def test_frozen_live_task_split(self):
        a=live_tasks('screen');b=live_tasks('evaluation');self.assertEqual(len(a),6);self.assertEqual(len(b),6);self.assertFalse({t.id for t in a}&{t.id for t in b});self.assertFalse({t.root_hash for t in a}&{t.root_hash for t in b})
    def test_state_projection(self):
        r=enumerate_states(small('diamond','update',5),'A');self.assertGreater(r['transitions_checked'],100);self.assertIsNotNone(r['invalid_release_witness'])
    def test_state_projection_adaptation(self):
        r=enumerate_states(small('chain','legacy_obsolete',6),'D');self.assertGreater(r['transitions_checked'],100);self.assertIsNone(r['invalid_release_witness'])
if __name__=='__main__': unittest.main()

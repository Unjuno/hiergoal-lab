# SPDX-License-Identifier: Apache-2.0
"""Evidence-corruption and counterfactual-scope tests on recorded Luna actions."""
import copy
import gzip
import json
from pathlib import Path
import unittest

from replay import replay


class ReplayEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parent / "evidence/normal-proposals.json.gz"
        whole = json.loads(gzip.decompress(path.read_bytes()))
        wanted = "scale-scheduling-heldout-000-large-d3-sparse-1f30163e-normal-r1-flat_retry"
        trial = next(t for t in whole["trials"] if t["trial_id"] == wanted)
        cls.corpus = {**whole, "trials": [trial],
                      "public_specs": {trial["spec_sha256"]: whole["public_specs"][trial["spec_sha256"]]}}

    def test_corrupted_prestate_is_rejected(self):
        changed = copy.deepcopy(self.corpus)
        changed["trials"][0]["proposals"][0]["before_solution_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "prestate"):
            replay(changed)

    def test_duplicate_trial_is_not_an_extra_observation(self):
        changed = copy.deepcopy(self.corpus)
        changed["trials"] *= 2
        with self.assertRaisesRegex(ValueError, "Duplicate trial"):
            replay(changed)

    def test_blocked_suffix_is_not_reported_as_live_success(self):
        result = replay(self.corpus)
        witness = next(w for w in result["candidate_witnesses"] if w["sequence"] == 9)
        self.assertEqual(witness["observed_original_final_status"], "PASS")
        self.assertTrue(witness["public_fail_to_pass"])
        self.assertTrue(witness["V_preserved_recorded_prestate"])
        self.assertFalse(witness["recorded_suffix_public_root_feasible"])
        self.assertEqual(witness["blocked_model_continuation"], "NOT_OBSERVED")
        self.assertFalse(result["decision"]["live_ready_for_completion_superiority_claim"])


if __name__ == "__main__":
    unittest.main()

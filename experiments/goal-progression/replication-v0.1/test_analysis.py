"""Numerical boundary and inferential-contract checks; no API requests."""
import math
import unittest

import analysis


def rows_for(wins, losses, ties, *, comparator="full_off"):
    result = []
    for i in range(wins + losses + ties):
        s, c = (True, False) if i < wins else (False, True) if i < wins + losses else (True, True)
        for arm in analysis.ARMS:
            success = s if arm == "scoped_off" else c
            result.append({"case": f"case-{i}", "domain": "allocation", "condition": "stable" if i % 2 else "change",
                           "arm": arm, "status": "PASS" if success else "FAIL", "calls": 5, "tokens": 10, "ticks": 4})
    return result


class AnalysisTests(unittest.TestCase):
    def test_exact_binomial_tails_and_mcnemar_direction(self):
        self.assertAlmostEqual(analysis.binomial_ge(4, 3, .5), 5 / 16)
        self.assertAlmostEqual(analysis.binomial_le(4, 1, .5), 5 / 16)
        self.assertAlmostEqual(analysis.exact_mcnemar_greater(6, 0), 1 / 64)
        self.assertEqual(analysis.exact_mcnemar_greater(0, 6), 1)
        self.assertEqual(analysis.exact_mcnemar_greater(0, 0), 1)

    def test_cp_boundary_closed_forms_and_complement_symmetry(self):
        confidence, n = .9875, 128
        lo, hi = analysis.clopper_pearson(0, n, confidence)
        self.assertEqual(lo, 0)
        self.assertAlmostEqual(hi, 1 - ((1 - confidence) / 2) ** (1 / n), places=12)
        lo2, hi2 = analysis.clopper_pearson(n, n, confidence)
        self.assertEqual(hi2, 1)
        self.assertAlmostEqual(lo2, 1 - hi, places=12)
        a, b = analysis.clopper_pearson(19, 63, confidence)
        c, d = analysis.clopper_pearson(44, 63, confidence)
        self.assertAlmostEqual(a, 1 - d, places=12)
        self.assertAlmostEqual(b, 1 - c, places=12)

    def test_paired_interval_not_independent_marginal_intervals(self):
        ties = analysis.paired_interval(0, 0, 128)
        discordant = analysis.paired_interval(32, 32, 128)
        self.assertLess(ties["upper"], .05)
        self.assertGreater(discordant["upper"], ties["upper"])
        self.assertAlmostEqual(discordant["lower"], -discordant["upper"], places=12)
        self.assertEqual(analysis.paired_interval(0, 0, 0)["lower"], -1)

    def test_exact_small_sample_coverage_grid(self):
        # Enumerates ALL trinomial outcomes, not a Monte Carlo test. The
        # parameter grid checks implementation; the union-bound proof gives
        # the stated coverage for parameter values not on this grid too.
        n, alpha = 7, .025
        for q in (.1, .5, .9):
            for theta in (.05, .5, .95):
                delta, coverage = q * (2 * theta - 1), 0.0
                for m in range(n + 1):
                    for wins in range(m + 1):
                        ci = analysis.paired_interval(wins, m - wins, n, alpha)
                        probability = analysis._probability(n, m, q) * analysis._probability(m, wins, theta)
                        if ci["lower"] - 1e-12 <= delta <= ci["upper"] + 1e-12:
                            coverage += probability
                self.assertGreaterEqual(coverage + 1e-12, 1 - alpha)

    def test_positive_observed_threshold_and_stronger_claim_distinguished(self):
        rows = rows_for(31, 10, 87)
        result = analysis.analyze(rows, primary_n=128, artifact_n=0)
        self.assertEqual(result["primary_decision"], "PASS")
        for comparison in result["primary"]["comparisons"].values():
            self.assertTrue(comparison["positive_effect_test_pass"])
            self.assertTrue(comparison["observed_difference_at_least_15pp"])
            self.assertFalse(comparison["true_difference_at_least_15pp_supported"])

    def test_nonsignificance_not_automatically_fail(self):
        rows = rows_for(32, 32, 64)
        result = analysis.analyze(rows, primary_n=128, artifact_n=0)
        self.assertEqual(result["primary_decision"], "UNCERTAIN")
        self.assertTrue(all(x["one_sided_exact_p"] > .025 for x in result["primary"]["comparisons"].values()))

    def test_ties_can_exclude_large_practical_effect_without_equivalence_claim(self):
        result = analysis.analyze(rows_for(0, 0, 128), primary_n=128, artifact_n=0)
        self.assertEqual(result["primary_decision"], "FAIL")
        self.assertTrue(all(x["risk_difference_interval"]["upper"] < .15 for x in result["primary"]["comparisons"].values()))

    def test_missing_or_partial_evidence_suppresses_inference(self):
        rows = rows_for(31, 10, 87)
        rows[0]["status"] = "UNCERTAIN"
        result = analysis.analyze(rows, primary_n=128, artifact_n=0)
        self.assertEqual(result["primary_decision"], "UNCERTAIN")
        self.assertTrue(all(x["one_sided_exact_p"] is None for x in result["primary"]["comparisons"].values()))
        rows.pop()
        result = analysis.analyze(rows, primary_n=128, artifact_n=0)
        self.assertFalse(result["primary"]["assignment_complete"])

    def test_infrastructure_stop_cannot_be_study_pass(self):
        result = analysis.analyze(rows_for(31, 10, 87), schedule_completed=False, primary_n=128, artifact_n=0)
        self.assertEqual(result["primary_decision"], "UNCERTAIN")

    def test_duplicate_rows_rejected(self):
        rows = rows_for(1, 0, 0)
        rows.append(dict(rows[0]))
        with self.assertRaises(ValueError):
            analysis.analyze(rows, primary_n=1, artifact_n=0)

    def test_exact_power_not_claimed_for_joint_pass(self):
        power = analysis.exact_test_power(128, .3, .15)
        self.assertAlmostEqual(power, .86071251205168, places=10)
        null_size = analysis.exact_test_power(32, .5, 0)
        self.assertLessEqual(null_size, analysis.PER_COMPARISON_ALPHA + 1e-12)
        with self.assertRaises(ValueError):
            analysis.exact_test_power(128, .1, .15)


if __name__ == "__main__":
    unittest.main()

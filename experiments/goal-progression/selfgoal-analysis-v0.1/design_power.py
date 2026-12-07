#!/usr/bin/env python3
"""Reproduce the prespecified protocol's six planning calculations, with no API.

This is an idealized multinomial task-pair model, not measured model performance.
N=512; a pair is discordant with probability q. Its conditional chance of a
method win is (q+delta)/(2*q), giving population risk difference delta.
PASS requires both observed gain >=0.05 and exact one-sided null p <=0.025.
These are per-contrast powers, not powers for jointly passing both comparisons.
"""
import json
import math
from scipy.stats import binom


def power(n, q, delta):
    assert 0 < q <= 1 and 0 <= delta <= q
    value = 0.0
    for m in range(n + 1):
        first_win_count = max(0, math.ceil((m + n * .05) / 2))
        while first_win_count <= m and binom.sf(first_win_count - 1, m, .5) > .025:
            first_win_count += 1
        if first_win_count <= m:
            value += binom.pmf(m, n, q) * binom.sf(first_win_count - 1, m, (q + delta) / (2 * q))
    return float(value)


if __name__ == '__main__':
    print(json.dumps({'status': 'DESIGN_CALCULATION_NOT_PERFORMANCE', 'n': 512,
        'minimum_observed_gain': .05, 'one_sided_alpha_per_contrast': .025,
        'assumptions': 'IID paired multinomial outcomes and a fixed stable population; per-contrast calculation only.',
        'rows': [{'population_difference': delta, 'discordant_probability': q,
                  'per_contrast_power': power(512, q, delta)}
                 for delta in (.05, .10) for q in (.1, .2, .3)]}, indent=2))

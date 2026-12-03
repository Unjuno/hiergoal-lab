"""Exact finite mechanism study; no LLM calls, no external packages.

E: final gate only. C: same final gate plus one fallible intermediate gate.
A correct first proposal completes the two-tick route. A wrong first proposal
uses one tick and can damage a previously valid independent artifact; repair
costs h ticks (None = irreversible). On block, feedback enables the correct
route, costing r ticks for the block and two for the route. The route after
feedback is idealized and the gate is not reapplied. C pays c extra ticks
regardless of intervention. All modes share the root and exogenous proposals.
Probabilities p, f, n are integers in tenths: error, false block, missed block.
This is a constructed sensitivity analysis, not a predictive LLM evaluation.
"""
import itertools
import json
from collections import Counter

GRID = (range(2, 7), (0, 2, 5), (0, 2), (0, 2), (0, 1), (1, 2), (0, 1, 2, None))
DEN = 1000


def costs(error, block, overhead, rejection, damage):
    if block:
        return overhead + rejection + 2
    if not error:
        return overhead + 2
    if damage is None:
        return None
    return overhead + 3 + damage


def success(cost, budget):
    return cost is not None and cost <= budget


def enumerate_cell(b, p, f, n, c, r, h):
    e = g = helped = harmed = 0
    for proposal, fp, fn in itertools.product(range(10), repeat=3):
        error = proposal < p
        blocked = (fn >= n) if error else (fp < f)
        ye = success(costs(error, False, 0, r, h), b)
        yc = success(costs(error, blocked, c, r, h), b)
        e += ye
        g += yc
        helped += yc and not ye
        harmed += ye and not yc
    return e, g, helped, harmed


def closed_form(b, p, f, n, c, r, h):
    # Independent branch calculation, common denominator 1000.
    route = b >= 2
    recovery = h is not None and b >= 3 + h
    blocked = b >= c + r + 2
    clean = b >= c + 2
    damaged = h is not None and b >= c + 3 + h
    e = 100 * ((10 - p) * route + p * recovery)
    g = 10 * ((10 - p) * ((10 - f) * clean + f * blocked)
              + p * ((10 - n) * blocked + n * damaged))
    return e, g


def run():
    groups = {}
    all_counts = Counter()
    rows = []
    for b, p, f, n, c, r, h in itertools.product(*GRID):
        e, g, helped, harmed = enumerate_cell(b, p, f, n, c, r, h)
        assert (e, g) == closed_form(b, p, f, n, c, r, h)
        assert g - e == helped - harmed
        assert 0 <= e <= DEN and 0 <= g <= DEN
        if h == 0 and r == 1 and c == 0 and f == 0:
            assert e == g
        if r == 1 and c == 0 and f == 0:
            assert g >= e
        verdict = 'better' if g > e else 'worse' if g < e else 'equal'
        all_counts[verdict] += 1
        key = f'overhead={c},damage={h}'
        groups.setdefault(key, Counter())[verdict] += 1
        rows.append({'b': b, 'p': p, 'f': f, 'n': n, 'c': c, 'r': r, 'h': h,
                     'E': e, 'C': g, 'helped': helped, 'harmed': harmed})
    return {'kind': 'OFFLINE_EXACT_SYNTHETIC_MECHANISM_NOT_LLM', 'denominator': DEN,
            'cells': len(rows), 'exogenous_combinations': DEN * len(rows),
            'counts': dict(all_counts), 'groups': {k: dict(v) for k, v in groups.items()},
            'examples': [x for x in rows if x['b'] == 3 and x['p'] == 2 and x['f'] == 0
                         and x['n'] == 0 and x['r'] == 1 and x['h'] in (0, 1)],
            'checks': {'independent_branch_formula': len(rows), 'paired_difference': len(rows)},
            'api_requests': 0, 'llm_efficacy': 'UNCERTAIN'}, rows


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    summary, rows = run()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / 'summary.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n')
        (args.output / 'cells.json').write_text(json.dumps(rows, indent=2, sort_keys=True) + '\n')
    print(json.dumps(summary, indent=2, sort_keys=True))

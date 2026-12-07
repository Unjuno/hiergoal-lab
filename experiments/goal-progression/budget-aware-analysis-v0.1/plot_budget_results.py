#!/usr/bin/env python3
"""Plot only independently audited real API results, with no simulated substitutions."""
import argparse
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec


def render(audit_file, output):
    a = json.loads(audit_file.read_text())
    assert a['status'] == 'PASS', 'Real, independently verified result required'
    assert a['checks']['unique_valid_response_ids'] > 0
    assert a['checks']['all_slots'] == 896
    arms = ['S', 'D', 'A', 'B']
    labels = ['Fixed\nadvice', 'Fixed\ngate', 'Budget\nadvice', 'Budget\ngate']
    colors = ['#5b6475', '#ba7731', '#3a77a2', '#397962']
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 11,
                         'axes.spines.top': False, 'axes.spines.right': False,
                         'svg.fonttype': 'none'})
    fig = plt.figure(figsize=(12, 10.2), facecolor='white')
    grid = GridSpec(3, 2, figure=fig, height_ratios=[1, 1, .63], hspace=.65, wspace=.25)
    for row, model in enumerate(['gpt-6-luna', 'gpt-6-sol']):
        for col, regime in enumerate(['tight', 'zero_slack']):
            ax = fig.add_subplot(grid[row, col])
            data = a['results'][model][regime]
            size = data['S']['assigned']
            vals = [100 * data[arm]['statuses'].get('PASS', 0) / size for arm in arms]
            bars = ax.bar(arms, vals, color=colors, width=.65)
            for bar, arm, val in zip(bars, arms, vals):
                count = data[arm]['statuses'].get('PASS', 0)
                unknown = data[arm]['statuses'].get('UNCERTAIN', 0) + data[arm]['statuses'].get('NOT_RUN', 0)
                text = f'{count}/{size}' + (f'\n{unknown} unresolved' if unknown else '')
                ax.text(bar.get_x() + bar.get_width() / 2, val + 2.3, text,
                        ha='center', va='bottom', fontsize=10)
            ax.set_ylim(0, 112)
            ax.set_yticks([0, 25, 50, 75, 100])
            ax.set_ylabel('Root success (% of assigned tasks)')
            ax.set_xticks(range(4), [f'{arm}: {label}' for arm, label in zip(arms, labels)])
            title = f'{model} / {"8-call budget" if regime == "tight" else "zero slack"}'
            if row == 0 and col == 0:
                title += ' — primary cohort'
            else:
                title += ' — descriptive'
            ax.set_title(title, loc='left', fontsize=11, weight='bold')
            ax.yaxis.grid(True, alpha=.18)
            ax.set_axisbelow(True)
    ax = fig.add_subplot(grid[2, :])
    p = a['primary']['contrast']
    if 'gain' in p:
        point = p['gain'] * 100
        low, high = [v * 100 for v in p['individual_conservative_95_interval']]
        ax.errorbar(point, 0, xerr=[[point-low], [high-point]], fmt='o', color='#28374f',
                    markersize=8, capsize=6, linewidth=2.3)
        ax.axvline(0, color='#8a8a8a', linewidth=1)
        ax.axvline(5, color='#a85c30', linestyle='--', linewidth=1.3)
        ax.set_xlim(min(-12, low-3), max(15, high+3))
        ax.set_yticks([0], ['B minus D'])
        ax.set_ylim(-.8, .8)
        ax.set_xlabel('Paired difference in root success (percentage points)')
        title = f'Primary estimate {point:+.2f} pp; conservative 95% interval [{low:+.2f}, {high:+.2f}] pp'
        ax.set_title(title, loc='left', fontsize=11, weight='bold')
        note = f'Exact one-sided p = {p["one_sided_exact_p"]:.6g}; frozen operational decision: {a["primary"]["decision"]}'
        ax.text(.0, -.46, note, transform=ax.transAxes, fontsize=10)
    else:
        ax.axis('off')
        ax.text(.0, .5, 'Primary estimate unresolved: incomplete paired cohort.', transform=ax.transAxes)
    fig.suptitle('HierGoal: budget-aware goal control', fontsize=20, weight='bold', x=.08, ha='left', y=.985)
    fig.text(.08, .948, 'Independent real-API trials; separate panels are not pooled. One trial per task and arm.', fontsize=11)
    fig.text(.08, .016, 'Responses API | reasoning: low | max output: 4096 tokens | concurrency: 8 | one request per action\n'
             'Provider hardware, clock and internal batch: unobserved. Dashed line: observed 5 pp practical threshold.\n'
             'PASS tests a positive difference plus the observed threshold; it is not a population lower bound of 5 pp.',
             fontsize=9, color='#505665')
    fig.subplots_adjust(left=.08, right=.98, top=.89, bottom=.15)
    output.mkdir(parents=True, exist_ok=True)
    for ext in ['svg', 'png', 'pdf']:
        fig.savefig(output / ('results.' + ext), dpi=180, facecolor='white')
    plt.close(fig)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--audit', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    render(args.audit, args.output)

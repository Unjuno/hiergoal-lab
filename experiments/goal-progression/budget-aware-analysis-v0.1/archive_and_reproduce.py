#!/usr/bin/env python3
"""Preserve fixed GitHub artifacts and reproduce the completed analysis; no inference.

Run from the repository root in the dedicated, one-shot archival workflow.
The plan contains exact artifact identities, byte lengths and SHA-256 values.
No code is executed from an artifact. Credentials are never printed or saved.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, obj):
    require(not path.exists(), 'Refusing to overwrite ' + str(path))
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def run_analysis(*args):
    subprocess.run([sys.executable, *map(str, args)], check=True)


def archive(plan):
    require(os.environ.get('GITHUB_REPOSITORY') == 'Unjuno/hiergoal-lab', 'Wrong repository')
    require(os.environ.get('GITHUB_REF') == 'refs/heads/experiment/budget-aware-gate-v01', 'Wrong branch')
    require(os.environ.get('GITHUB_RUN_ATTEMPT') == '1', 'Only the first archival attempt is authorized')
    token = os.environ.get('GH_TOKEN')
    require(token, 'Missing existing workflow token')
    entries = plan['artifacts']
    require(len(entries) == 6 and len({a['artifact_id'] for a in entries}) == 6, 'Wrong artifact inventory')
    root = Path.cwd().resolve()
    require({a['key'] for a in entries} == {'information', 'pilot', 'diagnostic', 'replication', 'fork', 'budget'},
            'Duplicate or unexpected artifact key')
    require(len({(root/a['directory']).resolve() for a in entries}) == 6, 'Duplicate artifact destination')
    all_output = []
    for a in entries:
        relative = PurePosixPath(a['directory'])
        require(not relative.is_absolute() and '..' not in relative.parts, 'Unsafe target path')
        require(str(relative).startswith('experiments/goal-progression/live-'), 'Unexpected target directory')
        directory = root / relative
        require(directory.resolve().is_relative_to(root), 'Target escapes repository')
        require(not (directory/'evidence.zip').exists(), 'Evidence already archived')
        require(a['bytes'] < 95_000_000, 'Artifact exceeds conservative Git file-size limit')
        directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='hiergoal-archive-') as temporary:
        temp = Path(temporary)
        for a in entries:
            target = root / a['directory']
            downloaded = temp / (str(a['artifact_id']) + '.zip')
            url = 'https://api.github.com/repos/Unjuno/hiergoal-lab/actions/artifacts/' + str(a['artifact_id']) + '/zip'
            proc = subprocess.run(['curl', '--fail', '--silent', '--show-error', '--location',
                                   '--max-time', '180', '--header', 'Authorization: Bearer ' + token,
                                   '--header', 'Accept: application/vnd.github+json', url,
                                   '--output', str(downloaded)], capture_output=True)
            require(proc.returncode == 0, 'Artifact download failed, curl exit ' + str(proc.returncode))
            data = downloaded.read_bytes()
            require(len(data) == a['bytes'], 'Artifact byte length mismatch')
            require(digest(data) == a['sha256'], 'Artifact SHA-256 mismatch')
            with zipfile.ZipFile(downloaded) as z:
                require(z.testzip() is None, 'Artifact CRC failed')
                names = z.namelist()
                require(len(names) == len(set(names)), 'Duplicate ZIP member')
                member_hashes = {n: digest(z.read(n)) for n in names if not n.endswith('/')}
                for original in a['copy_json']:
                    require(original in names, 'Missing original member ' + original)
                    parsed = json.loads(z.read(original))
                    require(isinstance(parsed, (dict, list)), 'Unexpected original JSON structure')
                    output = target / (PurePosixPath(original).stem + '_original.json')
                    require(not output.exists(), 'Original JSON destination already exists')
                    output.write_bytes(z.read(original))
                    all_output.append(str(output.relative_to(root)))
            with (target/'evidence.zip').open('xb') as stream:
                stream.write(data)
            receipt = {'artifact_id': a['artifact_id'], 'source_run_id': a['run_id'],
                       'original_name': a['name'], 'zip_bytes': len(data), 'zip_sha256': digest(data),
                       'crc': 'PASS', 'member_sha256': member_hashes,
                       'archive_workflow_run_id': os.environ['GITHUB_RUN_ID'],
                       'archive_source_commit': os.environ['GITHUB_SHA'],
                       'new_llm_api_requests': 0}
            write_json(target/'archive_verification.json', receipt)
            all_output.extend([str((target/'evidence.zip').relative_to(root)),
                               str((target/'archive_verification.json').relative_to(root))])
            print(json.dumps({'preserved': a['name'], 'bytes': len(data), 'sha256': digest(data)}), flush=True)

        by_key = {a['key']: root/a['directory'] for a in entries}
        analysis = root/'experiments/goal-progression/budget-aware-analysis-v0.1'
        current = by_key['budget']
        audit_dir = temp/'independent'
        report_dir = temp/'report'
        prior = temp/'prior_evidence_audit.json'
        run_analysis(analysis/'independent_prior_audit.py', '--replication', by_key['replication']/'evidence.zip',
                     '--fork', by_key['fork']/'evidence.zip', '--pilot', by_key['pilot']/'evidence.zip', '--output', prior)
        run_analysis(analysis/'independent_new_audit.py', '--archive', current/'evidence.zip', '--output', audit_dir,
                     '--expected-manifest', plan['manifest_sha256'], '--exclusions',
                     root/'experiments/goal-progression/budget-aware-gate-v0.1/exclusions.json')
        verified = json.loads((audit_dir/'audit.json').read_text())
        require(verified['status'] == 'PASS', 'Independent audit did not pass')
        for key in ['manifest_sha256', 'cases_sha256', 'slots_sha256']:
            require(verified[key] == plan[key], 'Frozen identity mismatch: ' + key)
        require(verified['primary']['decision'] == plan['expected_primary_decision'], 'Primary decision mismatch')
        require(verified['checks']['unique_valid_response_ids'] == plan['expected_valid_responses'], 'Response count mismatch')
        require(verified['checks']['all_slots'] == 896, 'Trial inventory mismatch')
        run_analysis(analysis/'build_budget_report.py', '--audit-dir', audit_dir,
                     '--summary', current/'summary_original.json', '--output', report_dir, '--prior-audit', prior)
        run_analysis(analysis/'plot_budget_results.py', '--audit', audit_dir/'audit.json', '--output', report_dir)
        artifacts = [(prior, 'prior_evidence_audit.json')]
        artifacts += [(audit_dir/n, ('independent_audit.json' if n == 'audit.json' else n))
                      for n in ['audit.json', 'failure_analysis.json', 'interventions.json', 'findings_ja.md']]
        artifacts += [(report_dir/n, n) for n in ['report_ja.md', 'trials_summary.csv', 'comparisons.csv',
                                                  'results.svg', 'results.png', 'results.pdf']]
        derived = {}
        for source, name in artifacts:
            output = current/name
            require(not output.exists(), 'Derivative already exists: ' + name)
            shutil.copyfile(source, output)
            derived[name] = digest(output.read_bytes())
            all_output.append(str(output.relative_to(root)))
        script_hashes = {p.name: digest(p.read_bytes()) for p in analysis.glob('*.py')}
        write_json(current/'reproduction_receipt.json', {
            'status': 'PASS', 'new_llm_api_requests': 0,
            'run_id': os.environ['GITHUB_RUN_ID'], 'source_commit': os.environ['GITHUB_SHA'],
            'primary_decision': verified['primary']['decision'],
            'valid_response_ids': verified['checks']['unique_valid_response_ids'],
            'script_sha256': script_hashes, 'derived_file_sha256': derived,
            'runtime': verified['runtime'],
            'meaning': 'Reproduced independently implemented analysis from the exact original ZIP; no additional model samples.'})
        all_output.append(str((current/'reproduction_receipt.json').relative_to(root)))
    list_path = Path(os.environ['RUNNER_TEMP'])/'hiergoal-archive-paths.txt'
    list_path.write_text('\n'.join(all_output)+'\n', encoding='utf-8')
    print(json.dumps({'status': 'PASS', 'written_files': len(all_output), 'new_llm_api_requests': 0}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args()
    archive(json.loads(args.plan.read_text(encoding='utf-8')))

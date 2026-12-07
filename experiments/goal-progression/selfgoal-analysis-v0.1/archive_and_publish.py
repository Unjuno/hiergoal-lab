#!/usr/bin/env python3
"""One-shot preservation and offline reproduction of the selfgoal evidence.

Run from the repository root in archive-selfgoal-v01.yml after adding ONLY the
READY plan. This program makes no inference calls, never executes artifact code,
and writes only the new run directory plus the workflow's temporary allowlist.
The parent fills artifact IDs, byte counts and hashes after observing the run.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

REPO = 'Unjuno/hiergoal-lab'
BRANCH = 'experiment/selfgoal-selective-v01'
EXP = 'experiments/goal-progression/selfgoal-selective-v0.1'
ANALYSIS = 'experiments/goal-progression/selfgoal-analysis-v0.1'
PLAN = ANALYSIS + '/archive_recovery_plan.json'
WORKFLOW = '.github/workflows/archive-selfgoal-v01.yml'
PART_BYTES = 80 * 1024 * 1024
BLOCK = 2 * 1024 * 1024
REQUIRED_SOURCES = (
    ANALYSIS + '/archive_and_publish.py', EXP + '/runner.py',
    EXP + '/independent_audit.py', ANALYSIS + '/build_report.py',
    EXP + '/exclusions.json', EXP + '/protocol_ja.md', EXP + '/theory_scope_ja.md',
    'experiments/goal-progression/budget-aware-gate-v0.1/runner.py',
    'experiments/goal-progression/coupled-cap-replication-v0.1/runner.py', WORKFLOW)
IDENTITIES = ('manifest_sha256', 'cases_sha256', 'candidate_ledger_sha256', 'slots_sha256')
REPORT_FILES = (
    'report_ja.md', 'report_data.json', 'provenance.json', 'cases.csv', 'trials.csv',
    'requests.csv', 'planner_events.csv', 'groups.csv', 'comparisons.csv', 'generation.csv',
    'revision_diagnostic.csv', 'revision_matrix.csv', 'generation_execution.csv',
    'failure_analysis.csv', 'interventions.csv', 'prior_results.csv', 'artifact_manifest.json',
    '01_primary.png', '01_primary.pdf', '02_goal_generation.png', '02_goal_generation.pdf',
    '03_costs.png', '03_costs.pdf', '04_mechanism.png', '04_mechanism.pdf')
ORIGINAL_JSON = ('manifest.json', 'preparation.json', 'summary.json', 'audit.json',
                 'budget.json', 'execution.json', 'planning_freeze.json', 'progress.json')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(BLOCK), b''):
            h.update(block)
    return h.hexdigest()


def object_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def safe_relative(name):
    p = PurePosixPath(name)
    require(name and not p.is_absolute() and '..' not in p.parts and '\\' not in name
            and '\n' not in name and '\r' not in name and ':' not in name,
            'Unsafe relative archive or repository path')
    require(str(p) == name.rstrip('/'), 'Noncanonical relative path')
    return p


def verify_plan(plan_path):
    root = Path.cwd().resolve()
    require(plan_path.resolve() == root / PLAN, 'Use the fixed archive plan path')
    plan = read_json(plan_path)
    require(plan.get('schema') == 'selfgoal-archive-v1' and plan.get('status') == 'READY', 'Archive plan is not READY')
    require(plan.get('repository') == REPO and plan.get('branch') == BRANCH, 'Plan repository or branch mismatch')
    require(os.environ.get('GITHUB_REPOSITORY') == REPO, 'Wrong workflow repository')
    require(os.environ.get('GITHUB_REF') == 'refs/heads/' + BRANCH, 'Wrong workflow branch')
    require(os.environ.get('GITHUB_RUN_ATTEMPT') == '1', 'Only archival attempt 1 is authorized')
    require(os.environ.get('GITHUB_EVENT_NAME') == 'push', 'Only the single plan-add push is authorized')
    head = git('rev-parse', 'HEAD')
    require(head == os.environ.get('GITHUB_SHA'), 'Workflow head mismatch')
    require(git('rev-parse', 'HEAD^') == plan['expected_before'], 'Pre-plan commit mismatch')
    event = read_json(os.environ['GITHUB_EVENT_PATH'])
    require(event.get('before') == plan['expected_before'] and event.get('after') == head,
            'Push identity mismatch')
    require(git('diff', '--name-status', '--no-renames', 'HEAD^', 'HEAD') == 'A\t' + PLAN,
            'The authorization commit must add only archive_recovery_plan.json')
    require(not git('status', '--porcelain'), 'Archive starts only from a clean checkout')
    require(re.fullmatch(r'[0-9a-f]{40}', plan['source_commit']) is not None, 'Invalid live source commit')
    require(type(plan['run_id']) is int and plan['run_id'] > 0 and plan.get('run_attempt') == 1, 'Invalid source run identity')
    target = f"experiments/goal-progression/live-selfgoal-selective-v0.1/run-{plan['run_id']}-attempt-1"
    require(plan['directory'] == target, 'Only the new selfgoal result directory may be written')
    require((root / target).resolve().is_relative_to(root), 'Result path escapes repository')
    require(not (root / target).exists(), 'Result directory already exists; refusing overwrite')
    for key in IDENTITIES:
        require(re.fullmatch(r'[0-9a-f]{64}', plan[key]) is not None, 'Invalid frozen digest')
    source_hashes = plan['source_sha256']
    require(set(REQUIRED_SOURCES).issubset(source_hashes), 'Missing frozen source hashes')
    for name, expected in source_hashes.items():
        p = root / safe_relative(name)
        require(p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(root), 'Missing or unsafe source file')
        require(file_hash(p) == expected, 'Source hash mismatch: ' + name)
    entries = plan['artifacts']
    require(len(entries) == 2 and {e['key'] for e in entries} == {'raw', 'prepare'}, 'Expected exactly raw and prepare artifacts')
    require(len({e['artifact_id'] for e in entries}) == 2, 'Duplicate artifact ID')
    for entry in entries:
        require(type(entry['artifact_id']) is int and entry['artifact_id'] > 0, 'Invalid artifact ID')
        require(entry['run_id'] == plan['run_id'], 'Artifact belongs to a different run')
        expected_name = ('selfgoal-live-' if entry['key'] == 'raw' else 'selfgoal-prepare-') + str(plan['run_id']) + '-1'
        require(entry['name'] == expected_name, 'Artifact name mismatch')
        require(type(entry['bytes']) is int and entry['bytes'] > 0, 'Invalid artifact byte count')
        require(re.fullmatch(r'[0-9a-f]{64}', entry['sha256']) is not None, 'Invalid artifact digest')
    require(plan['expected_primary_decision'] in ('PASS', 'FAIL', 'UNCERTAIN'), 'Invalid expected scientific decision')
    require(type(plan['expected_valid_responses']) is int and 0 <= plan['expected_valid_responses'] <= 14848,
            'Invalid expected response count')
    for key in ('prior_budget_audit', 'prior_evidence_audit'):
        if plan.get(key):
            name = plan[key]
            require(name in source_hashes, 'Historical audit requires an explicit hash')
            safe_relative(name)
    return plan


def artifact_download_config(token):
    """Encode headers for curl stdin without guessing the credential alphabet."""
    require(isinstance(token, str) and bool(token), 'Missing workflow artifact-read token')
    require(not any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in token),
            'Workflow token contains a control character')
    # In curl's double-quoted config syntax, backslashes and quotes must be
    # escaped. C0/C1 rejection above also rules out newline/header injection.
    escaped = token.replace('\\', '\\\\').replace('"', '\\"')
    return ('header = "Authorization: Bearer ' + escaped + '"\n'
            'header = "Accept: application/vnd.github+json"\n').encode('utf-8')


def download(entry, path, token):
    config = artifact_download_config(token)
    url = f"https://api.github.com/repos/{REPO}/actions/artifacts/{entry['artifact_id']}/zip"
    # curl does not forward Authorization to the cross-origin download redirect.
    # The credential is supplied on stdin, never through logs or persisted files.
    result = subprocess.run(['curl', '--config', '-', '--fail', '--silent', '--show-error', '--location',
                             '--proto', '=https', '--proto-redir', '=https', '--max-time', '600',
                             '--max-filesize', str(entry['bytes'] + 1), url, '--output', str(path)],
                            input=config, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(result.returncode == 0, 'Artifact download failed; credential-bearing diagnostics withheld')
    require(path.stat().st_size == entry['bytes'] and file_hash(path) == entry['sha256'],
            'Original ZIP size or SHA-256 mismatch')


def inspect_zip(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        require(len(names) == len(set(names)), 'Duplicate ZIP member')
        require(z.testzip() is None, 'ZIP CRC check failed')
        roots = [name[:-len('manifest.json')] for name in names if name == 'manifest.json' or name.endswith('/manifest.json')]
        require(len(roots) == 1, 'Ambiguous ZIP experiment root')
        hashes = {}
        for info in z.infolist():
            safe_relative(info.filename)
            require(not stat.S_ISLNK(info.external_attr >> 16), 'ZIP symlinks are not allowed')
            if info.is_dir():
                continue
            h = hashlib.sha256()
            with z.open(info) as f:
                for data in iter(lambda: f.read(BLOCK), b''):
                    h.update(data)
            hashes[info.filename] = {'bytes': info.file_size, 'sha256': h.hexdigest()}
        return roots[0], hashes


REASSEMBLER = r'''#!/usr/bin/env python3
"""Restore the byte-exact saved ZIP; no API calls or third-party dependencies."""
import argparse, hashlib, json, os, tempfile, zipfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--manifest',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
m=json.loads(a.manifest.read_text())
assert m['format']=='hiergoal-binary-archive-v1'
assert not a.output.exists(), 'Refusing to overwrite output'
a.output.parent.mkdir(parents=True,exist_ok=True)
h=hashlib.sha256(); total=0
fd,tmp=tempfile.mkstemp(prefix='restore-',suffix='.partial',dir=a.output.parent)
try:
 with os.fdopen(fd,'wb') as out:
  names=set()
  for part in m['parts']:
   name=part['name']
   assert Path(name).name==name and '/' not in name and '\\' not in name and name not in names
   names.add(name); src=a.manifest.parent/name
   assert src.is_file() and not src.is_symlink()
   ph=hashlib.sha256(); size=0
   with src.open('rb') as inp:
    for b in iter(lambda:inp.read(2*1024*1024),b''):
     ph.update(b);h.update(b);size+=len(b);total+=len(b);out.write(b)
   assert size==part['bytes'] and ph.hexdigest()==part['sha256'], 'Part mismatch'
 assert total==m['bytes'] and h.hexdigest()==m['sha256'], 'Whole ZIP mismatch'
 with zipfile.ZipFile(tmp) as z:assert z.testzip() is None, 'ZIP CRC mismatch'
 os.link(tmp,a.output)
 print(json.dumps({'bytes':total,'sha256':h.hexdigest(),'zip_crc':'PASS','output':str(a.output)}))
finally:
 Path(tmp).unlink(missing_ok=True)
'''


def preserve_zip(source, target, basename, part_bytes=PART_BYTES):
    size = source.stat().st_size
    require(part_bytes > 0 and part_bytes <= PART_BYTES, 'Invalid part bound')
    names = []
    with source.open('rb') as inp:
        for number in range((size + part_bytes - 1) // part_bytes):
            name = basename if size <= part_bytes else f'{basename}.part-{number+1:05d}'
            part = target / name
            h = hashlib.sha256()
            written = 0
            with part.open('xb') as out:
                while written < part_bytes:
                    data = inp.read(min(BLOCK, part_bytes - written))
                    if not data:
                        break
                    out.write(data); h.update(data); written += len(data)
            require(0 < written <= PART_BYTES, 'Invalid saved part size')
            names.append({'name': name, 'bytes': written, 'sha256': h.hexdigest()})
    storage = {'format': 'hiergoal-binary-archive-v1', 'logical_filename': basename,
               'bytes': size, 'sha256': file_hash(source), 'zip_crc': 'PASS',
               'part_limit_bytes': part_bytes, 'parts': names}
    write_json(target / (basename + '.manifest.json'), storage)
    # Verify the actual saved stream, including part order, without keeping a second ZIP.
    h = hashlib.sha256(); actual = 0
    for item in names:
        p = target / item['name']
        require(p.stat().st_size == item['bytes'] and file_hash(p) == item['sha256'], 'Saved part mismatch')
        with p.open('rb') as f:
            for data in iter(lambda: f.read(BLOCK), b''):
                actual += len(data); h.update(data)
    require(actual == size and h.hexdigest() == storage['sha256'], 'Saved whole-stream mismatch')
    return storage


def extract_json_only(source, prefix, destination):
    destination.mkdir()
    with zipfile.ZipFile(source) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.startswith(prefix):
                continue
            relative = info.filename[len(prefix):]
            if not relative.endswith('.json'):
                continue
            path = destination / safe_relative(relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as inp, path.open('xb') as out:
                shutil.copyfileobj(inp, out, BLOCK)


def run_analysis(label, *args):
    # Capturing prevents accidental raw-response dumps when an assertion fails.
    # Inference credentials are removed even though only offline modes are invoked.
    env = {k: v for k, v in os.environ.items() if not any(s in k for s in ('API_KEY', 'TOKEN'))}
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    p = subprocess.run([sys.executable, *map(str, args)], env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(p.returncode == 0, label + ' failed; raw diagnostics withheld')
    print(label + ': PASS', flush=True)


def archive(plan):
    root = Path.cwd().resolve(); target = root / plan['directory']
    token = os.environ.get('GH_TOKEN')
    require(token, 'Missing workflow artifact-read token')
    target.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='selfgoal-preserve-', dir=os.environ['RUNNER_TEMP']) as temporary:
        temp = Path(temporary); paths = {}; archive_receipts = {}
        for entry in plan['artifacts']:
            key = entry['key']; original = temp / (key + '.zip')
            download(entry, original, token)
            prefix, members = inspect_zip(original)
            basename = 'evidence.zip' if key == 'raw' else 'prepare_evidence.zip'
            storage = preserve_zip(original, target, basename)
            archive_receipts[key] = {**entry, 'zip_crc': 'PASS', 'member_hashes': members,
                                     'storage': storage, 'archive_prefix': prefix}
            paths[key] = (original, prefix)
            with zipfile.ZipFile(original) as z:
                copied = []
                for name in ORIGINAL_JSON:
                    member = prefix + name
                    if member in z.namelist():
                        data = z.read(member)
                        require(isinstance(json.loads(data), (dict, list)), 'Invalid original JSON')
                        output = ('prepare_' if key == 'prepare' else '') + Path(name).stem + '_original.json'
                        with (target / output).open('xb') as f:
                            f.write(data)
                        copied.append(output)
                archive_receipts[key]['original_json_copies'] = copied
            print(json.dumps({'preserved': key, 'bytes': entry['bytes'], 'sha256': entry['sha256'], 'parts': len(storage['parts'])}), flush=True)
        (target / 'reassemble_evidence.py').write_text(REASSEMBLER, encoding='utf-8')
        write_json(target / 'archive_verification.json', {
            'status': 'PASS', 'new_llm_api_requests': 0, 'artifacts': archive_receipts,
            'source_run_id': plan['run_id'], 'source_commit': plan['source_commit'],
            'archive_workflow_run_id': os.environ['GITHUB_RUN_ID'], 'archive_commit': os.environ['GITHUB_SHA'],
            'note': 'Original ZIP bytes, including encrypted reasoning fields, are preserved without decoding or displaying them.'})

        raw, prefix = paths['raw']; prepared, prep_prefix = paths['prepare']
        for name, key in [('manifest.json', 'manifest_sha256'), ('cases.json', 'cases_sha256'),
                          ('candidate_ledger.json', 'candidate_ledger_sha256'), ('slots.json', 'slots_sha256')]:
            for path, base in ((raw, prefix), (prepared, prep_prefix)):
                with zipfile.ZipFile(path) as z:
                    require(object_hash(json.loads(z.read(base + name))) == plan[key], 'Raw/prepare identity mismatch: ' + key)
        exp = root / EXP; analysis = root / ANALYSIS
        rawdir = temp / 'self-replay'; extract_json_only(raw, prefix, rawdir)
        require((rawdir / 'summary.json').exists(), 'Terminal summary missing: preserve raw evidence without a completed-report claim')
        identity = read_json(rawdir / 'execution.json')
        require(str(identity['run_id']) == str(plan['run_id']) and str(identity['run_attempt']) == '1'
                and identity['head_sha'] == plan['source_commit'] and identity['repository'] == REPO,
                'Raw execution identity mismatch')
        run_analysis('Frozen runner self replay', exp / 'runner.py', 'audit', '--output', rawdir)
        self_replay = read_json(rawdir / 'audit.json')
        require(self_replay['replay'] == 'PASS', 'Runner replay did not pass')
        require(self_replay == read_json(target / 'audit_original.json'), 'Runner replay differs from original self audit')
        shutil.copyfile(rawdir / 'audit.json', target / 'self_replay.json')
        audit = temp / 'independent'; prepare_audit = temp / 'prepare-independent'
        for source, out, extra in ((prepared, prepare_audit, ['--prepare-only']), (raw, audit, [])):
            run_analysis('Independent prepare audit' if extra else 'Independent live audit', exp / 'independent_audit.py',
                         '--archive', source, '--output', out, '--expected-manifest', plan['manifest_sha256'],
                         '--exclusions', exp / 'exclusions.json', *extra)
        verified = read_json(audit / 'audit.json')
        require(verified['status'] == 'PASS', 'Independent audit is not real-data PASS; MOCK_ONLY is forbidden')
        require(read_json(prepare_audit / 'audit.json')['status'] == 'APPARATUS_PASS', 'Prepare audit failed')
        for key in IDENTITIES:
            require(verified[key] == plan[key], 'Independent frozen identity mismatch: ' + key)
        require(verified['primary']['decision'] == plan['expected_primary_decision'], 'Scientific decision mismatch')
        # The independent auditor rejects duplicate or unassigned response IDs.
        # Its response_statuses inventory counts every verified valid response.
        require(sum(verified['response_statuses'].values()) == plan['expected_valid_responses']
                == self_replay['valid_responses'], 'Response inventory mismatch')
        require(verified['checks']['full_slot_inventory'] == 1536, 'Trial inventory mismatch')
        report = temp / 'report'
        report_args = [analysis / 'build_report.py', '--archive', raw, '--audit-dir', audit, '--output', report,
                       '--run-id', str(plan['run_id']), '--source-commit', plan['source_commit'],
                       '--source-blob', git('hash-object', str(exp / 'runner.py')),
                       '--workflow-url', f"https://github.com/{REPO}/actions/runs/{plan['run_id']}"]
        for key, flag in [('prior_budget_audit', '--prior-budget-audit'), ('prior_evidence_audit', '--prior-evidence-audit')]:
            if plan.get(key):
                report_args.extend([flag, root / plan[key]])
        run_analysis('Report and figures from verified evidence', *report_args)
        files = [(audit / name, 'independent_audit.json' if name == 'audit.json' else name)
                 for name in ('audit.json', 'failure_analysis.json', 'interventions.json', 'findings_ja.md')]
        files += [(prepare_audit / 'audit.json', 'prepare_independent_audit.json')]
        files += [(report / name, name) for name in REPORT_FILES]
        for source, name in files:
            require(source.is_file() and not source.is_symlink() and not (target / name).exists(), 'Missing or duplicate allowed derivative: ' + name)
            require(source.stat().st_size <= PART_BYTES, 'Derivative exceeds Git size bound: ' + name)
            shutil.copyfile(source, target / name)
        derived = {p.name: {'bytes': p.stat().st_size, 'sha256': file_hash(p)}
                   for p in sorted(target.iterdir()) if p.is_file()}
        write_json(target / 'reproduction_receipt.json', {
            'status': 'PASS', 'new_llm_api_requests': 0, 'source_run_id': plan['run_id'],
            'source_commit': plan['source_commit'], 'archive_run_id': os.environ['GITHUB_RUN_ID'],
            'archive_commit': os.environ['GITHUB_SHA'], 'plan_sha256': file_hash(root / PLAN),
            'source_sha256': plan['source_sha256'], 'derived_file_sha256_and_bytes': derived,
            'primary_decision': verified['primary']['decision'], 'valid_response_ids': plan['expected_valid_responses'],
            'runtime': verified['runtime'], 'meaning': 'Integrity and offline reproduction PASS; the scientific result is the separate primary_decision.'})
        (target / 'EVIDENCE_README_ja.md').write_text(
            '# 原証拠と再現結果\n\n原 ZIP はバイト列を保持し、SHA-256・長さ・ZIP CRC を照合しています。'
            '80 MiB を超える ZIP は連番 part に分割しています。各 *.zip.manifest.json に順序、長さ、SHA-256 があります。\n\n'
            '分割されている場合は、新しい出力パスを指定して復元してください。\n\n'
            '```bash\npython reassemble_evidence.py --manifest evidence.zip.manifest.json --output /tmp/selfgoal-evidence.zip\n'
            'python reassemble_evidence.py --manifest prepare_evidence.zip.manifest.json --output /tmp/selfgoal-prepare.zip\n```\n\n'
            '未分割の evidence.zip / prepare_evidence.zip はそのまま利用できます。元証拠内の暗号化 reasoning は原バイトのまま保存し、内容は表示・復号しません。'
            'report_ja.md が研究結論、independent_audit.json が独立監査、reproduction_receipt.json が再現の記録です。'
            '保存・再現処理の PASS は、研究仮説の PASS を意味しません。新しいモデル API 呼出しは 0 件です。\n', encoding='utf-8')
    paths = sorted(str(p.relative_to(root)) for p in target.iterdir() if p.is_file())
    require(len(paths) == len(list(target.iterdir())), 'Unexpected nested output')
    require(all((root / p).stat().st_size <= PART_BYTES for p in paths), 'A saved file exceeds 80 MiB')
    allowlist = Path(os.environ['RUNNER_TEMP']) / 'hiergoal-selfgoal-archive-paths.txt'
    allowlist.write_text('\n'.join(paths) + '\n', encoding='utf-8')
    print(json.dumps({'status': 'PASS', 'primary_decision': plan['expected_primary_decision'],
                      'new_llm_api_requests': 0, 'written_files': len(paths), 'directory': plan['directory']}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--verify-plan-only', action='store_true')
    args = parser.parse_args()
    frozen_plan = verify_plan(args.plan)
    if args.verify_plan_only:
        print('ONE_TIME_PLAN_GATE: PASS')
    else:
        archive(frozen_plan)

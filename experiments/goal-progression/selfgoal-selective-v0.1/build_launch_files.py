#!/usr/bin/env python3
"""Generate a hash-bound, one-shot Actions workflow and its authorization JSON locally."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

BRANCH = "experiment/selfgoal-selective-v01"
EXP_DIR = "experiments/goal-progression/selfgoal-selective-v0.1"
WORKFLOW_PATH = ".github/workflows/selfgoal-selective-v01.yml"
AUTH_PATH = "experiments/goal-progression/authorizations/selfgoal-selective-v0.1-20261207.json"
LEGACY_BLOB = "a1af2622a582bd5cfb9e8e76e81d8db5b7594d91"
BASE_BLOB = "528ee64525674d8fe802dbdb2e4aa781cb963c92"
REASON = (
    "The user explicitly requested further real API experiments to complete the research and stated that credits expire in a few hours today. "
    "This new frozen experiment has an USD8 conservative usage-estimate ceiling and a 7200-second API-admission limit; "
    "the ceiling is not a verified account balance and no credit-expiration timestamp is asserted."
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def git_blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


TEMPLATE = """name: Self-generated selective goal comparison v0.1
on:
  push:
    branches: [experiment/selfgoal-selective-v01]
    paths:
      - '.github/workflows/selfgoal-selective-v01.yml'
      - 'experiments/goal-progression/selfgoal-selective-v0.1/**'
      - 'experiments/goal-progression/authorizations/selfgoal-selective-v0.1-20261207.json'
permissions:
  contents: read
  actions: read
concurrency:
  group: selfgoal-selective-v01
  cancel-in-progress: false
env:
  EXP_DIR: experiments/goal-progression/selfgoal-selective-v0.1
jobs:
  prepare:
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    outputs:
      manifest: ${{ steps.verify.outputs.manifest }}
      cases: ${{ steps.verify.outputs.cases }}
      candidates: ${{ steps.verify.outputs.candidates }}
      slots: ${{ steps.verify.outputs.slots }}
      authorized: ${{ steps.verify.outputs.authorized }}
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262
        with:
          persist-credentials: false
          fetch-depth: 2
      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065
        with:
          python-version: '3.13.5'
      - name: Prepare fixed public sampling and verify the offline apparatus
        run: |
          set -euo pipefail
          python "$EXP_DIR/runner.py" prepare --output "$RUNNER_TEMP/selfgoal-prepare"
      - name: Verify all frozen inputs and the one-time authorization
        id: verify
        run: |
          python - <<'PY'
          import os,json,subprocess
          from pathlib import Path
          exp=Path(os.environ['EXP_DIR'])
          root=Path(os.environ['RUNNER_TEMP'])/'selfgoal-prepare'
          prep=json.loads((root/'preparation.json').read_text())
          manifest=json.loads((root/'manifest.json').read_text())
          def blob(path):
              return subprocess.check_output(['git','hash-object',str(path)],text=True).strip()
          expected=__EXPECTED_DICT__
          expected['workflow_blob']=blob('.github/workflows/selfgoal-selective-v01.yml')
          files={'runner_blob':exp/'runner.py','protocol_blob':exp/'protocol_ja.md',
                 'theory_blob':exp/'theory_scope_ja.md','exclusions_blob':exp/'exclusions.json',
                 'test_blob':exp/'test_offline.py','auditor_blob':exp/'independent_audit.py',
                 'legacy_blob':exp.parent/'budget-aware-gate-v0.1/runner.py',
                 'base_blob':exp.parent/'coupled-cap-replication-v0.1/runner.py'}
          for key,path in files.items():
              assert blob(path)==expected[key],('source mismatch',key)
          for key in ('manifest_sha256','cases_sha256','candidate_ledger_sha256','slots_sha256'):
              assert prep[key]==expected[key],('preparation mismatch',key)
          assert prep['apparatus']=='PASS'
          assert prep['assigned_executor_trials']==expected['assigned_executor_trials']==1536
          assert prep['max_requests']==expected['max_requests']==14848
          assert prep['checks']['prior_public_overlap']==0
          assert prep['checks']['stratum_counts']==expected['stratum_counts']
          assert prep['checks']['diagnostic_cases']==expected['diagnostic_cases']
          assert manifest['budget_nano_usd']==expected['budget_nano_usd']==8000000000
          assert manifest['max_duration_seconds']==expected['max_duration_seconds']==7200
          assert manifest['model']==expected['model']=='gpt-6-luna'
          assert manifest['workers']==8 and manifest['retries']==0
          authpath=Path('experiments/goal-progression/authorizations/selfgoal-selective-v0.1-20261207.json')
          authorized=False
          if authpath.exists():
              assert os.environ['GITHUB_REF']=='refs/heads/experiment/selfgoal-selective-v01'
              assert os.environ['GITHUB_RUN_ATTEMPT']=='1'
              assert json.loads(authpath.read_text())==expected
              assert subprocess.check_output(['git','diff','--name-status','--no-renames','HEAD^','HEAD'],text=True).strip()=='A\\t'+str(authpath)
              authorized=True
          outputs={'manifest':prep['manifest_sha256'],'cases':prep['cases_sha256'],
                   'candidates':prep['candidate_ledger_sha256'],'slots':prep['slots_sha256'],
                   'authorized':str(authorized).lower()}
          with open(os.environ['GITHUB_OUTPUT'],'a') as f:
              for key,value in outputs.items():
                  f.write(key+'='+value+'\\n')
          print('AUTHORIZATION',json.dumps(outputs,sort_keys=True))
          PY
      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02
        if: always()
        with:
          name: selfgoal-prepare-${{ github.run_id }}-${{ github.run_attempt }}
          path: ${{ runner.temp }}/selfgoal-prepare
          if-no-files-found: warn
          retention-days: 90
  live:
    needs: prepare
    if: github.run_attempt == 1 && needs.prepare.outputs.authorized == 'true'
    runs-on: ubuntu-24.04
    timeout-minutes: 140
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262
        with:
          persist-credentials: false
      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065
        with:
          python-version: '3.13.5'
      - name: Run the bounded real-API planner and executor comparison
        timeout-minutes: 126
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
          EXPECTED_MANIFEST: ${{ needs.prepare.outputs.manifest }}
          EXPECTED_CASES: ${{ needs.prepare.outputs.cases }}
          EXPECTED_CANDIDATES: ${{ needs.prepare.outputs.candidates }}
          EXPECTED_SLOTS: ${{ needs.prepare.outputs.slots }}
        run: |
          set -euo pipefail
          test -n "$OPENAI_API_KEY"
          python "$EXP_DIR/runner.py" live --approve-paid-api --expected-manifest "$EXPECTED_MANIFEST" --expected-cases "$EXPECTED_CASES" --expected-candidates "$EXPECTED_CANDIDATES" --expected-slots "$EXPECTED_SLOTS" --output "$RUNNER_TEMP/selfgoal-live"
      - name: Save execution identity and replay all available terminal evidence
        if: always()
        run: |
          set -euo pipefail
          python - <<'PY'
          import os,json,platform,datetime
          from pathlib import Path
          out=Path(os.environ['RUNNER_TEMP'])/'selfgoal-live'
          out.mkdir(parents=True,exist_ok=True)
          identity={'repository':os.environ['GITHUB_REPOSITORY'],'run_id':os.environ['GITHUB_RUN_ID'],
                    'run_attempt':os.environ['GITHUB_RUN_ATTEMPT'],'head_sha':os.environ['GITHUB_SHA'],
                    'python':platform.python_version(),'client_platform':platform.platform(),
                    'provider_hardware_clock_internal_batch':'unobserved','max_concurrency':8,
                    'api_admission_limit_seconds':7200,'conservative_usage_limit_usd':8,
                    'recorded_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
          (out/'execution.json').write_text(json.dumps(identity,indent=2)+'\\n')
          PY
          if test -f "$RUNNER_TEMP/selfgoal-live/summary.json"; then
            python "$EXP_DIR/runner.py" audit --output "$RUNNER_TEMP/selfgoal-live"
            cat "$RUNNER_TEMP/selfgoal-live/summary.json"
          else
            echo 'Incomplete evidence; retain raw records and partial plans/trials. No completed-performance claim.'
            exit 1
          fi
      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02
        if: always()
        with:
          name: selfgoal-live-${{ github.run_id }}-${{ github.run_attempt }}
          path: ${{ runner.temp }}/selfgoal-live
          if-no-files-found: warn
          retention-days: 90
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-directory", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--prepared", type=Path)
    parser.add_argument("--output-directory", type=Path)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    source = args.source_directory.resolve()
    prepared = args.prepared or source / "offline-prepare-v2"
    output = args.output_directory or source
    prep = json.loads((prepared / "preparation.json").read_text())
    manifest = json.loads((prepared / "manifest.json").read_text())
    for file_name, key in (("manifest.json", "manifest_sha256"), ("cases.json", "cases_sha256"),
                           ("candidate_ledger.json", "candidate_ledger_sha256"), ("slots.json", "slots_sha256")):
        assert digest(json.loads((prepared / file_name).read_text())) == prep[key]
    # Import performs only immutable dependency checks; no prepare/live entrypoint runs.
    spec = importlib.util.spec_from_file_location("selfgoal_launch_source", source / "runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    assert digest(runner.MANIFEST) == prep["manifest_sha256"], "prepare the final source before generating launch files"
    assert manifest["budget_nano_usd"] == 8_000_000_000 and manifest["max_duration_seconds"] == 7200
    expected = {}
    for key, name in (("runner_blob", "runner.py"), ("protocol_blob", "protocol_ja.md"),
                      ("theory_blob", "theory_scope_ja.md"), ("exclusions_blob", "exclusions.json"),
                      ("test_blob", "test_offline.py"), ("auditor_blob", "independent_audit.py")):
        expected[key] = git_blob((source / name).read_bytes())
    expected.update({"legacy_blob": LEGACY_BLOB, "base_blob": BASE_BLOB,
                     **{key: prep[key] for key in ("manifest_sha256", "cases_sha256", "candidate_ledger_sha256", "slots_sha256")},
                     "assigned_executor_trials": 1536, "max_requests": 14848,
                     "budget_nano_usd": 8_000_000_000, "max_duration_seconds": 7200,
                     "stratum_counts": prep["checks"]["stratum_counts"],
                     "diagnostic_cases": prep["checks"]["diagnostic_cases"], "model": "gpt-6-luna", "reason": REASON})
    workflow = TEMPLATE.replace("__EXPECTED_DICT__", repr(expected))
    assert "__EXPECTED_DICT__" not in workflow
    auth = dict(expected, workflow_blob=git_blob(workflow.encode()))
    workflow_file = output / Path(WORKFLOW_PATH).name
    auth_file = output / Path(AUTH_PATH).name
    if not args.check_only:
        output.mkdir(parents=True, exist_ok=True)
        workflow_file.write_text(workflow)
        auth_file.write_text(json.dumps(auth, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"check_only": args.check_only, "workflow_file": str(workflow_file),
                      "workflow_repository_path": WORKFLOW_PATH, "workflow_blob": auth["workflow_blob"],
                      "authorization_file": str(auth_file), "authorization_repository_path": AUTH_PATH,
                      "authorization": auth}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

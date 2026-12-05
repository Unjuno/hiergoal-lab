"""Check one new authorization-only commit, bound to offline prepared digest."""
import json,os,subprocess
from pathlib import Path
import extension as c
def git(*args):
    return subprocess.check_output(["git",*args],text=True).strip()
def main():
    m=c.manifest()
    h=c.digest(m)
    result={"authorized":"false","expected_manifest":""}
    if os.environ.get("GITHUB_REF")=="refs/heads/main" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1":
        event=os.environ.get("GITHUB_EVENT_NAME")
        if event=="workflow_dispatch" and os.environ.get("WORKFLOW_MODE")=="live":
            if os.environ.get("EXPECTED_MANIFEST")!=h:raise ValueError("manifest mismatch")
            result={"authorized":"true","expected_manifest":h}
        elif event=="push":
            parent=git("rev-parse","HEAD^")
            changed=git("diff","--name-status","--no-renames",parent,"HEAD").splitlines()
            path="experiments/goal-progression/authorizations/extension-control-v0.1-20261205.json"
            if any(line.endswith("\t"+path) for line in changed):
                if changed!=["A\t"+path]:raise ValueError("authorization-only addition required")
                a=json.loads(Path(path).read_text())
                expected={"source_commit":parent,"expected_manifest":h,"model":"gpt-6-luna","max_requests":m["max_actual_requests"],"user_authorized":True}
                if a!=expected:raise ValueError("authorization mismatch")
                result={"authorized":"true","expected_manifest":h}
    if result["authorized"]=="true" and c.acceptance(m)["apparatus"]!="PASS":
        raise ValueError("Offline acceptance not met")
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        for k,v in result.items():f.write(k+"="+v+"\n")
    print(json.dumps(result))
if __name__=="__main__":main()

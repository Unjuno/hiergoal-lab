# 2026-12-03 corrected-wire probe: expired credential

Original run: https://github.com/Unjuno/hiergoal-lab/actions/runs/47096348921
Artifact ID: 15714140608; original ZIP SHA-256:
a41ffd39f17d345ebaf44bc9beb8af35be316ac22f3ef83d6cef967dcdfce4c7

The four sanitized files were retrieved from that artifact, not generated as observations.
The first request reached HTTP 401 with code expired_secret_key. The corrected wire
hash matches the diagnostic; response/usage are absent. The JSON input fix remains
unvalidated by live inference. This is a non-research diagnostic, not a task outcome.

Second dispatch https://github.com/Unjuno/hiergoal-lab/actions/runs/47098108438
failed authorization, skipped the API step and produced no artifact. Do not interpret
it as a second HTTP failure. Preserve both Actions records.

Original file SHA-256:
- http-error-wire.jsonl: 75474f6244ce4e09bbbbf3c20b397c25f9c17f57f9b088786a0f756befcb8e4b
- result.json: 7271f29495ea7190e0a0f3d6b39e32b74a5b50399b011165b385d3bb24e1dedc
- http-error.json: 04e3532f3d3c2e242bdd0c05d467efad111cbeee7fef8386b56e5d805ea8c23d
- authorization.json: 00e047a17b983033b34aa4c35d91bd62dd245ac347f76833d200f9ef6bf7b501

Owner must update OPENAI_API_KEY if not already replaced with a valid key.
At the new main commit, the unchanged one-probe-per-commit policy permits one
explicit diagnostic dispatch after credential replacement; no automatic paid
execution. Do not dispatch twice or launch screen until the diagnostic succeeds.

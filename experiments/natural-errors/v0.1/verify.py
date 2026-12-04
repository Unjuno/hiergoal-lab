# SPDX-License-Identifier: Apache-2.0
"""Verify frozen evidence and reproduce one-step results with networking disabled."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import socket

from replay import replay

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]


def no_network(*args, **kwargs):
    raise RuntimeError("Natural-error evidence verification is offline only")


def verify(output):
    frozen = json.loads((HERE / "FROZEN_MANIFEST.json").read_text())
    for relative, expected in frozen["files"].items():
        path = HERE / relative
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Frozen evidence changed: {relative}")
    for relative, expected in frozen["repository_files"].items():
        if hashlib.sha256((REPO / relative).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Frozen public task implementation changed: {relative}")
    original_connect = socket.socket.connect
    socket.socket.connect = no_network
    try:
        path = HERE / "evidence/normal-proposals.json.gz"
        actual = replay(json.loads(gzip.decompress(path.read_bytes())))
        actual["corpus_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    finally:
        socket.socket.connect = original_connect
    expected = json.loads(gzip.decompress((HERE / "evidence/replay.json.gz").read_bytes()))
    if actual != expected:
        raise ValueError("Reproduced results differ from the frozen record")
    output.mkdir(parents=True, exist_ok=True)
    receipt = {"integrity": "PASS", "replay_matches_frozen": True,
               "network_disabled_during_replay": True, "new_model_requests": 0,
               "primary_trials": actual["primary_trials"], "proposals": actual["proposals"],
               "research_decision": actual["decision"],
               "frozen_manifest_sha256": hashlib.sha256((HERE / "FROZEN_MANIFEST.json").read_bytes()).hexdigest()}
    (output / "verification.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(receipt, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/natural-error-replay"))
    args = parser.parse_args()
    verify(args.output)


if __name__ == "__main__":
    main()

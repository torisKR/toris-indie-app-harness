#!/usr/bin/env python3
"""Run the synthetic Reward Guard examples without modifying any input."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent / "examples"


def snapshot(path):
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_size, path.stat().st_mtime_ns


def run_check(binary, source, json_output=False):
    args = [str(binary), "check", str(source)]
    if json_output:
        args.append("--json")
    return subprocess.run(args, capture_output=True, timeout=15, check=False)


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 verify_examples.py PATH_TO_BUILT_REWARD_GUARD", file=sys.stderr)
        return 2
    binary = Path(sys.argv[1]).resolve()
    if not binary.is_file():
        print("Build the reward-guard binary before running examples.", file=sys.stderr)
        return 2
    index = json.loads((BASE / "expected-exits.json").read_text(encoding="utf-8"))
    files = sorted(BASE.glob("*.json"))
    before = {p: snapshot(p) for p in files}
    for name, expectation in index.items():
        source = BASE / name
        as_json = run_check(binary, source, True)
        repeated = run_check(binary, source, True)
        human = run_check(binary, source)
        assert as_json.returncode == repeated.returncode == human.returncode == expectation["exit"], (
            name, "unexpected exit", as_json.returncode, human.returncode, expectation["exit"]
        )
        assert as_json.stdout == repeated.stdout, (name, "nondeterministic JSON output")
        if expectation["exit"] == 2:
            assert not as_json.stdout and not human.stdout, (name, "invalid input produced partial stdout")
        else:
            expect = json.loads((BASE / expectation["expected"]).read_text(encoding="utf-8"))
            report = json.loads(as_json.stdout)
            assert report == expect, (name, "unexpected JSON report", report, expect)
            assert human.stdout.strip(), (name, "empty human report")
            human_text = human.stdout.decode("utf-8").lower()
            assert any(word in human_text for word in ("local", "fixture", "synthetic", "offline")), (name, "human report omitted local scope")
            for attempt in expect["attempts"]:
                assert attempt["attempt_id"] in human_text, (name, "missing attempt ID in human output")
                assert attempt["status"] in human_text, (name, "missing attempt status in human output")
                for violation in attempt["violations"]:
                    assert violation in human_text, (name, "missing violation in human output")
        print(f"{name}: expected exit {expectation['exit']} PASS")
    assert before == {p: snapshot(p) for p in files}, "fixture file changed"
    print(f"{len(index)}/{len(index)} fixture cases, JSON repeat determinism and input snapshots PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

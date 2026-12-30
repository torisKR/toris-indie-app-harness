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


def run_check(binary, source, json_output=False, expected_ids=(), json_first=False):
    args = [str(binary), "check", str(source)]
    if json_output and json_first:
        args.append("--json")
    for attempt_id in expected_ids:
        args.extend(("--expect-reward", attempt_id))
    if json_output and not json_first:
        args.append("--json")
    return subprocess.run(args, capture_output=True, timeout=15, check=False)


def verify_expected_rewards(binary, index):
    # Apply independently declared test intent to unchanged observed fixtures.
    # Compute complete expected reports from the pre-existing fixture
    # expectations, not from the binary under test.
    cases = (
        ("03-interleaved-no-reward.json", "a-dismissed", 1),
        ("03-interleaved-no-reward.json", "z-reward", 0),
        ("02-late-callback-replay.json", "demo-late", 0),
    )
    for name, attempt_id, exit_code in cases:
        source = BASE / name
        expect = json.loads((BASE / index[name]["expected"]).read_text(encoding="utf-8"))
        attempt = next(a for a in expect["attempts"] if a["attempt_id"] == attempt_id)
        attempt["expected_reward"] = True
        if exit_code == 1:
            assert attempt["status"] == "pass" and attempt["earned_callbacks"] == 0
            attempt["status"] = "fail"
            attempt["violations"] = ["missing_expected_reward_callback"]
            expect["summary"]["pass"] -= 1
            expect["summary"]["fail"] += 1

        expected_ids = (attempt_id,)
        as_json = run_check(binary, source, True, expected_ids)
        repeated = run_check(binary, source, True, expected_ids)
        json_first = run_check(binary, source, True, expected_ids, json_first=True)
        human = run_check(binary, source, expected_ids=expected_ids)
        assert all(run.returncode == exit_code for run in (as_json, repeated, json_first, human)), (
            name, attempt_id, "unexpected exit", as_json.returncode, repeated.returncode,
            json_first.returncode, human.returncode, exit_code,
        )
        assert all(not run.stderr for run in (as_json, repeated, json_first, human)), (
            name, attempt_id, "valid report emitted stderr"
        )
        assert as_json.stdout == repeated.stdout == json_first.stdout, (
            name, attempt_id, "nondeterministic JSON or option-order drift"
        )
        report = json.loads(as_json.stdout)
        assert report == expect, (name, attempt_id, "unexpected JSON report", report, expect)
        human_text = human.stdout.decode("utf-8").lower()
        assert any(word in human_text for word in ("local", "fixture", "synthetic", "offline"))
        line = next((line for line in human_text.splitlines() if line.startswith(attempt_id + ":")), "")
        assert attempt["status"] in line, (name, attempt_id, "missing status in human output")
        assert "expected reward=true" in line, (name, attempt_id, "missing expectation marker in human output")
        assert human_text.count("expected reward=true") == 1, (name, attempt_id, "unexpected expectation marker")
        for violation in attempt["violations"]:
            assert violation in line, (name, attempt_id, "missing violation in human output")
        print(f"{name} --expect-reward {attempt_id}: expected exit {exit_code} PASS")
    return len(cases)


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
    expected_count = verify_expected_rewards(binary, index)
    assert before == {p: snapshot(p) for p in files}, "fixture file changed"
    print(f"{len(index)}/{len(index)} fixture cases and {expected_count}/{expected_count} expected-reward cases, JSON repeat determinism and input snapshots PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Smoke-test the documented synthetic examples with a local impact-plan binary."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def fingerprint(paths):
    return [
        (path.stat().st_size, path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).digest())
        for path in paths
    ]


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path, help="path to a built impact-plan binary")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    here = Path(__file__).resolve().parent
    config = here / "impact-config.json"
    expected_file = here / "expected.json"
    fixtures = json.loads(expected_file.read_text(encoding="utf-8"))
    inputs = sorted(set([config, expected_file, *(here / item["file"] for item in fixtures)]))
    before = fingerprint(inputs)
    passed = 0
    for case in fixtures:
        cmd = [
            str(binary), "plan", "--config", str(config), "--changes", str(here / case["file"]), "--json",
        ]
        if case["complete"]:
            cmd.append("--complete")
        result = subprocess.run(cmd, capture_output=True, check=False, timeout=10)
        repeat = subprocess.run(cmd, capture_output=True, check=False, timeout=10)
        require(
            (result.returncode, result.stdout, result.stderr)
            == (repeat.returncode, repeat.stdout, repeat.stderr),
            f"{case['name']}: nondeterministic run",
        )
        require(
            result.returncode == case["exit"],
            f"{case['name']}: exit {result.returncode} != {case['exit']}",
        )
        if result.returncode == 0:
            require(len(result.stdout.splitlines()) == 1, f"{case['name']}: stdout not one JSON line")
            require(
                canonical(json.loads(result.stdout)) == canonical(case["output"]),
                f"{case['name']}: output mismatch",
            )
        else:
            require(not result.stdout.strip(), f"{case['name']}: unexpected success stdout")
        print(f"PASS {case['name']} (exit {result.returncode})")
        passed += 1
    require(fingerprint(inputs) == before, "documented inputs were modified")
    print(f"{passed}/{len(fixtures)} documented scenarios passed; repeat outputs and input fingerprints unchanged")


if __name__ == "__main__":
    main()

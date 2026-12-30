#!/usr/bin/env python3
"""Verify synthetic ci-head-audit examples locally, without contacting a CI provider."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def unique_pairs(pairs):
    output = {}
    for key, value in pairs:
        require(key not in output, f"duplicate output key: {key}")
        output[key] = value
    return output


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(path):
    metadata = path.stat()
    return metadata.st_size, metadata.st_mtime_ns, hashlib.sha256(path.read_bytes()).digest()


def run(command):
    output = subprocess.run(command, cwd=Path(__file__).resolve().parent,
                            capture_output=True, timeout=10, check=False)
    return output.returncode, output.stdout, output.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="absolute or relative path to a built ci-head-audit executable")
    binary = parser.parse_args().binary.resolve(strict=True)
    here = Path(__file__).resolve().parent
    expected_path = here / "expected.json"
    cases = json.loads(expected_path.read_text(encoding="utf-8"))
    inputs = [expected_path, *(here / case["file"] for case in cases)]
    before = [fingerprint(path) for path in inputs]
    for case in cases:
        fixture = (here / case["file"]).resolve(strict=True)
        command = [str(binary), "check", str(fixture), "--json"]
        code, stdout, stderr = run(command)
        name = case["file"]
        require((code, stdout, stderr) == run(command), f"{name}: repeat results differ")
        require(code == case["exit"], f"{name}: expected exit {case['exit']}, got {code}; stderr={stderr!r}")
        if code in (0, 1):
            require(len(stdout.splitlines()) == 1, f"{name}: expected a single JSON line")
            parsed = json.loads(stdout.decode("utf-8"), object_pairs_hook=unique_pairs)
            require(canonical(parsed) == canonical(case["output"]), f"{name}: unexpected JSON: {parsed!r}")
        else:
            # Invalid input must never emit a normal pass/blocked report.
            try:
                parsed = json.loads(stdout.decode("utf-8"), object_pairs_hook=unique_pairs)
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = None
            require(not (isinstance(parsed, dict) and parsed.get("status") in ("pass", "blocked")),
                    f"{name}: invalid input unexpectedly emitted a normal audit JSON report")
        print(f"PASS {name} (exit {code})")
    require(before == [fingerprint(path) for path in inputs], "documented input files were modified")
    print(f"{len(cases)}/{len(cases)} documented synthetic scenarios passed; repeat results and input fingerprints unchanged")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Run the real release-matrix CLI against all AAB guide fixtures."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from generate_aab_demo import generate


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(root):
    return {
        path.relative_to(root).as_posix(): (path.stat().st_size, sha256(path))
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def check_scenario(binary, root, scenario, *, exit_code, outcome):
    # Verify reproducible artifact/plan bytes independently of the verifier.
    fixture = root / scenario
    generate(fixture, scenario)
    baseline = fingerprint(fixture)
    generate(root / f"{scenario}-repeat", scenario)
    require(
        fingerprint(root / f"{scenario}-repeat") == baseline,
        f"{scenario}: fixture bytes not reproducible",
    )
    cmd = [
        str(binary),
        "verify",
        "--plan", str(fixture / "release-plan.toml"),
        "--dist", str(fixture / "dist"),
        "--format", "json",
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
    require(
        result.returncode == exit_code,
        f"{scenario}: expected code {exit_code}, got {result.returncode}",
    )
    require(result.stderr == b"", f"{scenario}: unexpected stderr")
    report = json.loads(result.stdout)
    require(report["schema_version"] == 1, f"{scenario}: wrong report schema")
    require(report["kind"] == "mobile-release-matrix-report", f"{scenario}: wrong kind")
    require(report["outcome"] == outcome, f"{scenario}: wrong outcome")
    require(
        report["plan_sha256"] == baseline["release-plan.toml"][1],
        f"{scenario}: plan SHA-256 mismatch",
    )
    require(len(report["slots"]) == (2 if scenario == "mixed" else 1),
            f"{scenario}: incorrect number of slots")
    slots = {slot["slot_id"]: slot for slot in report["slots"]}
    android = slots["forest-android"]
    require(android["platform"] == "android", f"{scenario}: wrong platform")
    require(android["artifact"] == "forest.aab", f"{scenario}: wrong path")
    require(android["destination"] == "com.example.forest", f"{scenario}: wrong destination")
    expected = {"app_id": "com.example.forest", "version": "1.4.0", "build": "130"}
    require(android["expected"] == expected, f"{scenario}: wrong expected identity")
    require(
        android["artifact_bytes"] == baseline["dist/forest.aab"][0],
        f"{scenario}: incorrect byte length",
    )
    require(android["status"] == outcome, f"{scenario}: wrong Android slot status")
    if scenario == "incomplete":
        require(android["observed"] is None, "incomplete: observed identity must be null")
        require(android["artifact_sha256"] is None, "incomplete: verified artifact hash must be null")
        require(len(report["findings"]) > 0, "incomplete: expected diagnostic")
        # Malformed/unsupported encodings may have different diagnostics,
        # but are never allowed to become an exact identity match.
        require(
            any(f["code"] in ("METADATA_UNSUPPORTED", "METADATA_INVALID", "ARCHIVE_INVALID")
                for f in report["findings"]),
            "incomplete: expected unsupported/malformed encoding diagnostic",
        )
    else:
        observed = {**expected, "build": "129" if scenario == "mismatch" else "130"}
        require(android["observed"] == observed, f"{scenario}: wrong actual identity")
        require(
            android["artifact_sha256"] == baseline["dist/forest.aab"][1],
            f"{scenario}: artifact SHA-256 mismatch",
        )
        findings = {f["code"] for f in report["findings"]}
        require(
            findings == ({"BUILD_MISMATCH"} if scenario == "mismatch" else set()),
            f"{scenario}: wrong findings {findings}",
        )
    if scenario == "mixed":
        ios = slots["grove-ios"]
        ios_identity = {"app_id": "com.example.grove", "version": "1.4.0", "build": "27"}
        require(ios["platform"] == "ios", "mixed: wrong IPA platform")
        require(ios["status"] == "match", "mixed: IPA must match")
        require(ios["expected"] == ios["observed"] == ios_identity, "mixed: incorrect IPA metadata")
        require(ios["artifact_sha256"] == baseline["dist/grove.ipa"][1], "mixed: IPA hash mismatch")
    repeat = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
    require(
        repeat.returncode == result.returncode and repeat.stdout == result.stdout and repeat.stderr == result.stderr,
        f"{scenario}: repeated report differs",
    )
    require(
        fingerprint(fixture) == baseline, f"{scenario}: verifier modified input files"
    )
    print(f"PASS {scenario}: exit {exit_code}, outcome {outcome}; repeat and fingerprints unchanged")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="path to compiled release-matrix executable")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    require(binary.is_file(), "release-matrix must be a regular executable file")
    scenarios = (
        ("match", 0, "match"),
        ("mismatch", 1, "mismatch"),
        ("incomplete", 2, "incomplete"),
        ("mixed", 0, "match"),
        ("streamed", 0, "match"),
    )
    with tempfile.TemporaryDirectory(prefix="release-matrix-examples-") as temp:
        for scenario, code, outcome in scenarios:
            check_scenario(binary, Path(temp), scenario, exit_code=code, outcome=outcome)
    print(f"{len(scenarios)}/{len(scenarios)} documented synthetic scenarios passed")


if __name__ == "__main__":
    main()

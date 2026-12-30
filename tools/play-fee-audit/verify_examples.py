#!/usr/bin/env python3
"""Replay the synthetic examples against an already-built play-fee-audit binary."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def state(path: Path) -> tuple[str, int, int]:
    info = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), info.st_size, info.st_mtime_ns


def require(condition: bool, explanation: str) -> None:
    if not condition:
        raise RuntimeError(explanation)


def run(binary: Path, fixture: Path, json_mode: bool) -> subprocess.CompletedProcess[bytes]:
    argv = [str(binary), "summarize", str(fixture)]
    if json_mode:
        argv.append("--json")
    return subprocess.run(argv, capture_output=True, timeout=15, check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Path to a compiled local CLI executable")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    examples = Path(__file__).resolve().parent / "examples"
    manifest = json.loads((examples / "expected-exits.json").read_text(encoding="utf-8"))
    require(manifest["schema_version"] == 1, "unexpected example manifest version")
    checks = 0
    failures: list[str] = []
    for entry in manifest["fixtures"]:
        fixture = examples / entry["file"]
        code = entry["expected_exit"]
        try:
            before = state(fixture)
            first = run(binary, fixture, True)
            second = run(binary, fixture, True)
            human = run(binary, fixture, False)
            require(first.returncode == code, f"JSON exit {first.returncode}, expected {code}")
            require(human.returncode == code, f"human exit {human.returncode}, expected {code}")
            require(
                (first.returncode, first.stdout, first.stderr)
                == (second.returncode, second.stdout, second.stderr),
                "JSON replay is not deterministic",
            )
            if code == 2:
                require(first.stdout == human.stdout == b"", "error leaked partial stdout")
                require(bool(first.stderr.strip()), "error has no diagnostic")
            else:
                expected = json.loads(
                    (examples / entry["expected_json"]).read_text(encoding="utf-8")
                )
                require(first.stdout.endswith(b"\n"), "JSON output is not newline-terminated")
                require(json.loads(first.stdout) == expected, "JSON differs from expected groups/amounts")
                require(bool(human.stdout.strip()), "human-readable summary is empty")
            if fixture.name == "01-reordered-extra.csv":
                # These unrelated synthetic values came from an ignored Description column.
                for probe in (b"synthetic, ", b"not an order ID", b"synthetic refund"):
                    require(
                        probe not in first.stdout + first.stderr + human.stdout + human.stderr,
                        "ignored data appeared in output",
                    )
            require(state(fixture) == before, "fixture bytes, size or mtime changed")
            print(f"PASS {fixture.name} exit={code} (JSON, replay, human, unmodified input)")
            checks += 1
        except (RuntimeError, subprocess.SubprocessError, ValueError, OSError) as exc:
            failures.append(f"{fixture.name}: {exc}")
            print(f"FAIL {failures[-1]}", file=sys.stderr)
    print(f"{checks}/{len(manifest['fixtures'])} synthetic fixture suites passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

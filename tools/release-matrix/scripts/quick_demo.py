#!/usr/bin/env python3
"""Run the same hash-pinned synthetic AAB through two independent release plans."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile


CRATE = Path(__file__).resolve().parents[1]
FIXTURE = CRATE / "examples/official-aab-fixtures/base/original.aab"
FIXTURE_SHA256 = "06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797"
FIXTURE_BYTES = 906
TOOLCHAIN = "1.101.0"
TOOL_VERSION = "0.1.0"
BUILD_TIMEOUT = 900
VERIFY_TIMEOUT = 30
CARGO_OUTPUT_LIMIT = 32 * 1024 * 1024
REPORT_OUTPUT_LIMIT = 64 * 1024

MATCH_PLAN = b'''schema_version = 1

[[slot]]
id = "android-demo"
platform = "android"
artifact = "original.aab"
app_id = "com.example.releasematrix"
version = "1.4.0"
build = "130"
destination = "com.example.releasematrix"
'''
WRONG_PLAN = b'''schema_version = 1

[[slot]]
id = "android-demo"
platform = "android"
artifact = "original.aab"
app_id = "com.example.wrongapp"
version = "1.4.0"
build = "130"
destination = "com.example.wrongapp"
'''
OBSERVED = {"app_id": "com.example.releasematrix", "version": "1.4.0", "build": "130"}
WRONG_IDENTITY = {"app_id": "com.example.wrongapp", "version": "1.4.0", "build": "130"}


class DemoError(Exception):
    """Only fixed, synthetic diagnostics may reach the user."""


class DemoParser(argparse.ArgumentParser):
    def error(self, _message):
        raise DemoError("Invalid arguments. Use --help for usage.")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_exact_size(path, size):
    """Read at most size + 1 bytes, reject links and non-regular files."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size != size:
        raise DemoError("Demo input is not the expected regular file.")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_size != size:
            raise DemoError("Demo input changed while opening.")
        data = stream.read(size + 1)
    after = path.lstat()
    if (len(data) != size or not stat.S_ISREG(after.st_mode)
            or after.st_size != size):
        raise DemoError("Demo input changed while reading.")
    return data


def read_fixture():
    contents = read_exact_size(FIXTURE, FIXTURE_BYTES)
    if sha256(contents) != FIXTURE_SHA256:
        raise DemoError("Synthetic AAB SHA-256 does not match the pinned fixture.")
    return contents


def native_binary(path):
    """Resolve a caller-selected executable, never run a command string."""
    try:
        resolved = Path(path).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise DemoError("Verifier executable was not found.") from None
    if (not resolved.is_file() or not os.access(resolved, os.X_OK)
            or (os.name == "nt" and resolved.suffix.lower() != ".exe")):
        raise DemoError("Verifier must be an executable regular file (.exe on Windows).")
    return resolved


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(_value):
    raise ValueError("invalid JSON constant")


def strict_json(raw):
    return json.loads(raw, object_pairs_hook=no_duplicate_keys, parse_constant=invalid_constant)


def strict_equal(actual, expected):
    """Python normally treats True == 1 and 1.0 == 1; the report must not."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return (actual.keys() == expected.keys()
                and all(strict_equal(actual[key], value) for key, value in expected.items()))
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def run_child(command, *, cwd, timeout):
    return subprocess.run(
        [os.fspath(arg) for arg in command],
        cwd=cwd,
        shell=False,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
    )


def bounded_text(raw, limit):
    if isinstance(raw, bytes):
        if len(raw) > limit:
            raise DemoError("Child output exceeds the supported limit.")
        return raw.decode("utf-8", errors="strict")
    if isinstance(raw, str):
        if len(raw) > limit or len(raw.encode("utf-8")) > limit:
            raise DemoError("Child output exceeds the supported limit.")
        return raw
    raise DemoError("Child returned no valid text output.")


def cargo_binary():
    # Unlike `cargo +TOOLCHAIN` (rustup proxy), `rustup run` without
    # --install never installs a missing Rust toolchain implicitly.
    command = ["rustup.exe" if os.name == "nt" else "rustup", "run", TOOLCHAIN,
               "cargo", "build", "--locked", "--release", "--message-format=json-render-diagnostics"]
    print(f"Building the locked verifier with Rust {TOOLCHAIN} (initial dependency fetch may need network).", flush=True)
    try:
        result = run_child(command, cwd=CRATE, timeout=BUILD_TIMEOUT)
    except FileNotFoundError:
        raise DemoError("rustup is required. Install rustup and the specified Rust toolchain first.") from None
    except subprocess.TimeoutExpired:
        raise DemoError("The Cargo build timed out; check setup and retry.") from None
    if type(result.returncode) is not int or result.returncode != 0:
        # Identify rustup's fixed missing-toolchain error without echoing
        # arbitrary compiler stderr, paths, or user configuration.
        error = bounded_text(result.stderr, CARGO_OUTPUT_LIMIT).lower()
        if "toolchain" in error and "is not installed" in error:
            raise DemoError(f"Rust {TOOLCHAIN} is not installed. Run rustup toolchain install {TOOLCHAIN} --profile minimal explicitly.")
        raise DemoError("Cargo could not build the verifier. Check the Rust setup or build separately for diagnostics.")

    candidates = []
    # Compare the exact crate manifest rather than accepting an executable
    # emitted by a dependency or guessing a target directory.
    own_manifest = (CRATE / "Cargo.toml").resolve()
    lines = bounded_text(result.stdout, CARGO_OUTPUT_LIMIT).splitlines()
    finished = False
    for line in lines:
        if not line.strip():
            continue
        if finished:
            raise DemoError("Cargo emitted a record after its build-finished result.")
        record = strict_json(line)
        if not isinstance(record, dict) or not isinstance(record.get("reason"), str):
            raise DemoError("Cargo emitted an invalid build record.")
        if record["reason"] == "build-finished":
            if record.get("success") is not True:
                raise DemoError("Cargo did not report successful build completion.")
            finished = True
            continue
        if record["reason"] != "compiler-artifact":
            continue
        target = record.get("target")
        if not isinstance(target, dict):
            raise DemoError("Cargo emitted an invalid artifact record.")
        if target.get("name") != "release-matrix" or target.get("kind") != ["bin"]:
            continue
        manifest = record.get("manifest_path")
        if not isinstance(manifest, str) or not Path(manifest).is_absolute():
            raise DemoError("Cargo omitted the binary's manifest identity.")
        if Path(manifest).resolve() != own_manifest:
            continue
        executable = record.get("executable")
        if not isinstance(executable, str) or not Path(executable).is_absolute():
            raise DemoError("Cargo omitted the actual native executable path.")
        candidates.append(executable)
    if not finished:
        raise DemoError("Cargo omitted its successful build-finished result.")
    if len(candidates) != 1:
        raise DemoError("Cargo did not report exactly one release-matrix executable.")
    return native_binary(candidates[0])


def expected_report(plan_bytes, wrong):
    outcome = "mismatch" if wrong else "match"
    intended = WRONG_IDENTITY if wrong else OBSERVED
    return {
        "schema_version": 1,
        "kind": "mobile-release-matrix-report",
        "tool_version": TOOL_VERSION,
        "outcome": outcome,
        "plan_sha256": sha256(plan_bytes),
        "slots": [{
            "slot_id": "android-demo",
            "platform": "android",
            "artifact": "original.aab",
            "destination": intended["app_id"],
            "expected": intended,
            "observed": OBSERVED,
            "artifact_bytes": FIXTURE_BYTES,
            "artifact_sha256": FIXTURE_SHA256,
            "status": outcome,
        }],
        "findings": [{
            "code": "APP_ID_MISMATCH",
            "slot_id": "android-demo",
            "artifact": "original.aab",
            "message": "Packaged app ID does not match this slot.",
        }] if wrong else [],
    }


def check_inputs(dist, plans, source_bytes):
    if not stat.S_ISDIR(dist.lstat().st_mode) or {p.name for p in dist.iterdir()} != {"original.aab"}:
        raise DemoError("The staged demo directory changed.")
    if read_exact_size(dist / "original.aab", FIXTURE_BYTES) != source_bytes:
        raise DemoError("The staged synthetic AAB changed.")
    for path, expected_bytes in plans:
        if read_exact_size(path, len(expected_bytes)) != expected_bytes:
            raise DemoError("A staged release plan changed.")


def verify(binary, plan, plan_bytes, dist, wrong):
    command = [binary, "verify", "--plan", plan, "--dist", dist, "--format", "json"]
    try:
        result = run_child(command, cwd=dist.parent, timeout=VERIFY_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise DemoError("Demo verifier timed out.") from None
    expected_code = 1 if wrong else 0
    if type(result.returncode) is not int or result.returncode != expected_code:
        raise DemoError("Wrong-target check did not return exit 1." if wrong else
                        "Matching-target check did not return exit 0.")
    if type(result.stderr) not in (bytes, str) or result.stderr:
        raise DemoError("Demo verifier emitted unexpected stderr.")
    report = strict_json(bounded_text(result.stdout, REPORT_OUTPUT_LIMIT))
    if not strict_equal(report, expected_report(plan_bytes, wrong)):
        raise DemoError("Wrong-target report did not match expected evidence." if wrong else
                        "Matching-target report did not match expected evidence.")


def main(argv=None):
    parser = DemoParser(description=__doc__)
    parser.add_argument("--binary", metavar="PATH", help="Use a trusted, already built release-matrix executable; no Cargo build.")
    try:
        options = parser.parse_args(argv)
        source_bytes = read_fixture()
        binary = native_binary(options.binary) if options.binary is not None else cargo_binary()
        with tempfile.TemporaryDirectory(prefix="release-matrix-quick-demo-") as directory:
            stage = Path(directory).resolve()
            dist = stage / "dist"
            dist.mkdir()
            (dist / "original.aab").write_bytes(source_bytes)
            plans = [(stage / "match.toml", MATCH_PLAN), (stage / "wrong-app.toml", WRONG_PLAN)]
            for path, contents in plans:
                path.write_bytes(contents)
            check_inputs(dist, plans, source_bytes)
            for index, (plan, plan_bytes) in enumerate(plans):
                verify(binary, plan, plan_bytes, dist, wrong=index == 1)
                check_inputs(dist, plans, source_bytes)
            if read_fixture() != source_bytes:
                raise DemoError("The original synthetic AAB changed.")
    except DemoError as error:
        print(f"Demo failed: {error}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        # Never print raw subprocess exceptions, report contents, or paths.
        print("Demo failed: could not read files, run the verifier, or validate structured evidence.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Demo interrupted.", file=sys.stderr)
        return 2

    print("Matching target: Match (exit 0)")
    print("Wrong target: APP_ID_MISMATCH (exit 1, expected)")
    print(f"Same synthetic AAB: {FIXTURE_BYTES} bytes, SHA-256 {FIXTURE_SHA256}")
    print("Demo passed. Local identity evidence only; no signing, store account or upload.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

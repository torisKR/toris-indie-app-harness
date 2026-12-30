"""Independent first-run contract tests; no Cargo downloads or real account needed.

The verifier-process boundary is replaced only for fault injection. The actual
runner, fixture hashing, plan generation, JSON validation and cleanup run in
these tests. CI should also exercise the published runner with the real CLI.
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


CRATE = Path(__file__).resolve().parents[1]
RUNNER = CRATE / "scripts" / "quick_demo.py"
FIXTURE = Path("examples/official-aab-fixtures/base/original.aab")
FIXTURE_SHA = "06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797"
FIXTURE_LENGTH = 906
EXPECTED = {"app_id": "com.example.releasematrix", "version": "1.4.0", "build": "130"}
WRONG_EXPECTED = {**EXPECTED, "app_id": "com.example.wrongapp"}


class QuickDemoTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(RUNNER.is_file(), "First-run AAB demo runner is missing")
        temporary = tempfile.TemporaryDirectory(prefix="quick demo test ")
        self.addCleanup(temporary.cleanup)
        sandbox = Path(temporary.name).resolve()
        # Relocated checkout with shell metacharacters and spaces in ordinary
        # path names, separate from the caller's working directory.
        self.crate = sandbox / "repo with spaces & sign" / "tools" / "release-matrix"
        script = self.crate / "scripts" / RUNNER.name
        script.parent.mkdir(parents=True)
        shutil.copy2(RUNNER, script)
        shutil.copy2(CRATE / "Cargo.toml", self.crate / "Cargo.toml")
        shutil.copy2(CRATE / "Cargo.lock", self.crate / "Cargo.lock")
        self.fixture = self.crate / FIXTURE
        self.fixture.parent.mkdir(parents=True)
        shutil.copy2(CRATE / FIXTURE, self.fixture)
        self.foreign = sandbox / "different caller cwd"
        self.foreign.mkdir()
        self.binary = sandbox / "fake verifier & test.exe"
        # Must be a regular file if the runner validates the explicit path;
        # it is never executed in these unit tests.
        self.binary.write_bytes(b"test-only stand-in (not executable code)")
        self.binary.chmod(0o700)
        original_cwd = Path.cwd()
        os.chdir(self.foreign)
        self.addCleanup(os.chdir, original_cwd)
        spec = importlib.util.spec_from_file_location("isolated_quick_demo", script)
        self.module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.module
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(self.module)
        self.calls = []
        self.plan_paths = []
        self.dist_paths = []
        self.response_override = lambda wrong, status, report: (status, report)
        self.stderr_override = lambda wrong: ""
        self.after_call = lambda wrong, plan, dist: None
        self.cargo_calls = 0
        self.build_override = lambda status, records: (status, records)

    def verifier(self, command, *args, **kwargs):
        self.assertIsInstance(command, (list, tuple), "No shell command interpolation")
        self.assertFalse(kwargs.get("shell", False), "Never run via a shell")
        self.assertEqual(kwargs.get("stdin"), subprocess.DEVNULL, "Never prompt for credentials/input")
        self.assertFalse(args, "Avoid positional shell/process options")
        arguments = [os.fspath(value) for value in command]
        self.assertEqual(Path(arguments[0]), self.binary)
        self.assertEqual(arguments[1], "verify")
        self.assertEqual(len(arguments), 8, "Only the documented verifier arguments")
        self.assertEqual(set(arguments[2::2]), {"--plan", "--dist", "--format"})
        values = dict(zip(arguments[2::2], arguments[3::2]))
        self.assertEqual(values["--format"], "json")
        plan = Path(values["--plan"])
        dist = Path(values["--dist"])
        self.assertTrue(plan.is_absolute(), "Plan paths must work from another cwd")
        self.assertTrue(dist.is_absolute(), "Fixture paths must work from another cwd")
        self.assertNotIn(self.crate, plan.parents, "Do not write plans into checkout")
        self.assertNotIn(self.crate, dist.parents, "Use staged artifact outside checkout")
        self.assertNotEqual(dist, self.fixture.parent)
        self.assertEqual(sorted(p.name for p in dist.iterdir()), ["original.aab"])
        self.assertEqual(hashlib.sha256((dist / "original.aab").read_bytes()).hexdigest(), FIXTURE_SHA)
        self.dist_paths.append(dist)
        data = plan.read_bytes()
        self.assertTrue(data.decode("utf-8").startswith("schema_version = 1"))
        # Independent extraction of the fixed synthetic plan fields. These are
        # not inferred from the actual verifier output under test.
        fields = dict(re.findall(r'^([a-z_]+) = "([^"\r\n]*)"$', "\n".join(data.decode("utf-8").splitlines()), re.MULTILINE))
        self.assertEqual(data.decode("utf-8").count("[[slot]]"), 1)
        self.assertEqual(fields["platform"], "android")
        self.assertEqual(fields["artifact"], "original.aab")
        self.assertEqual(fields["version"], "1.4.0")
        self.assertEqual(fields["build"], "130")
        wrong = fields["app_id"] == "com.example.wrongapp"
        expected = WRONG_EXPECTED if wrong else EXPECTED
        self.assertEqual(fields["app_id"], expected["app_id"])
        self.assertEqual(fields["destination"], expected["app_id"])
        self.assertEqual(fields["id"], "android-demo")
        self.plan_paths.append(plan)
        self.calls.append(wrong)
        self.assertEqual(hashlib.sha256(self.fixture.read_bytes()).hexdigest(), FIXTURE_SHA)
        outcome = "mismatch" if wrong else "match"
        report = {
            "schema_version": 1,
            "kind": "mobile-release-matrix-report",
            "tool_version": "0.1.0",
            "outcome": outcome,
            "plan_sha256": hashlib.sha256(data).hexdigest(),
            "slots": [{
                "slot_id": fields["id"],
                "platform": "android",
                "artifact": "original.aab",
                "destination": fields["destination"],
                "expected": expected.copy(),
                "observed": EXPECTED.copy(),
                "artifact_bytes": FIXTURE_LENGTH,
                "artifact_sha256": FIXTURE_SHA,
                "status": outcome,
            }],
            "findings": [{
                "code": "APP_ID_MISMATCH",
                "slot_id": fields["id"],
                "artifact": "original.aab",
                "message": "Packaged app ID does not match this slot.",
            }] if wrong else [],
        }
        returncode, report = self.response_override(wrong, int(wrong), report)
        self.after_call(wrong, plan, dist)
        payload = report if isinstance(report, str) else json.dumps(report)
        stderr = self.stderr_override(wrong)
        if not (kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding")):
            payload = payload.encode("utf-8")
            stderr = stderr.encode("utf-8")
        if kwargs.get("check") and returncode:
            raise subprocess.CalledProcessError(returncode, arguments, payload, stderr)
        return subprocess.CompletedProcess(arguments, returncode, payload, stderr)

    def subprocess_result(self, command, *args, **kwargs):
        # Default path builds once with pinned Rust (not an implicit toolchain
        # installer) then extracts Cargo's actual compiled executable.
        executable = Path(os.fspath(command[0])).name
        if executable not in ("rustup", "rustup.exe"):
            return self.verifier(command, *args, **kwargs)
        self.cargo_calls += 1
        self.assertIsInstance(command, (list, tuple))
        self.assertFalse(args)
        self.assertFalse(kwargs.get("shell", False))
        self.assertEqual(kwargs.get("stdin"), subprocess.DEVNULL)
        self.assertEqual(list(command)[1:], [
            "run", "1.101.0", "cargo", "build", "--locked", "--release",
            "--message-format=json-render-diagnostics",
        ])
        self.assertEqual(Path(kwargs["cwd"]), self.crate)
        artifact = {
            "reason": "compiler-artifact",
            "package_id": "path+file:///synthetic#release-matrix@0.1.0",
            "manifest_path": str(self.crate / "Cargo.toml"),
            "target": {"name": "release-matrix", "kind": ["bin"], "crate_types": ["bin"],
                       "src_path": str(self.crate / "src/main.rs"), "edition": "2024",
                       "doc": True, "doctest": False, "test": True},
            "profile": {"opt_level": "3", "debuginfo": 0, "debug_assertions": False,
                        "overflow_checks": False, "test": False},
            "features": [],
            "filenames": [str(self.binary)],
            "executable": str(self.binary),
            "fresh": True,
        }
        records = [artifact, {"reason": "build-finished", "success": True}]
        status, records = self.build_override(0, records)
        payload = "\n".join(json.dumps(record) for record in records) + "\n"
        stderr = ""
        if not (kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding")):
            payload = payload.encode("utf-8")
            stderr = b""
        if kwargs.get("check") and status:
            raise subprocess.CalledProcessError(status, command, payload, stderr)
        return subprocess.CompletedProcess(command, status, payload, stderr)

    def run_demo(self, default_cargo=False):
        # Relative binary path is relative to the caller, not the script.
        relative_binary = os.path.relpath(self.binary, self.foreign)
        stdout = io.StringIO()
        stderr = io.StringIO()
        argv = [] if default_cargo else ["--binary", relative_binary]
        with mock.patch.object(subprocess, "run", side_effect=self.subprocess_result), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = self.module.main(argv)
        self.assertIsInstance(result, int)
        return result, stdout.getvalue(), stderr.getvalue()

    def assert_rejected(self):
        code, _, _ = self.run_demo()
        self.assertNotEqual(code, 0, "Failed verification must not be reported as demo success")

    def test_match_and_wrong_app_must_both_run_and_cleanup(self):
        code, _, _ = self.run_demo()
        self.assertEqual(code, 0)
        self.assertEqual(sorted(self.calls), [False, True], "Exactly one of each check")
        self.assertEqual(self.cargo_calls, 0, "Explicit binary mode must not build or fetch")
        self.assertEqual(len(set(self.plan_paths)), 2, "Use different plans for different targets")
        self.assertTrue(all(not plan.exists() for plan in self.plan_paths), "Remove demo temporary plans")
        self.assertTrue(all(not dist.exists() for dist in self.dist_paths), "Remove staged artifact")
        self.assertEqual(len(set(self.dist_paths)), 1, "Exactly the same staged artifact in both checks")
        self.assertEqual(hashlib.sha256(self.fixture.read_bytes()).hexdigest(), FIXTURE_SHA)

    def test_wrong_app_unexpectedly_exits_zero_is_not_demo_success(self):
        self.response_override = lambda wrong, status, report: (0 if wrong else status, report)
        self.assert_rejected()

    def test_matching_app_unexpectedly_exits_two_is_not_demo_success(self):
        self.response_override = lambda wrong, status, report: (status if wrong else 2, report)
        self.assert_rejected()

    def test_malformed_json_is_rejected_even_with_expected_exit_codes(self):
        self.response_override = lambda wrong, status, report: (status, "{not-json" if wrong else report)
        self.assert_rejected()

    def test_wrong_target_needs_specific_app_id_diagnostic(self):
        def replace_finding(wrong, status, report):
            if wrong:
                report["findings"][0]["code"] = "BUILD_MISMATCH"
            return status, report
        self.response_override = replace_finding
        self.assert_rejected()

    def test_report_hash_must_match_known_fixture(self):
        def replace_digest(wrong, status, report):
            if wrong:
                report["slots"][0]["artifact_sha256"] = "0" * 64
            return status, report
        self.response_override = replace_digest
        self.assert_rejected()

    def test_observed_id_must_be_fixture_identity_not_wrong_plan_identity(self):
        def replace_identity(wrong, status, report):
            if wrong:
                report["slots"][0]["observed"] = WRONG_EXPECTED.copy()
            return status, report
        self.response_override = replace_identity
        self.assert_rejected()

    def test_wrong_outcome_with_expected_exit_code_is_rejected(self):
        def replace_outcome(wrong, status, report):
            if wrong:
                report["outcome"] = "match"
            return status, report
        self.response_override = replace_outcome
        self.assert_rejected()

    def test_tampered_fixture_is_rejected_before_process_start(self):
        self.fixture.write_bytes(self.fixture.read_bytes() + b"changed")
        self.assert_rejected()
        self.assertEqual(self.calls, [])

    def test_unsupported_report_schema_is_rejected(self):
        def replace_schema(wrong, status, report):
            if wrong:
                report["schema_version"] = True  # bool is not integer schema 1.
            return status, report
        self.response_override = replace_schema
        self.assert_rejected()

    def test_wrong_plan_digest_in_report_is_rejected(self):
        def replace_plan_digest(wrong, status, report):
            if wrong:
                report["plan_sha256"] = "1" * 64
            return status, report
        self.response_override = replace_plan_digest
        self.assert_rejected()

    def test_wrong_expected_identity_in_report_is_rejected(self):
        def replace_expected(wrong, status, report):
            if wrong:
                report["slots"][0]["expected"] = EXPECTED.copy()
            return status, report
        self.response_override = replace_expected
        self.assert_rejected()

    def test_wrong_artifact_byte_length_in_report_is_rejected(self):
        def replace_size(wrong, status, report):
            if wrong:
                report["slots"][0]["artifact_bytes"] = 907
            return status, report
        self.response_override = replace_size
        self.assert_rejected()

    def test_extra_finding_is_rejected_even_if_right_code_is_present(self):
        def extra_finding(wrong, status, report):
            if wrong:
                report["findings"].append(report["findings"][0].copy())
            return status, report
        self.response_override = extra_finding
        self.assert_rejected()

    def test_finding_must_refer_to_the_verified_slot(self):
        def replace_finding_slot(wrong, status, report):
            if wrong:
                report["findings"][0]["slot_id"] = "unrelated-slot"
            return status, report
        self.response_override = replace_finding_slot
        self.assert_rejected()

    def test_plan_mutated_after_verify_is_rejected(self):
        def mutate_plan(wrong, plan, dist):
            if wrong:
                plan.write_bytes(plan.read_bytes() + b"#changed")
        self.after_call = mutate_plan
        self.assert_rejected()

    def test_staged_artifact_mutated_after_verify_is_rejected(self):
        def mutate_artifact(wrong, plan, dist):
            if wrong:
                staged = dist / "original.aab"
                staged.write_bytes(staged.read_bytes() + b"changed")
        self.after_call = mutate_artifact
        self.assert_rejected()

    def test_missing_fixture_is_rejected_before_process_start(self):
        self.fixture.unlink()
        self.assert_rejected()
        self.assertEqual(self.calls, [])

    def test_duplicate_report_keys_are_rejected(self):
        def duplicate_schema(wrong, status, report):
            if wrong:
                report = json.dumps(report).replace(
                    '"schema_version": 1', '"schema_version": 999, "schema_version": 1', 1)
            return status, report
        self.response_override = duplicate_schema
        self.assert_rejected()

    def test_invalid_child_output_is_not_echoed_as_a_credential(self):
        sentinel = "SYNTHETIC-PRIVATE-TOKEN-DO-NOT-ECHO"
        self.response_override = lambda wrong, status, report: (status, sentinel if wrong else report)
        code, stdout, stderr = self.run_demo()
        self.assertNotEqual(code, 0)
        self.assertNotIn(sentinel, stdout + stderr)

    def test_default_mode_uses_one_locked_pinned_build_and_real_reported_executable(self):
        code, _, _ = self.run_demo(default_cargo=True)
        self.assertEqual(code, 0)
        self.assertEqual(self.cargo_calls, 1)
        self.assertEqual(sorted(self.calls), [False, True])

    def test_failed_cargo_does_not_start_verifier(self):
        self.build_override = lambda status, records: (101, records)
        code, _, _ = self.run_demo(default_cargo=True)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.calls, [])

    def test_cargo_artifact_for_unrelated_manifest_does_not_start_verifier(self):
        def bad_manifest(status, records):
            records[0]["manifest_path"] = str(self.foreign / "Cargo.toml")
            return status, records
        self.build_override = bad_manifest
        code, _, _ = self.run_demo(default_cargo=True)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.calls, [])

    def test_duplicate_cargo_artifacts_do_not_start_verifier(self):
        self.build_override = lambda status, records: (status, [records[0], *records])
        code, _, _ = self.run_demo(default_cargo=True)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.calls, [])

    def assert_cargo_rejected_before_verify(self):
        code, _, _ = self.run_demo(default_cargo=True)
        self.assertNotEqual(code, 0, "Cargo success requires one truthful terminal record")
        self.assertEqual(self.calls, [], "Do not launch a binary from incomplete build evidence")

    def test_cargo_missing_build_finished_does_not_start_verifier(self):
        self.build_override = lambda status, records: (status, records[:-1])
        self.assert_cargo_rejected_before_verify()

    def test_cargo_build_finished_false_does_not_start_verifier(self):
        self.build_override = lambda status, records: (
            status, [records[0], {"reason": "build-finished", "success": False}])
        self.assert_cargo_rejected_before_verify()

    def test_cargo_conflicting_build_finished_does_not_start_verifier(self):
        self.build_override = lambda status, records: (
            status, [records[0], {"reason": "build-finished", "success": False}, records[1]])
        self.assert_cargo_rejected_before_verify()

    def test_cargo_duplicate_success_records_do_not_start_verifier(self):
        self.build_override = lambda status, records: (
            status, [*records, records[1]])
        self.assert_cargo_rejected_before_verify()

    def test_cargo_build_finished_integer_is_not_boolean_true(self):
        self.build_override = lambda status, records: (
            status, [records[0], {"reason": "build-finished", "success": 1}])
        self.assert_cargo_rejected_before_verify()

    def test_cargo_artifact_after_build_finished_does_not_start_verifier(self):
        self.build_override = lambda status, records: (status, list(reversed(records)))
        self.assert_cargo_rejected_before_verify()

    def test_matching_report_stderr_is_rejected_without_echo(self):
        sentinel = "SYNTHETIC-MATCH-STDERR-DO-NOT-ECHO"
        self.stderr_override = lambda wrong: "" if wrong else sentinel
        code, stdout, stderr = self.run_demo()
        self.assertNotEqual(code, 0, "Correct exit and JSON cannot override unexpected stderr")
        self.assertEqual(self.calls, [False])
        self.assertNotIn(sentinel, stdout + stderr)

    def test_wrong_target_report_stderr_is_rejected_without_echo(self):
        sentinel = "SYNTHETIC-WRONG-STDERR-DO-NOT-ECHO"
        self.stderr_override = lambda wrong: sentinel if wrong else ""
        code, stdout, stderr = self.run_demo()
        self.assertNotEqual(code, 0, "Correct mismatch JSON cannot override unexpected stderr")
        self.assertEqual(sorted(self.calls), [False, True])
        self.assertNotIn(sentinel, stdout + stderr)


if __name__ == "__main__":
    unittest.main()

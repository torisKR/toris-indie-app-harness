"""Offline black-box checks of the reviewer-access checklist CLI."""

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_evidence.py"
CASE_IDS = (
    "reviewer_access_without_location",
    "public_chat_report",
    "direct_message_report",
    "report_failure_retry",
    "moderation_receipt",
    "published_standards",
    "designated_contact",
    "declaration_checked",
    "csam_handling_process",
)
DIGEST = "a" * 64
LIMIT = 128 * 1024
OUTPUT_KEYS = {
    "verdict",
    "record_kind",
    "artifact_match",
    "passed",
    "missing",
    "failed",
    "not_run",
    "diagnostic",
    "disclaimer",
}


def valid_record():
    return {
        "schema_version": 1,
        "profile": "location-gated-anonymous-chat",
        "record_kind": "synthetic",
        "intended_artifact_sha256": DIGEST,
        "tested_artifact_sha256": DIGEST,
        "checks": [
            {"id": name, "status": "pass", "evidence_id": "local-" + str(i)}
            for i, name in enumerate(CASE_IDS, 1)
        ],
    }


class ChecklistTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "opaque-private-path.json"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *(str(arg) for arg in args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            check=False,
        )

    def run_file(self, raw, expected, as_text=False):
        if isinstance(raw, bytes):
            self.path.write_bytes(raw)
        else:
            self.path.write_bytes(json.dumps(raw).encode("utf-8"))
        result = self.cli(self.path, *([] if as_text else ["--json"]))
        self.assertEqual(result.returncode, expected, result.stdout)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("opaque-private-path", result.stdout)
        return result.stdout if as_text else self.decode(result.stdout)

    def decode(self, output):
        try:
            parsed = json.loads(output)
        except ValueError:
            self.fail("CLI did not emit the promised JSON object")
        self.assertEqual(set(parsed), OUTPUT_KEYS)
        self.assertIs(type(parsed["passed"]), int)
        self.assertIsInstance(parsed["disclaimer"], str)
        self.assertTrue(parsed["disclaimer"])
        return parsed

    def invalid(self, raw):
        data = self.run_file(raw, 2)
        self.assertEqual(data["verdict"], "INVALID_INPUT")
        self.assertIsNone(data["record_kind"])
        self.assertIsNone(data["artifact_match"])
        self.assertEqual(data["passed"], 0)
        self.assertEqual(data["missing"], [])
        self.assertEqual(data["failed"], [])
        self.assertEqual(data["not_run"], [])
        self.assertIn(
            data["diagnostic"],
            {
                "INVALID_ARGUMENTS",
                "FILE_UNREADABLE",
                "INPUT_TOO_LARGE",
                "INVALID_UTF8",
                "INVALID_JSON",
                "INVALID_SCHEMA",
            },
        )
        return data

    def test_complete_synthetic_is_explicitly_labeled(self):
        data = self.run_file(valid_record(), 0)
        self.assertEqual(data["verdict"], "CHECKLIST_COMPLETE")
        self.assertEqual(data["record_kind"], "synthetic")
        self.assertIs(data["artifact_match"], True)
        self.assertEqual(data["passed"], 9)
        for key in ("missing", "failed", "not_run"):
            self.assertEqual(data[key], [])
        self.assertIsNone(data["diagnostic"])
        self.assertIn("approval", data["disclaimer"].lower())
        self.assertNotIn(DIGEST, json.dumps(data))

    def test_complete_local_attestation_and_case_order_independence(self):
        sample = valid_record()
        sample["record_kind"] = "local-attestation"
        sample["checks"].reverse()
        data = self.run_file(sample, 0)
        self.assertEqual(data["verdict"], "CHECKLIST_COMPLETE")
        self.assertEqual(data["record_kind"], "local-attestation")
        self.assertEqual(data["passed"], 9)

    def test_artifact_mismatch_blocks_complete_cases(self):
        sample = valid_record()
        sample["tested_artifact_sha256"] = "b" * 64
        data = self.run_file(sample, 1)
        self.assertEqual(data["verdict"], "CHECKLIST_INCOMPLETE")
        self.assertEqual(data["passed"], 9)
        self.assertIs(data["artifact_match"], False)
        self.assertIsNone(data["diagnostic"])

    def test_empty_cases_all_missing(self):
        sample = valid_record()
        sample["checks"] = []
        data = self.run_file(sample, 1)
        self.assertEqual(data["passed"], 0)
        self.assertEqual(data["missing"], list(CASE_IDS))
        self.assertEqual(data["failed"], [])
        self.assertEqual(data["not_run"], [])

    def test_failed_case_has_opaque_evidence_and_blocks(self):
        sample = valid_record()
        sample["checks"][1]["status"] = "fail"
        data = self.run_file(sample, 1)
        self.assertEqual(data["failed"], [CASE_IDS[1]])
        self.assertEqual(data["passed"], 8)
        self.assertEqual(data["missing"], [])

    def test_not_run_case_with_null_evidence_blocks(self):
        sample = valid_record()
        sample["checks"][2].update(status="not_run", evidence_id=None)
        data = self.run_file(sample, 1)
        self.assertEqual(data["not_run"], [CASE_IDS[2]])
        self.assertEqual(data["passed"], 8)
        self.assertEqual(data["failed"], [])

    def test_mixed_results_are_ordered_and_counted(self):
        sample = valid_record()
        sample["checks"][1]["status"] = "fail"
        sample["checks"][4]["status"] = "fail"
        sample["checks"][6].update(status="not_run", evidence_id=None)
        del sample["checks"][3]
        sample["checks"].reverse()
        data = self.run_file(sample, 1)
        self.assertEqual(data["verdict"], "CHECKLIST_INCOMPLETE")
        self.assertEqual(data["missing"], [CASE_IDS[3]])
        self.assertEqual(data["failed"], [CASE_IDS[1], CASE_IDS[4]])
        self.assertEqual(data["not_run"], [CASE_IDS[6]])
        self.assertEqual(data["passed"], 5)

    def test_non_object_root_invalid(self):
        for root in ([], True, None, 1, "opaque"):
            with self.subTest(root=type(root)):
                self.invalid(root)

    def test_unknown_root_key_invalid(self):
        sample = valid_record()
        sample["private_marker_X7"] = "unused"
        data = self.invalid(sample)
        self.assertNotIn("private_marker_X7", json.dumps(data))

    def test_missing_root_key_always_invalid(self):
        for key in valid_record():
            with self.subTest(key=key):
                sample = valid_record()
                del sample[key]
                self.invalid(sample)

    def test_schema_version_no_boolean_float_or_string_alias(self):
        for value in (True, False, 1.0, "1", 0, 2, None):
            with self.subTest(value=value):
                sample = valid_record()
                sample["schema_version"] = value
                self.invalid(sample)

    def test_wrong_profile_invalid(self):
        for value in ("location_gate", None, 1, []):
            with self.subTest(value=value):
                sample = valid_record()
                sample["profile"] = value
                self.invalid(sample)

    def test_wrong_record_kind_invalid(self):
        for value in ("live", None, [], "Synthetic"):
            with self.subTest(value=value):
                sample = valid_record()
                sample["record_kind"] = value
                self.invalid(sample)

    def test_digests_require_canonical_nonzero_hex(self):
        values = ("A" * 64, "0" * 64, "a" * 63, "a" * 65, "g" * 64, " " + DIGEST, DIGEST + "\n", True, None, ["a" * 64])
        for key in ("intended_artifact_sha256", "tested_artifact_sha256"):
            for value in values:
                with self.subTest(key=key, value=value):
                    sample = valid_record()
                    sample[key] = value
                    self.invalid(sample)

    def test_digests_with_one_nonzero_nibble_valid(self):
        sample = valid_record()
        sample["intended_artifact_sha256"] = "0" * 63 + "f"
        sample["tested_artifact_sha256"] = sample["intended_artifact_sha256"]
        self.assertEqual(self.run_file(sample, 0)["passed"], 9)

    def test_checks_must_be_array(self):
        for value in ({}, None, True, 0, "[]"):
            with self.subTest(value=value):
                sample = valid_record()
                sample["checks"] = value
                self.invalid(sample)

    def test_check_must_be_object(self):
        for value in ([], None, True, "pass", 1):
            with self.subTest(value=value):
                sample = valid_record()
                sample["checks"][0] = value
                self.invalid(sample)

    def test_check_missing_or_extra_keys_invalid(self):
        for key in ("id", "status", "evidence_id", "extra"):
            with self.subTest(key=key):
                sample = valid_record()
                if key == "extra":
                    sample["checks"][0][key] = "sensitive"
                else:
                    del sample["checks"][0][key]
                self.invalid(sample)

    def test_check_id_unknown_or_wrong_type_invalid(self):
        for value in ("unexpected", None, True, [], {}):
            with self.subTest(value=value):
                sample = valid_record()
                sample["checks"][0]["id"] = value
                self.invalid(sample)

    def test_duplicate_case_invalid(self):
        sample = valid_record()
        sample["checks"].append(copy.deepcopy(sample["checks"][0]))
        sample["checks"][-1]["evidence_id"] = "different"
        self.invalid(sample)

    def test_status_unknown_or_wrong_type_invalid(self):
        for value in ("PASS", "pending", None, True, [], 0):
            with self.subTest(value=value):
                sample = valid_record()
                sample["checks"][0]["status"] = value
                self.invalid(sample)

    def test_evidence_null_only_for_not_run(self):
        for status, evidence in (("pass", None), ("fail", None), ("not_run", "opaque")):
            with self.subTest(status=status):
                sample = valid_record()
                sample["checks"][0].update(status=status, evidence_id=evidence)
                self.invalid(sample)

    def test_multiple_not_run_null_evidence_allowed(self):
        sample = valid_record()
        for check in sample["checks"]:
            check.update(status="not_run", evidence_id=None)
        data = self.run_file(sample, 1)
        self.assertEqual(data["not_run"], list(CASE_IDS))
        self.assertEqual(data["passed"], 0)

    def test_evidence_id_edge_lengths_and_ascii_alphabet(self):
        sample = valid_record()
        sample["checks"][0]["evidence_id"] = "A"
        sample["checks"][1]["evidence_id"] = "9" + ("_" * 62) + "-"
        data = self.run_file(sample, 0)
        self.assertNotIn(sample["checks"][1]["evidence_id"], json.dumps(data))

    def test_evidence_id_invalid_forms_and_type(self):
        for value in ("", "-x", "_x", "x" * 65, "https://e.invalid/x", "a.b", "a/b", "a b", "a\n", "한글", "x😀", "x\u202e", True, [], {}, 5):
            with self.subTest(value=value):
                sample = valid_record()
                sample["checks"][0]["evidence_id"] = value
                self.invalid(sample)

    def test_duplicate_executed_evidence_invalid_even_for_failed_case(self):
        sample = valid_record()
        sample["checks"][1].update(
            status="fail",
            evidence_id=sample["checks"][0]["evidence_id"],
        )
        self.invalid(sample)

    def test_duplicate_json_keys_root_invalid_including_escaped_alias(self):
        raw = json.dumps(valid_record()).encode()
        self.invalid(b'{"schema_version":1,' + raw[1:])
        self.invalid(b'{"schema_\\u0076ersion":1,' + raw[1:])

    def test_duplicate_json_keys_nested_invalid(self):
        raw = json.dumps(valid_record()).encode()
        self.invalid(raw.replace(b'"status": "pass"', b'"status":"pass","status":"pass"', 1))

    def test_invalid_utf8_bom_and_json_syntax_rejected(self):
        for raw in (b"\xff", b"\xef\xbb\xbf{}", b"{", b"{}\n{}", b"{}\x00", b""):
            with self.subTest(raw=raw):
                self.invalid(raw)

    def test_nonfinite_and_exponent_schema_values_invalid(self):
        for raw_number in (b"NaN", b"Infinity", b"-Infinity", b"1e0", b"1e999999", b"1" * 50000):
            with self.subTest(length=len(raw_number)):
                raw = json.dumps(valid_record()).encode().replace(b'"schema_version": 1,', b'"schema_version": ' + raw_number + b",", 1)
                self.invalid(raw)

    def test_deeply_nested_json_invalid_without_traceback(self):
        self.invalid(b"[" * 10000 + b"]" * 10000)

    def test_byte_limit_exact_and_one_over(self):
        raw = json.dumps(valid_record()).encode()
        exact = raw + b" " * (LIMIT - len(raw))
        self.assertEqual(self.run_file(exact, 0)["verdict"], "CHECKLIST_COMPLETE")
        self.assertEqual(self.invalid(exact + b" ")["diagnostic"], "INPUT_TOO_LARGE")

    def test_missing_unreadable_and_directory_are_invalid(self):
        for path in (self.root / "missing_PRIVATE_XYZ.json", self.root):
            with self.subTest(path=path.name):
                result = self.cli(path, "--json")
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr, "")
                self.assertNotIn(str(path), result.stdout)
                self.assertEqual(self.decode(result.stdout)["verdict"], "INVALID_INPUT")

    @unittest.skipUnless(hasattr(os, "symlink"), "symlink unsupported")
    def test_symlink_invalid_even_when_target_is_complete(self):
        target = self.root / "target.json"
        target.write_text(json.dumps(valid_record()), encoding="utf-8")
        link = self.root / "symlink.json"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable on this OS")
        result = self.cli(link, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.decode(result.stdout)["verdict"], "INVALID_INPUT")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO unsupported")
    def test_fifo_is_rejected_without_waiting_for_writer(self):
        fifo = self.root / "fifo.json"
        os.mkfifo(fifo)
        result = self.cli(fifo, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.decode(result.stdout)["verdict"], "INVALID_INPUT")

    def test_stdin_and_unknown_cli_options_are_rejected_without_echo(self):
        attempts = (
            ["-", "--json"],
            [self.path, "--json", "--secret=PRIVATE_TOKEN_XYZ"],
            ["--json"],
            [self.path, self.root / "PRIVATE_TOKEN_XYZ", "--json"],
        )
        for args in attempts:
            with self.subTest(args=len(args)):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr, "")
                self.assertNotIn("PRIVATE_TOKEN_XYZ", result.stdout)
                self.assertNotIn(str(self.path), result.stdout)
                self.assertEqual(self.decode(result.stdout)["verdict"], "INVALID_INPUT")

    def test_explicit_uri_and_unc_device_path_forms_are_invalid_arguments(self):
        # An explicit remote or device path is never even inspected. Include
        # a double-slash alias of the existing POSIX file: without the guard
        # this could otherwise be accepted as a valid local file.
        self.path.write_text(json.dumps(valid_record()), encoding="utf-8")
        paths = (
            "//" + str(self.path).lstrip("/"),
            r"\\PRIVATE_TOKEN_XYZ\share\evidence.json",
            r"\/PRIVATE_TOKEN_XYZ\share\evidence.json",
            r"/\PRIVATE_TOKEN_XYZ\share\evidence.json",
            r"\\?\C:\PRIVATE_TOKEN_XYZ\evidence.json",
            "smb://PRIVATE_TOKEN_XYZ/share/evidence.json",
            self.path.as_uri(),
        )
        for path in paths:
            with self.subTest(path_prefix=path[:2]):
                result = self.cli(path, "--json")
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr, "")
                self.assertNotIn("PRIVATE_TOKEN_XYZ", result.stdout)
                data = self.decode(result.stdout)
                self.assertEqual(data["verdict"], "INVALID_INPUT")
                self.assertEqual(data["diagnostic"], "INVALID_ARGUMENTS")

    def test_standalone_help_flag_is_not_a_successful_checklist(self):
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                result = self.cli(flag)
                self.assertEqual(result.returncode, 2)
                self.assertIn("INVALID_INPUT", result.stdout)
                self.assertEqual(result.stderr, "")

    def test_human_output_equivalent_to_complete_and_incomplete(self):
        outcome = self.run_file(valid_record(), 0, as_text=True)
        self.assertIn("CHECKLIST_COMPLETE", outcome)
        self.assertIn("synthetic", outcome)
        self.assertIn("approval", outcome.lower())
        self.assertNotIn(DIGEST, outcome)
        self.assertNotIn("local-1", outcome)
        sample = valid_record()
        sample["checks"][0]["status"] = "fail"
        outcome = self.run_file(sample, 1, as_text=True)
        self.assertIn("CHECKLIST_INCOMPLETE", outcome)
        self.assertIn(CASE_IDS[0], outcome)

    def test_human_invalid_output_has_no_untrusted_values(self):
        sample = valid_record()
        sample["record_kind"] = "PRIVATE_TOKEN_XYZ"
        outcome = self.run_file(sample, 2, as_text=True)
        self.assertIn("INVALID_INPUT", outcome)
        self.assertNotIn("PRIVATE_TOKEN_XYZ", outcome)


if __name__ == "__main__":
    unittest.main()

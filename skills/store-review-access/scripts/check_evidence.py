#!/usr/bin/env python3
"""Check a narrow, local review-access attestation checklist; never contacts stores."""

import json
import os
import re
import stat
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple


MAX_BYTES = 128 * 1024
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
ROOT_KEYS = {
    "schema_version",
    "profile",
    "record_kind",
    "intended_artifact_sha256",
    "tested_artifact_sha256",
    "checks",
}
CHECK_KEYS = {"id", "status", "evidence_id"}
DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}")
EVIDENCE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
DISCLAIMER = (
    "Local attestations only; not store approval, policy compliance, "
    "or evidence of actual reviewer, moderation, or production behavior."
)


class InvalidInput(Exception):
    """Carry a static diagnostic code, never an input value."""


def regular_file(info: os.stat_result) -> bool:
    # Windows junctions/reparse points can look like ordinary paths. Reject
    # the final component if its attributes disclose a reparse point.
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISREG(info.st_mode) and not (
        getattr(info, "st_file_attributes", 0) & reparse
    )


def read_regular_file(path: str) -> bytes:
    """Best-effort final-component safety; use a trusted local directory."""
    try:
        before = os.lstat(path)
        if not regular_file(before):
            raise InvalidInput("FILE_UNREADABLE")
        if before.st_size > MAX_BYTES:
            raise InvalidInput("INPUT_TOO_LARGE")

        # On Unix avoid following a replaced symlink or blocking on a FIFO.
        # Platforms without these flags still have the lstat/fstat checks;
        # this is not a filesystem sandbox or a race-proof containment API.
        flags = (
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_BINARY", 0)
        )
        fd = os.open(path, flags)
        try:
            opened = os.fstat(fd)
            if not regular_file(opened) or not os.path.samestat(before, opened):
                raise InvalidInput("FILE_UNREADABLE")
            if opened.st_size > MAX_BYTES:
                raise InvalidInput("INPUT_TOO_LARGE")

            # The actual read is bounded even if the file grows after fstat.
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise InvalidInput("INPUT_TOO_LARGE")
            return raw
        finally:
            os.close(fd)
    except (OSError, ValueError, UnicodeError):
        raise InvalidInput("FILE_UNREADABLE") from None


def unique_object(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise InvalidInput("INVALID_JSON")
        result[key] = value
    return result


def reject_constant(_: str) -> Any:
    # JSON's NaN/Infinity extensions are not standard JSON.
    raise InvalidInput("INVALID_JSON")


def bounded_integer(token: str) -> int:
    # The sole allowed numeric field is schema_version = 1. Avoid parsing
    # unbounded giant integers even under Python 3.9, before schema checks.
    if len(token) > 20:
        raise InvalidInput("INVALID_SCHEMA")
    return int(token)


def reject_float(_: str) -> Any:
    # No float is a legal schema value, even when numerically equal to 1.
    raise InvalidInput("INVALID_SCHEMA")


def parse_json(raw: bytes) -> Any:
    try:
        source = raw.decode("utf-8", errors="strict")
    except UnicodeError:
        raise InvalidInput("INVALID_UTF8") from None
    try:
        return json.loads(
            source,
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
            parse_int=bounded_integer,
            parse_float=reject_float,
        )
    except (ValueError, RecursionError):
        raise InvalidInput("INVALID_JSON") from None


def exact_object(value: Any, keys: set) -> bool:
    return type(value) is dict and value.keys() == keys


def valid_digest(value: Any) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and DIGEST_PATTERN.fullmatch(value) is not None
        and value != "0" * 64
    )


def report(
    verdict: str,
    record_kind: Optional[str] = None,
    artifact_match: Optional[bool] = None,
    passed: int = 0,
    missing: Optional[List[str]] = None,
    failed: Optional[List[str]] = None,
    not_run: Optional[List[str]] = None,
    diagnostic: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "verdict": verdict,
        "record_kind": record_kind,
        "artifact_match": artifact_match,
        "passed": passed,
        "missing": [] if missing is None else missing,
        "failed": [] if failed is None else failed,
        "not_run": [] if not_run is None else not_run,
        "diagnostic": diagnostic,
        "disclaimer": DISCLAIMER,
    }


def check_evidence(value: Any) -> Tuple[int, Dict[str, Any]]:
    if not exact_object(value, ROOT_KEYS):
        raise InvalidInput("INVALID_SCHEMA")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise InvalidInput("INVALID_SCHEMA")
    if value["profile"] != "location-gated-anonymous-chat":
        raise InvalidInput("INVALID_SCHEMA")
    if value["record_kind"] not in ("synthetic", "local-attestation"):
        raise InvalidInput("INVALID_SCHEMA")
    if not valid_digest(value["intended_artifact_sha256"]) or not valid_digest(
        value["tested_artifact_sha256"]
    ):
        raise InvalidInput("INVALID_SCHEMA")
    if type(value["checks"]) is not list or len(value["checks"]) > len(CASE_IDS):
        raise InvalidInput("INVALID_SCHEMA")

    statuses: Dict[str, str] = {}
    used_evidence_ids = set()
    for check in value["checks"]:
        if not exact_object(check, CHECK_KEYS):
            raise InvalidInput("INVALID_SCHEMA")
        case_id, status, evidence_id = check["id"], check["status"], check["evidence_id"]
        if type(case_id) is not str or case_id not in CASE_IDS or case_id in statuses:
            raise InvalidInput("INVALID_SCHEMA")
        if status not in ("pass", "fail", "not_run"):
            raise InvalidInput("INVALID_SCHEMA")
        if status == "not_run":
            if evidence_id is not None:
                raise InvalidInput("INVALID_SCHEMA")
        else:
            if (
                type(evidence_id) is not str
                or not 1 <= len(evidence_id) <= 64
                or EVIDENCE_PATTERN.fullmatch(evidence_id) is None
                or evidence_id in used_evidence_ids
            ):
                raise InvalidInput("INVALID_SCHEMA")
            used_evidence_ids.add(evidence_id)
        statuses[case_id] = status

    # Use only fixed, enumerated case labels in output. Do not echo evidence
    # aliases, digest values, or arbitrary input JSON.
    missing = [case for case in CASE_IDS if case not in statuses]
    failed = [case for case in CASE_IDS if statuses.get(case) == "fail"]
    not_run = [case for case in CASE_IDS if statuses.get(case) == "not_run"]
    passed = sum(status == "pass" for status in statuses.values())
    artifact_match = value["intended_artifact_sha256"] == value["tested_artifact_sha256"]

    complete = artifact_match and passed == len(CASE_IDS)
    return (0 if complete else 1), report(
        "CHECKLIST_COMPLETE" if complete else "CHECKLIST_INCOMPLETE",
        record_kind=value["record_kind"],
        artifact_match=artifact_match,
        passed=passed,
        missing=missing,
        failed=failed,
        not_run=not_run,
    )


def human(result: Dict[str, Any]) -> str:
    def joined(ids: List[str]) -> str:
        return ", ".join(ids) if ids else "(none)"

    return "\n".join(
        (
            result["verdict"],
            "record_kind: " + (result["record_kind"] or "unknown"),
            "artifact_match: "
            + (
                "unknown"
                if result["artifact_match"] is None
                else str(result["artifact_match"]).lower()
            ),
            "passed: " + str(result["passed"]) + "/" + str(len(CASE_IDS)),
            "missing: " + joined(result["missing"]),
            "failed: " + joined(result["failed"]),
            "not_run: " + joined(result["not_run"]),
            "diagnostic: " + (result["diagnostic"] or "(none)"),
            result["disclaimer"],
        )
    )


def plain_local_path(path: str) -> bool:
    """Reject explicit UNC/device/URI forms before any filesystem operation."""
    if not path or path.startswith("-"):
        return False
    if len(path) >= 2 and path[0] in "/\\" and path[1] in "/\\":
        return False
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:[/\\]{2}", path):
        # On Windows, a one-letter drive prefix is a local filesystem path
        # syntax, not a URI. Mapped network volumes and parent directories
        # remain the caller's trusted-local-path responsibility.
        if not (os.name == "nt" and path[1] == ":"):
            return False
    return True


def main(args: Sequence[str]) -> int:
    # A tiny fixed CLI avoids argparse echoing potentially private paths or
    # untrusted arguments when input is malformed.
    as_json = "--json" in args

    try:
        if not (
            len(args) in (1, 2)
            and plain_local_path(args[0])
            and (len(args) == 1 or args[1] == "--json")
        ):
            raise InvalidInput("INVALID_ARGUMENTS")
        raw = read_regular_file(args[0])
        status, result = check_evidence(parse_json(raw))
    except InvalidInput as error:
        status = 2
        # Every raise site supplies a static enum; no path, JSON fragment,
        # external exception text, or evidence alias reaches output.
        result = report("INVALID_INPUT", diagnostic=str(error))

    print(json.dumps(result, ensure_ascii=True) if as_json else human(result))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

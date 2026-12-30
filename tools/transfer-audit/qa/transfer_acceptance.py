#!/usr/bin/env python3
"""Independent black-box acceptance harness, Python 3 standard library only.

All inputs are synthetic, and the CLI is treated as a local attestation evaluator,
not a live Google Play account/transfer validator.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CHECKS = (
    "target_ownership",
    "test_groups",
    "linked_services",
    "billing",
    "ad_integrations",
    "settlement_records",
    "legacy_orders",
)
BATCH = "example-batch"
PACKAGE = "com.example.fixturegame"
SENTINEL = "synthetic-sentinel-input-must-not-echo-7a2c4"

def ev(i, kind, batch=BATCH, package=PACKAGE):
    return {"id": f"event-{i}", "batch_id": batch, "package": package, "kind": kind}

def doc(events, **extras):
    return {"schema_version": 1, "events": events, **extras}

def encoded(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

def stage(count, checks=(), *, batch=BATCH, package=PACKAGE, first=0):
    events = [ev(first+i, kind, batch, package)
              for i, kind in enumerate(("requested", "accepted", "completed")[:count])]
    events += [ev(first+3+i, kind, batch, package) for i, kind in enumerate(checks)]
    return events

def result(state, done=(), batch=BATCH, package=PACKAGE):
    return {"batch_id": batch, "package": package, "state": state,
            "missing_checks": [c for c in CHECKS if c not in done]}

def expect(entries):
    return {"schema_version": 1,
            "transfers": sorted(entries, key=lambda x: (x["batch_id"], x["package"]))}

CASES = []
def valid(name, events, entries, rc):
    CASES.append((name, encoded(doc(events)), rc, expect(entries), False))

def invalid(name, value, *, raw=False, secret=False):
    CASES.append((name, value if raw else encoded(value), 2, None, secret))

valid("requested-only", stage(1), [result("requested")], 1)
valid("accepted-only", stage(2), [result("accepted")], 1)
valid("completed-is-not-verified", stage(3), [result("completed")], 1)
valid("all-seven-required", stage(3, CHECKS), [result("verified", CHECKS)], 0)
valid("unordered-evidence", stage(3, reversed(CHECKS)), [result("verified", CHECKS)], 0)
for missing in CHECKS:
    done = [c for c in CHECKS if c != missing]
    valid("missing-" + missing, stage(3, done), [result("completed", done)], 1)

# IDs globally deduplicated even after later events.
events = stage(3, CHECKS)
valid("duplicates-consecutive", [e for item in events for e in (item, copy.deepcopy(item))],
      [result("verified", CHECKS)], 0)
valid("duplicates-late-and-out-of-order", events + list(reversed(copy.deepcopy(events))),
      [result("verified", CHECKS)], 0)
valid("duplicate-acceptance-remains-pending", stage(2) + [ev(1, "accepted")],
      [result("accepted")], 1)

# Distinct identity requires both batch AND package; two full transfers are sorted.
a = stage(3, CHECKS, batch="z-batch", package="com.example.a", first=20)
b = stage(2, batch="a-batch", package="com.example.z", first=40)
valid("interleaved-two-batches", a[:1]+b[:1]+a[1:4]+b[1:]+a[4:],
      [result("verified", CHECKS, "z-batch", "com.example.a"),
       result("accepted", (), "a-batch", "com.example.z")], 1)
a = stage(3, CHECKS, batch="same-batch", package="com.example.z", first=20)
b = stage(3, CHECKS, batch="same-batch", package="com.example.a", first=40)
valid("two-packages-in-one-batch-sorted", a + b,
      [result("verified", CHECKS, "same-batch", "com.example.z"),
       result("verified", CHECKS, "same-batch", "com.example.a")], 0)
a = stage(2, batch="old-batch", first=20)
b = stage(3, CHECKS, batch="new-batch", first=40)
valid("new-batch-does-not-verify-old-same-package", a+b,
      [result("accepted", (), "old-batch"), result("verified", CHECKS, "new-batch")], 1)
a = stage(3, CHECKS[:-1], batch="same-batch", package="com.example.a", first=20)
b = stage(3, CHECKS[-1:], batch="same-batch", package="com.example.b", first=40)
valid("checks-not-pooled-between-packages", a+b,
      [result("completed", CHECKS[:-1], "same-batch", "com.example.a"),
       result("completed", CHECKS[-1:], "same-batch", "com.example.b")], 1)

# Event state failures.
invalid("accept-without-request", doc([ev(1, "accepted")]))
invalid("complete-without-request", doc([ev(1, "completed")]))
invalid("complete-without-accept", doc([ev(1, "requested"), ev(2, "completed")]))
invalid("accept-after-complete", doc(stage(3)+[ev(20, "accepted")]))
invalid("new-request-id-after-complete", doc(stage(3)+[ev(20, "requested")]))
for kind in CHECKS:
    invalid("pre-completion-" + kind, doc(stage(2)+[ev(9, kind)]))
invalid("wrong-batch-completion", doc(stage(2)+[ev(3, "completed", "other-batch")]))
invalid("wrong-package-completion", doc(stage(2)+[ev(3, "completed", BATCH, "com.example.other")]))
invalid("wrong-batch-evidence", doc(stage(3)+[ev(3, "target_ownership", "other-batch")]))
invalid("wrong-package-evidence", doc(stage(3)+[ev(3, "billing", BATCH, "com.example.other")]))
invalid("public-update-not-ownership", doc(stage(3)+[ev(3, "public_app_update")]))

# Global ID integrity, even when the conflicting event is otherwise legal.
invalid("conflicting-duplicate-kind", doc([ev(0, "requested"), ev(0, "accepted")]))
invalid("conflicting-duplicate-batch", doc([ev(0, "requested"), ev(0, "requested", "other-batch")]))
invalid("conflicting-duplicate-package", doc([ev(0, "requested"), ev(0, "requested", BATCH, "com.example.other")]))
invalid("conflicting-duplicate-evidence", doc(stage(3)+[ev(4,"billing"),ev(4,"legacy_orders")]))

# Schema and JSON structure. No coercions, unknown fields or duplicate keys.
for value in (None, [], 1, "schema"):
    invalid("root-not-object-" + type(value).__name__, value)
for version in (0, 2, -1, True, 1.0, "1", None):
    invalid("bad-version-" + repr(version), {"schema_version":version,"events":stage(1)})
invalid("missing-version", {"events":stage(1)})
invalid("missing-events", {"schema_version":1})
invalid("no-events", doc([]))
invalid("events-not-array", doc({"0":ev(0,"requested")}))
invalid("event-not-object", doc([True]))
invalid("unknown-root-field", doc(stage(1), **{SENTINEL: True}), secret=True)
x = ev(0,"requested"); x[SENTINEL] = True
invalid("unknown-event-field", doc([x]), secret=True)
for field in ("id", "batch_id", "package", "kind"):
    x = ev(0,"requested"); del x[field]
    invalid("missing-event-field-"+field,doc([x]))
    for value in (None, True, 123, {}, []):
        x=ev(0,"requested"); x[field]=value
        invalid("event-field-wrong-type-"+field+"-"+type(value).__name__,doc([x]))
for field in ("id","batch_id","package"):
    for value in ("", "   "):
        x=ev(0,"requested"); x[field]=value
        invalid("empty-identity-"+field+"-"+repr(value),doc([x]))
invalid("unknown-event-kind", doc([ev(0,SENTINEL)]), secret=True)
invalid("trailing-garbage", encoded(doc(stage(1)))+b" {}\n", raw=True)
invalid("truncated", encoded(doc(stage(1)))[:-3], raw=True)
invalid("invalid-utf8", b'{"schema_version":1,"events":["\xff"]}', raw=True)
invalid("empty-document", b"", raw=True)
invalid("duplicate-root-key", b'{"schema_version":1,"schema_version":1,"events":'+encoded(stage(1))+b'}', raw=True)
invalid("duplicate-event-key", b'{"schema_version":1,"events":[{"id":"event-0","id":"event-0","kind":"requested","batch_id":"example-batch","package":"com.example.fixturegame"}]}', raw=True)

# Serde struct positional-array deserialization must not weaken the object schema.
invalid("root-positional-struct-array", [1, stage(1)])
invalid("event-positional-struct-array", doc([[ev(0,"requested")[k] for k in ("id","batch_id","package","kind")]]))
invalid("mixed-object-positional-event-array", doc([ev(0,"requested"), [ev(1,"accepted")[k] for k in ("id","batch_id","package","kind")]]))

def fingerprint(file):
    stat = file.stat()
    return hashlib.sha256(file.read_bytes()).hexdigest(), stat.st_size, stat.st_mtime_ns

def canonical_output(payload):
    actual = json.loads(payload.decode("utf-8"))
    assert type(actual) is dict and set(actual) == {"schema_version","transfers"}, repr(actual)
    assert type(actual["schema_version"]) is int and actual["schema_version"] == 1, repr(actual)
    assert type(actual["transfers"]) is list, repr(actual)
    for t in actual["transfers"]:
        assert type(t) is dict and set(t) == {"batch_id","package","state","missing_checks"}, repr(t)
        assert all(type(t[k]) is str for k in ("batch_id","package","state")), repr(t)
        assert type(t["missing_checks"]) is list and all(type(x) is str for x in t["missing_checks"]), repr(t)
        assert len(set(t["missing_checks"])) == len(t["missing_checks"]), repr(t)
        assert set(t["missing_checks"]) <= set(CHECKS), repr(t)
        t["missing_checks"] = sorted(t["missing_checks"])
    return actual

def run_case(bin_path, case, temp):
    name, payload, rc, expected, secret = case
    f = temp / "input.json"
    f.write_bytes(payload)
    before = fingerprint(f)
    command = [str(bin_path), "check", str(f), "--json"]
    first = subprocess.run(command, capture_output=True, timeout=15)
    assert before == fingerprint(f), "input modified on first run"
    second = subprocess.run(command, capture_output=True, timeout=15)
    assert before == fingerprint(f), "input modified on repeat"
    first_t = (first.returncode, first.stdout, first.stderr)
    assert first_t == (second.returncode, second.stdout, second.stderr), "repeat outputs/status differ"
    assert first.returncode == rc, f"expected exit {rc}, got {first.returncode}; stdout={first.stdout[:600]!r} stderr={first.stderr[:600]!r}"
    if secret:
        assert SENTINEL.encode() not in first.stdout + first.stderr, "untrusted input value/key echoed in diagnostic"
    if expected is not None:
        actual = canonical_output(first.stdout)
        for t in expected["transfers"]:
            t["missing_checks"] = sorted(t["missing_checks"])
        assert actual == expected, f"expected {expected!r}, got {actual!r}"
    return first_t

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("--report", type=Path)
    args = cli.parse_args()
    bin_path = args.binary.resolve(strict=True)
    failures = []
    with tempfile.TemporaryDirectory(prefix="transfer-qa-") as directory:
        tmp = Path(directory)
        for case in CASES:
            name = case[0]
            try:
                run_case(bin_path, case, tmp)
            except (AssertionError, ValueError, OSError, subprocess.SubprocessError) as exc:
                print("FAIL", name, str(exc))
                failures.append({"case":name, "expected_exit":case[2],"input":case[1].decode("utf-8","backslashreplace"),"failure":str(exc)})
            else:
                print("PASS", name)
    report={"cases":len(CASES),"passed":len(CASES)-len(failures),"failed":len(failures),"failures":failures,
            "binary_sha256":hashlib.sha256(bin_path.read_bytes()).hexdigest(),
            "runner_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "notes":"Every case repeats the same command and verifies exit/stdout/stderr determinism and unchanged input SHA256, size, mtime. No live Google Play state was inspected."}
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if args.report:
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return bool(failures)

if __name__ == "__main__":
    sys.exit(main())

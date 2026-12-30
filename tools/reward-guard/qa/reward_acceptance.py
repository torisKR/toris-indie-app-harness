#!/usr/bin/env python3
"""Independent reward-guard v1 black-box contract tests.

Usage: python3 reward_acceptance.py /path/to/reward-guard [--report report.json]
The test traces are synthetic and temporary (no SDK/account or real IDs).
"""
import argparse
import collections
import hashlib
import itertools
import json
import os
from pathlib import Path
import random
import stat
import subprocess
import sys
import tempfile

SCHEMA = 1
TOOLS = ("sdk_callbacks", "receipt_authenticity", "actual_player_balance", "production_ad_revenue")
MO = {"started", "earned", "granted"}
EVENT_KEYS = {"event_id", "attempt_id", "kind", "amount"}
KINDS = MO | {"dismissed", "failed", "finalized"}


def e(n, attempt, kind, amount=None):
    return {"event_id": str(n), "attempt_id": attempt, "kind": kind, "amount": amount}


def sequence(kinds, attempt="fixture-a", amount=7, start=1):
    return [e(f"{attempt}_{start+i}", attempt, kind, amount if kind in MO else None)
            for i, kind in enumerate(kinds)]


def trace(events):
    return {"schema_version": 1, "events": events}


def oracle(events):
    """Reference reducer independent of Rust implementation, pure fixture observation."""
    seen = {}
    attempts = {}
    replayed = 0
    for event in events:
        eid = event["event_id"]
        aid = event["attempt_id"]
        kind = event["kind"]
        units = event["amount"]
        if eid in seen:
            if seen[eid] != event:
                raise ValueError("conflicting replay")
            replayed += 1
            continue
        seen[eid] = event
        if aid not in attempts:
            attempts[aid] = dict(attempt_id=aid, expected_units=None, earned_callbacks=0,
                                 grant_events=0, dismissed=False, failed=False, finalized=False,
                                 status="", violations=set())
            if kind != "started":
                attempts[aid]["violations"].add("missing_start")
        state = attempts[aid]
        bad = state["violations"]
        if state["finalized"]:
            bad.add("after_finalized")
            continue
        if kind == "started":
            if state["expected_units"] is None:
                state["expected_units"] = units
            else:
                bad.add("duplicate_start")
        elif kind == "earned":
            state["earned_callbacks"] += 1
            if units != state["expected_units"]:
                bad.add("amount_mismatch")
        elif kind == "granted":
            state["grant_events"] += 1
            if state["earned_callbacks"] == 0:
                bad.add("grant_before_earn")
            if units != state["expected_units"]:
                bad.add("amount_mismatch")
            if state["grant_events"] > 1:
                bad.add("multiple_grants")
        elif kind == "dismissed":
            state["dismissed"] = True
        elif kind == "failed":
            state["failed"] = True
        elif kind == "finalized":
            state["finalized"] = True
            if not (state["dismissed"] or state["failed"]):
                bad.add("missing_terminal")
            if state["earned_callbacks"] and not state["grant_events"]:
                bad.add("missing_grant")
        else:
            raise AssertionError(kind)
        if state["dismissed"] and state["failed"]:
            bad.add("conflicting_terminal")
        if state["failed"] and state["earned_callbacks"]:
            bad.add("earned_and_failed")
        if state["failed"] and state["grant_events"]:
            bad.add("grant_on_failure")

    counts = collections.Counter()
    records = []
    for aid in sorted(attempts):
        state = attempts[aid]
        state["status"] = ("fail" if state["violations"] else
                           "pass" if state["finalized"] else "incomplete")
        state["violations"] = sorted(state["violations"])
        records.append(state)
        counts[state["status"]] += 1
    return {"schema_version": SCHEMA,
            "summary": {"attempts": len(records), "pass": counts["pass"],
                        "fail": counts["fail"], "incomplete": counts["incomplete"],
                        "unique_events": len(seen), "replayed_events": replayed},
            "attempts": records,
            "limits": {name: "not_evaluated" for name in TOOLS}}


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def payload(events):
    return encode(trace(events))


def valid_cases():
    """Named hand-designed examples plus deterministic permutation/property fixtures."""
    fixtures = [
        ("rewarded", ["started", "earned", "granted", "dismissed", "finalized"]),
        ("earn_after_dismiss", ["started", "dismissed", "earned", "granted", "finalized"]),
        ("grant_after_dismiss", ["started", "earned", "dismissed", "granted", "finalized"]),
        ("dismissed_no_earn", ["started", "dismissed", "finalized"]),
        ("failed_no_earn", ["started", "failed", "finalized"]),
        ("repeat_earned", ["started", "earned", "earned", "dismissed", "granted", "finalized"]),
        ("repeat_dismissed", ["started", "dismissed", "dismissed", "finalized"]),
        ("repeat_failed", ["started", "failed", "failed", "finalized"]),
        ("incomplete_start", ["started"]),
        ("incomplete_earned", ["started", "earned"]),
        ("incomplete_dismissed", ["started", "dismissed"]),
        ("incomplete_failed", ["started", "failed"]),
        ("incomplete_granted", ["started", "earned", "granted", "dismissed"]),
        ("incomplete_reward", ["started", "earned", "granted"]),
        ("finalized_without_terminal", ["started", "finalized"]),
        ("reward_without_terminal", ["started", "earned", "granted", "finalized"]),
        ("earn_missing_grant", ["started", "earned", "dismissed", "finalized"]),
        ("grant_before_earn", ["started", "granted", "earned", "dismissed", "finalized"]),
        ("duplicate_distinct_grant", ["started", "earned", "granted", "granted", "dismissed", "finalized"]),
        ("duplicate_start", ["started", "started", "dismissed", "finalized"]),
        ("missing_start_earned", ["earned", "started", "granted", "dismissed", "finalized"]),
        ("missing_start_just_dismissed", ["dismissed", "finalized"]),
        ("missing_start_just_granted", ["granted"]),
        ("missing_start_just_failed", ["failed", "finalized"]),
        ("missing_start_finalize", ["finalized"]),
        ("conflicting_terminal", ["started", "dismissed", "failed", "finalized"]),
        ("conflicting_terminal_reverse", ["started", "failed", "dismissed", "finalized"]),
        ("earn_failed", ["started", "earned", "failed", "granted", "finalized"]),
        ("fail_then_earn", ["started", "failed", "earned", "granted", "finalized"]),
        ("grant_on_failure", ["started", "failed", "granted", "finalized"]),
        ("grant_then_failure", ["started", "earned", "granted", "failed", "finalized"]),
        ("violations_without_finalize", ["started", "granted", "failed"]),
        ("multiple_failure_modes", ["granted", "earned", "started", "started", "failed", "dismissed", "finalized", "granted"]),
    ]
    for name, kinds in fixtures:
        yield name, sequence(kinds)
    for kind in sorted(KINDS):
        yield "after_finalized_" + kind, sequence(["started", "dismissed", "finalized", kind])
    for kind in sorted(KINDS):
        events = sequence(["started", "earned", "granted", "dismissed", "finalized"])
        events.append(e("new_" + kind, "fixture-b", kind, 7 if kind in MO else None))
        yield "different_attempt_after_finalized_" + kind, events
    for index in (1, 2):
        for amount in (1, 8, 1_000_000_000):
            events = sequence(["started", "earned", "granted", "dismissed", "finalized"])
            events[index]["amount"] = amount
            yield f"mismatch_{index}_{amount}", events
    events = sequence(["started", "earned", "earned", "granted", "dismissed", "finalized"])
    events[2]["amount"] = 9
    yield "conflicting_earn_amount", events
    events = sequence(["started", "started", "earned", "granted", "dismissed", "finalized"])
    events[1]["amount"] = 9
    yield "duplicate_start_first_expected_immutable", events
    for amount in (1, 1_000_000_000):
        yield f"amount_bound_{amount}", sequence(["started", "earned", "granted", "dismissed", "finalized"], amount=amount)
    # Exact replay of each event, even when replay arrives after finalization.
    events = sequence(["started", "earned", "granted", "dismissed", "finalized"])
    for idx in range(len(events)):
        yield "replay_immediate_" + str(idx), events[:idx+1] + [dict(events[idx])] + events[idx+1:]
        yield "replay_after_finalize_" + str(idx), events + [dict(events[idx])]
    yield "all_replayed_after_finalize", events + list(reversed(events))
    yield "leftmost_id_length_bound", [
        e("x"*64, "z"*64, "started", 1),
        e("_", "z"*64, "dismissed"),
        e("-", "z"*64, "finalized"),
    ]
    # Case-sensitive IDs, hyphen/underscore allowed, lexicographic ASCII sorting.
    ordering = ["z", "A", "-", "_", "a", "0", "9", "Z"]
    groups = [sequence(["started", "dismissed", "finalized"], aid) for aid in ordering]
    yield "attempt_order_ascii", [event for round_ in zip(*groups) for event in round_]
    a = sequence(["started", "dismissed", "finalized"], "fixture-z")
    b = sequence(["started", "earned", "granted", "dismissed", "finalized"], "fixture-a")
    c = sequence(["started", "earned"], "fixture-c")
    d = sequence(["started", "granted", "failed", "finalized"], "fixture-d")
    yield "mixed_interleaved_status", [event for column in itertools.zip_longest(a,b,c,d) for event in column if event]
    # All orderings: precisely 24 permutations of earn/grant/dismiss/finalize.
    for idx, p in enumerate(itertools.permutations(("earned", "granted", "dismissed", "finalized"))):
        yield f"permutation_reward_{idx}", sequence(("started",)+p)
    for idx, p in enumerate(itertools.permutations(("failed", "earned", "granted", "finalized"))):
        yield f"permutation_failure_reward_{idx}", sequence(("started",)+p)
    # Seeded fixture variations independent of production implementation.
    rng = random.Random(20261229)
    for idx in range(160):
        events = []
        for j in range(rng.randrange(1, 5)):
            aid = f"fixture-{j}"
            length = rng.randrange(1, 10)
            kinds = [rng.choice(sorted(KINDS)) for _ in range(length)]
            if idx % 3:
                kinds[0] = "started"
            act = sequence(kinds, aid)
            for event in act:
                if event["kind"] in MO and rng.random() < 0.3:
                    event["amount"] = rng.choice([1, 7, 9, 1_000_000_000])
            # Create an arbitrary mixed observation order across attempts.
            while act:
                at = rng.randrange(len(events)+1)
                events.insert(at, act.pop(0))
        # Exact reproduction at arbitrary later points and mixed state.
        if idx % 4 == 0:
            for _ in range(rng.randrange(1, 5)):
                ref = rng.randrange(len(events))
                events.insert(rng.randrange(ref+1, len(events)+1), dict(events[ref]))
        yield f"seeded_{idx:03d}", events
    # Nonempty and maximum raw-event count accept (IDs replayed).
    events = sequence(["started", "dismissed", "finalized"])
    yield "max_raw_event_count_10000", events + [events[2]] * 9997


def invalid_cases():
    good = sequence(["started", "dismissed", "finalized"])
    a = good[0]
    yield "empty_file", b""
    yield "invalid_utf8", b"\xff"
    yield "invalid_utf8_in_json_string", b'{"schema_version":1,"events":[{"event_id":"\xff"}]}'
    yield "truncated", b'{"schema_version":1,"events":['
    yield "trailing_data", payload(good) + b"{}"
    yield "trailing_nul", payload(good) + b"\x00"
    for name, value in [("root_array", [1, good]), ("root_null", None),
                        ("root_false", False), ("root_number", 1), ("root_string", "x")]:
        yield name, encode(value)
    for name, val in [("version_0", 0), ("version_2", 2), ("version_string", "1"),
                      ("version_bool", True), ("version_null", None), ("version_float", 1.0)]:
        yield name, encode({"schema_version": val, "events": good})
    for name, val in [("events_empty", []), ("events_null", None), ("events_object", {}),
                      ("events_string", "x"), ("events_bool", True)]:
        yield name, encode({"schema_version": 1, "events": val})
    yield "missing_schema_version", encode({"events": good})
    yield "missing_events", encode({"schema_version": 1})
    yield "unknown_root_field", encode(dict(trace(good), injected="redacted-fixture"))
    yield "duplicate_root_schema", b'{"schema_version":1,"schema_version":1,"events":' + encode(good) + b'}'
    yield "duplicate_root_events", b'{"schema_version":1,"events":' + encode(good) + b',"events":' + encode(good) + b'}'
    for name, val in [("event_array", list(a.values())), ("event_null", None), ("event_bool", True),
                      ("event_number", 1), ("event_string", "x")]:
        yield name, payload([val])
    for key in sorted(EVENT_KEYS):
        value = a[key]
        rec = dict(a)
        del rec[key]
        yield "missing_event_" + key, payload([rec])
        # Duplicate identical values are still a schema error.
        raw = encode(a)
        raw = raw[:-1] + b"," + encode(key)+b":"+encode(value)+b"}"
        yield "duplicate_event_" + key, b'{"schema_version":1,"events":['+raw+b']}'
    rec = dict(a, injected="redacted-fixture")
    yield "unknown_event_field", payload([rec])
    for key in ("event_id", "attempt_id"):
        for label, val in [("empty", ""), ("long65", "x"*65), ("space", "x y"),
                           ("unicode", "가"), ("slash", "x/y"), ("backslash", "x\\y"),
                           ("dot", "x.y"), ("newline", "x\ny"), ("nullbyte", "x\x00"),
                           ("control", "\u0002"), ("integer", 1), ("bool", True), ("null", None),
                           ("array", ["x"]), ("object", {"x": "y"})]:
            yield f"{key}_{label}", payload([dict(a, **{key:val})])
    for label, bad in [("unknown", "load"), ("uppercase", "Started"), ("number", 1), ("bool", True),
                       ("null", None), ("array", ["started"]), ("externally_tagged", {"started": None})]:
        yield "kind_" + label, payload([dict(a, kind=bad)])
    for kind in sorted(MO):
        for label, value in [("zero", 0), ("neg", -1), ("overmax", 1_000_000_001),
                             ("u64overflow", 2**64), ("float", 7.0), ("bool", True),
                             ("string", "7"), ("null", None), ("array", [7]), ("object", {"x":7})]:
            yield f"{kind}_bad_amount_{label}", payload([e("fixture-event", "fixture-attempt", kind, value)])
    for kind in sorted(KINDS - MO):
        for label, value in [("zero", 0), ("positive", 7), ("bool", False), ("string", "null"),
                             ("float", 0.0), ("object", {}), ("array", [])]:
            yield f"{kind}_not_explicit_null_{label}", payload([e("fixture-event", "fixture-attempt", kind, value)])
    for tok in (b"1e0", b"+1", b"01", b"1.0", b"NaN", b"Infinity", b"-Infinity", b"1e9999"):
        raw = payload([e("fixture-event", "fixture-attempt", "started", 7)])
        yield "noninteger_token_" + tok.decode(), raw.replace(b'"amount":7', b'"amount":' + tok)
    for label, rec in [("amount", dict(a, amount=9)), ("kind", dict(a, kind="earned")),
                       ("attempt", dict(a, attempt_id="fixture-other")),
                       ("terminal", dict(a, kind="dismissed", amount=None))]:
        yield "global_replay_conflict_"+label, payload(good+[rec])
    yield "raw_event_limit_10001", payload(good + [good[-1]]*9998)
    yield "byte_limit_over", payload(good) + b" "*(1048577-len(payload(good)))


def invocation(binary, args, timeout=8):
    try:
        p = subprocess.run([str(binary)] + [str(s) for s in args], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"exit": "timeout", "stdout": b"", "stderr": b""}
    return {"exit": p.returncode, "stdout": p.stdout, "stderr": p.stderr}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def expectation(report):
    return 1 if report["summary"]["fail"] or report["summary"]["incomplete"] else 0


def result(out, code, report=None, prohibit=b""):
    if out["exit"] != code:
        return f"exit {out['exit']} expected {code}"
    if code == 2:
        if out["stdout"]:
            return "invalid input emitted stdout"
        if prohibit and prohibit in out["stderr"]:
            return "diagnostics echoed marker"
        return ""
    if report is None:
        return ""
    def unique_fields(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("duplicate report field")
            obj[k] = v
        return obj
    def forbidden_constant(tok):
        raise ValueError("non-JSON number")
    try:
        actual = json.loads(out["stdout"].decode("utf-8"), object_pairs_hook=unique_fields,
                            parse_constant=forbidden_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as ex:
        return f"invalid JSON report: {ex}"
    # Serialized canonical equality distinguishes true/1 and 1.0/1,
    # which Python's normal structural equality would conflate.
    act = json.dumps(actual, sort_keys=True, ensure_ascii=False)
    want = json.dumps(report, sort_keys=True, ensure_ascii=False)
    if act != want:
        return f"report mismatch (actual SHA {digest(act.encode())}, expected SHA {digest(want.encode())})"
    return ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--report", type=Path)
    ns = parser.parse_args()
    binary = ns.binary.resolve()
    if not binary.is_file():
        parser.error("binary missing")
    checks = []
    with tempfile.TemporaryDirectory(prefix="reward-qa-", dir=Path(__file__).resolve().parent) as tmp:
        root = Path(tmp)
        path = root / "trace.json"
        def run(name, data, code, exp=None, args=None, marker=b""):
            before = digest(data)
            path.write_bytes(data)
            mtime = path.stat().st_mtime_ns
            out = invocation(binary, args if args is not None else ["check", path, "--json"])
            why = result(out, code, exp, marker)
            if path.stat().st_mtime_ns != mtime or digest(path.read_bytes()) != before:
                why += "; input mutated"
            checks.append({"case":name, "expected_exit":code, "actual_exit":out["exit"],
                           "pass":not why, "error":why})
        for name, events in valid_cases():
            exp = oracle(events)
            run(name, payload(events), expectation(exp), exp)
        # Exact 1 MiB fixture, legal surrounding whitespace.
        base = sequence(["started","dismissed","finalized"])
        expected = oracle(base)
        raw = payload(base)
        run("byte_limit_exact_1mib", raw + b" "*(1048576-len(raw)), 0, expected)
        # Equal semantic event despite reordered keys/JSON escape spellings.
        reordered = {k: base[-1][k] for k in reversed(tuple(base[-1]))}
        events = base + [reordered]
        run("semantic_replay_reordered_keys", payload(events), 0, oracle(events))
        escaped_event = encode(reordered).replace(b"finalized", b"finaliz\\u0065d")
        raw_replay = raw[:-2] + b"," + escaped_event + b"]}"
        run("semantic_replay_escaped_kind", raw_replay, 0, oracle(events))
        # JSON-equivalent duplicate field name must still be rejected.
        first = encode(base[0])
        duplicate_encoded = first[:-1] + b',"\\u0065vent_id":' + encode(base[0]["event_id"]) + b"}"
        run("duplicate_escaped_event_field", b'{"schema_version":1,"events":['+duplicate_encoded+b']}', 2)
        for name, data in invalid_cases():
            run(name, data, 2)
        # Refuse leakage of user-controlled text (synthetic marker; not a real secret).
        marker = b"fixture_marker_do_not_echo"
        run("unknown_kind_diagnostic_no_echo", payload([dict(base[0], kind=marker.decode())]), 2, marker=marker)
        run("unknown_key_diagnostic_no_echo", payload([dict(base[0], **{marker.decode():123})]), 2, marker=marker)
        run("invalid_id_diagnostic_no_echo", payload([dict(base[0], event_id=marker.decode()+"/")]), 2, marker=marker)
        # CLI and read-only boundaries, error output must be empty stdout.
        bad_args = [("no_args", []), ("command_missing_input", ["check"]),
                    ("unknown_command", ["verify", path]), ("unknown_flag", ["check", path, "--bogus"]),
                    ("extra_arg", ["check", path, "--json", "extra"]), ("duplicate_json_flag", ["check",path,"--json","--json"]),
                    ("flag_before_command", ["--json","check",path]),("flag_without_path",["check","--json"]),
                    ("nonexistent_file", ["check", root/"missing.json","--json"]),
                    ("directory",["check",root,"--json"])]
        for name,args in bad_args:
            run("cli_"+name, raw, 2, args=args)
        path.write_bytes(raw)
        # Portable direct symlink/nonregular file tests; skip if host lacks feature.
        try:
            link = root/"link.json"
            link.symlink_to(path)
        except (AttributeError, NotImplementedError, OSError):
            pass
        else:
            run("cli_direct_symlink",raw,2,args=["check",link,"--json"])
        if hasattr(os, "mkfifo"):
            fifo=root/"fixture.fifo"
            try:
                os.mkfifo(fifo)
            except OSError:
                pass
            else:
                run("cli_nonregular_fifo",raw,2,args=["check",fifo,"--json"])
        # Read-only input (the directory is still a normal temp dir). Byte and mtime invariance.
        path.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        out = invocation(binary, ["check", path, "--json"])
        why=result(out,0,expected)
        checks.append({"case":"cli_readonly_file","expected_exit":0,"actual_exit":out["exit"],"pass":not why and path.read_bytes()==raw,"error":why})
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        # Deterministic report bytes and exact semantic content.
        out1=invocation(binary, ["check",path,"--json"])
        out2=invocation(binary, ["check",path,"--json"])
        why=result(out1,0,expected)
        if out1["stdout"] != out2["stdout"] or out1["exit"] != out2["exit"]:
            why += "; nondeterministic"
        checks.append({"case":"cli_repeat_determinism","expected_exit":0,"actual_exit":out1["exit"],"pass":not why,"error":why})
        # Human output contract: status/attempt + offline/fixture/local scope;
        # don't require English-specific punctuation or exact formatting.
        for name, events in [("pass",base),("incomplete",sequence(["started"])),
                             ("fail",sequence(["started","granted","finalized"]))]:
            path.write_bytes(payload(events))
            exp=oracle(events)
            code=expectation(exp)
            out=invocation(binary, ["check",path])
            why=result(out, code)
            human=out["stdout"].decode("utf-8",errors="replace").lower()
            if not any(k in human for k in ("fixture","offline","local","로컬","합성")):
                why += "; missing local fixture scope"
            if name not in human or events[0]["attempt_id"].lower() not in human:
                why += "; missing attempt/status"
            if name == "fail":
                for violation in exp["attempts"][0]["violations"]:
                    if violation not in human:
                        why += "; missing violation "+violation
            checks.append({"case":"cli_human_"+name,"expected_exit":code,"actual_exit":out["exit"],"pass":not why,"error":why})
    failed = [c for c in checks if not c["pass"]]
    ex = collections.Counter(str(c["expected_exit"]) for c in checks)
    summary = {"binary_sha256": digest(binary.read_bytes()), "total": len(checks),
               "passed": len(checks)-len(failed), "failed": len(failed),
               "expected_exit_counts":dict(sorted(ex.items())), "cases": checks}
    print(json.dumps({k:v for k,v in summary.items() if k!="cases"},ensure_ascii=False))
    for c in failed[:20]:
        print(c["case"]+": "+c["error"], file=sys.stderr)
    if ns.report:
        ns.report.write_text(json.dumps(summary, indent=2, ensure_ascii=False)+"\n",encoding="utf-8")
    return 1 if failed else 0

if __name__ == "__main__":
    sys.exit(main())

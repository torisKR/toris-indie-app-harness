#!/usr/bin/env python3
"""Synthetic, offline, black-box security probes for play-transfer-audit.

No production accounts, remote calls, writes to inputs, or real secrets.
Requires the candidate executable as the first command-line argument.
"""
import copy
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

CHECKS = [
    "target_ownership", "test_groups", "linked_services", "billing",
    "ad_integrations", "settlement_records", "legacy_orders",
]
PKG = "com.example.game"
BATCH = "demo"
MARKER = "SYNTHETIC_DO_NOT_ECHO_913708"
EVENT_KEYS = ("id", "batch_id", "package", "kind")


def ev(i, kind, batch=BATCH, pkg=PKG):
    return {"id": str(i), "batch_id": batch, "package": pkg, "kind": kind}


def seq(start=0, batch=BATCH, pkg=PKG, checks=CHECKS):
    return [ev(start + i, k, batch, pkg)
            for i, k in enumerate(["requested", "accepted", "completed", *checks])]


def data(events):
    return json.dumps({"schema_version": 1, "events": events}, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


def summary(batch=BATCH, pkg=PKG, state="verified", missing=None):
    return {"batch_id": batch, "package": pkg, "state": state,
            "missing_checks": [] if missing is None else list(missing)}


def snapshot(path):
    st = path.stat()
    return (hashlib.sha256(path.read_bytes()).hexdigest(), st.st_size, st.st_mtime_ns)


class Prober:
    def __init__(self, binary, directory):
        self.binary = str(pathlib.Path(binary).resolve(strict=True))
        self.directory = pathlib.Path(directory)
        self.rows = []
        self.n = 0

    def run(self, name, body, expected, states=None, assert_generic=False,
            same_twice=False, human=False, path=None, immutable=True):
        """expected is a code or a tuple of acceptable codes (explicitly optional)."""
        self.n += 1
        if path is None:
            path = self.directory / f"probe-{self.n}.json"
            path.write_bytes(body)
        before = snapshot(path) if immutable and path.is_file() else None
        command = [self.binary, "check", str(path)]
        if not human:
            command.append("--json")
        t0 = time.monotonic()
        item = {"name": name, "expected": expected, "command": ["check", path.name,
                *([] if human else ["--json"])]}
        try:
            p = subprocess.run(command, capture_output=True, timeout=3)
            elapsed = time.monotonic() - t0
            item.update(code=p.returncode, elapsed_ms=round(elapsed * 1000),
                        stdout=p.stdout.decode("utf-8", errors="replace")[:1000],
                        stderr=p.stderr.decode("utf-8", errors="replace")[:500])
            allowed = (expected,) if isinstance(expected, int) else expected
            assert p.returncode in allowed, f"wanted {allowed}, observed {p.returncode}"
            if p.returncode == 2:
                assert p.stdout == b"", "invalid input emitted stdout"
            elif not human:
                report = json.loads(p.stdout)
                assert report.get("schema_version") == 1
                assert set(report) == {"schema_version", "transfers"}, "unexpected report keys"
                if states is not None:
                    # Missing checks order is part of the declared interface; output must be sorted.
                    assert report["transfers"] == states, (
                        f"wanted {states!r}, observed {report['transfers']!r}")
                assert p.stderr == b"", "successful/pending report emitted stderr"
            if assert_generic:
                assert MARKER.encode() not in p.stdout+p.stderr, "diagnostic containing raw synthetic secret"
                assert not path.name.encode() in p.stderr, "diagnostic containing supplied basename"
            if same_twice:
                q = subprocess.run(command, capture_output=True, timeout=3)
                assert (q.returncode,q.stdout,q.stderr) == (p.returncode,p.stdout,p.stderr), "nondeterministic"
            if before is not None:
                assert snapshot(path) == before, "input changed during read"
            item["result"] = "PASS"
        except (AssertionError, ValueError, subprocess.TimeoutExpired) as exc:
            item["result"] = "FAIL"
            item["error"] = str(exc)
        self.rows.append(item)
        print(f"{item['result']} {name} {(item.get('code'))!s} {item.get('error','')}", flush=True)

    def emit(self, out):
        pathlib.Path(out).write_text(json.dumps(self.rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        failed = [r for r in self.rows if r["result"] != "PASS"]
        print(f"TOTAL={len(self.rows)} PASS={len(self.rows)-len(failed)} FAIL={len(failed)}")
        return bool(failed)


def probes(p):
    base = seq()
    control = data(base)
    p.run("full lifecycle all seven evidence", control, 0, [summary()], same_twice=True)
    p.run("requested is not accepted/completed/verified", data(base[:1]), 1,
          [summary(state="requested", missing=CHECKS)])
    p.run("accepted is not completed/verified", data(base[:2]), 1,
          [summary(state="accepted", missing=CHECKS)])
    p.run("completed without evidence pending", data(base[:3]), 1,
          [summary(state="completed", missing=CHECKS)])
    for missing in CHECKS:
        remaining = [x for x in CHECKS if x != missing]
        p.run(f"omitted {missing} must block exit0", data(seq(checks=remaining)), 1,
              [summary(state="completed", missing=[missing])])
    p.run("post-completion arbitrary checklist order", data(seq(checks=CHECKS[::-1])), 0,
          [summary()])
    p.run("identical duplicate events anywhere idempotent", data(base + [base[0], base[-1], base[2]]),
          0, [summary()])
    p.run("identical duplicate accepted still pending", data(base[:2] + [base[1],base[0]]), 1,
          [summary(state="accepted", missing=CHECKS)])
    p.run("duplicate semantic event reordered JSON object keys same ID", data(
        base + [dict(reversed(list(base[0].items())))]), 0, [summary()])
    p.run("different ID, same lifecycle transition invalid", data(base+[ev("extra","completed")]), 2)
    p.run("global ID conflicts within same pair", data(base+[dict(base[0],kind="accepted")]), 2)
    p.run("global ID conflicts different batch", data(base+[dict(base[0],batch_id="other")]), 2)
    p.run("global ID conflicts different package", data(base+[dict(base[0],package="com.example.other")]), 2)
    p.run("conflict on subsequent evidence duplicate", data(base+[dict(base[3],kind="billing")]), 2)
    p.run("wrong batch completion cannot close first", data(base[:2]+[ev("other","completed","other")]), 2)
    p.run("wrong package completion cannot close first", data(base[:2]+[ev("other","completed",pkg="com.example.other")]), 2)
    p.run("pre-completion evidence denied after requested", data([base[0],base[3],base[1],base[2],*base[4:]]), 2)
    p.run("pre-completion evidence denied after accepted", data([base[0],base[1],base[3],base[2],*base[4:]]), 2)
    p.run("accepted before requested denied", data([base[1],base[0],*base[2:]]), 2)
    p.run("completed before accepted denied", data([base[0],base[2],base[1],*base[3:]]), 2)
    p.run("only unrelated verification evidence denied",data([base[-1]]),2)
    p.run("same pkg, valid second batch remains pending and sorted", data(
        seq(100,"z-batch") + [ev("pending","requested","a-batch")]), 1,
        [summary("a-batch",state="requested",missing=CHECKS),summary("z-batch")],same_twice=True)
    p.run("same batch, package isolation",data(seq(100,pkg="com.example.z") +
        [ev("other","requested",pkg="com.example.a")]),1,
        [summary(pkg="com.example.a",state="requested",missing=CHECKS),summary(pkg="com.example.z")])
    p.run("interleaved complete and pending transfers", data([ev("pending","requested","a"), *base]), 1,
        [summary("a",state="requested",missing=CHECKS),summary()],same_twice=True)
    p.run("same package different batch cannot inherit checks", data(base+seq(100,"another",checks=CHECKS[:2])), 1,
        [summary("another",state="completed",missing=CHECKS[2:]),summary()])
    p.run("same batch different package cannot inherit checks",data(base+seq(100,pkg="com.example.other",checks=CHECKS[:1])),1,
        [summary(),summary(pkg="com.example.other",state="completed",missing=CHECKS[1:])])
    p.run("case-sensitive package identities",data(base+[ev("pending","requested",pkg="com.example.Game")]),1,
        [summary(pkg="com.example.Game",state="requested",missing=CHECKS),summary()])
    p.run("distinct ID repeated evidence remains idempotent",data(base[:4]+[ev("extra","target_ownership")]+base[4:]),0,
        [summary()])

    # All malformed cases must be explicit invalid, never a partial success report.
    for raw,name in [(b"", "empty"),(b"null","top-level-null"),(b"[]","top-level-array"),
                    (b"{}", "missing-root-keys"),(b'{"schema_version":1,"events":[]}',"empty-events"),
                    (b'{"schema_version":1,"events":null}',"null-events"),
                    (b'{"schema_version":1,"events":{}}',"object-events"),
                    (b'{"schema_version":1,"events":[null]}',"null-event"),
                    (b'{"schema_version":1,"events":[[]]}',"array-event"),
                    (b'{"schema_version":"1","events":[]}',"string-version"),
                    (b'{"schema_version":true,"events":[]}',"boolean-version"),
                    (b'{"schema_version":1.0,"events":[]}',"decimal-version"),
                    (b'{"schema_version":2,"events":[]}',"unsupported-version"),
                    (b'{"schema_version":18446744073709551616,"events":[]}',"integer-overflow"),
                    (control+b" {}", "trailing-document"),(control[:-1]+b",}", "trailing-comma"),
                    (b"\xef\xbb\xbf"+control,"UTF8-BOM"),(control+b"\xff","invalid-UTF8"),
                    (control+b"\x00","trailing-NUL"),
                    (b"["*512+b"null"+b"]"*512,"deep-nesting")]:
        p.run("malformed "+name,raw,2)
    # Serde derive permits positional sequence input by default for some structs.
    # The documented v1 JSON schema requires objects, not arrays.
    p.run("positional root array with full valid lifecycle rejected",json.dumps([1,base]).encode(),2)
    p.run("positional event arrays with full valid lifecycle rejected",json.dumps(
        {"schema_version":1,"events":[[e[k] for k in EVENT_KEYS] for e in base]}).encode(),2)
    p.run("mixed positional array/object event rejected",json.dumps(
        {"schema_version":1,"events":[[base[0][k] for k in EVENT_KEYS],*base[1:]]}).encode(),2)
    # Externally tagged unit enum maps are legal for serde enum derive but
    # invalid according to this tool's JSON string-only kind schema.
    p.run("kind map for every event rejected",data([dict(e,kind={e["kind"]:None}) for e in base]),2)
    p.run("kind map requested rejected",data([dict(base[0],kind={"requested":None}),*base[1:]]),2)
    p.run("kind map legacy_orders rejected",data([*base[:-1],dict(base[-1],kind={"legacy_orders":None})]),2)
    for key in EVENT_KEYS:
        entry = copy.deepcopy(base[0]); entry.pop(key)
        p.run("missing event key "+key, data([entry,*base[1:]]), 2)
        for value in [None,True,17,[],{}]:
            entry = dict(base[0], **{key:value})
            p.run(f"wrong JSON type {key}={type(value).__name__}",data([entry,*base[1:]]),2)
    # Duplicate key tests reject both same and conflicting values at parsed key level,
    # including escaped aliases (JSON names compare after decoding).
    for key in EVENT_KEYS:
        token = json.dumps(key).encode()+b":"
        value = json.dumps(base[0][key]).encode()
        replacement = token+value+b","+token
        p.run("duplicate identical event field "+key, control.replace(token,replacement,1),2)
        replacement = token+b'"'+MARKER.encode()+b'",'+token
        p.run("duplicate conflicting event field "+key, control.replace(token,replacement,1),2,assert_generic=True)
    p.run("escaped duplicate event ID key",control.replace(b'"id":',b'"\\u0069d":"0","id":',1),2)
    p.run("escaped duplicate top-level schema version",control.replace(
        b'"schema_version":',b'"\\u0073chema_version":1,"schema_version":',1),2)
    p.run("duplicate identical root schema version",control.replace(b'"schema_version":',
        b'"schema_version":1,"schema_version":',1),2)
    p.run("duplicate conflicting root schema version",control.replace(b'"schema_version":',
        b'"schema_version":2,"schema_version":',1),2)
    p.run("duplicate root events",control.replace(b'"events":',b'"events":[],"events":',1),2)
    p.run("unknown root field suppresses value",control[:-1]+b',"unknown":"'+MARKER.encode()+b'"}',2,
        assert_generic=True)
    p.run("unknown event field suppresses value",data([dict(base[0],unknown=MARKER),*base[1:]]),2,
        assert_generic=True)
    p.run("unknown public update kind is not transfer evidence",data(base+[ev("new","public_update")]),2)
    p.run("unknown secret kind suppresses value",data([dict(base[0],kind=MARKER),*base[1:]]),2,
        assert_generic=True)
    p.run("unknown secret field name suppresses field name",data([dict(base[0],**{MARKER:"x"}),*base[1:]]),2,
        assert_generic=True)
    for key in ("id","batch_id","package"):
        for val,label in [("", "empty"),(" ","blank"),("\n", "newline"),("a\u0000b","NUL"),
                          ("a\u001bb","ESC"),("a\u202eb","bidi"),("å","non-ASCII"),("a/b","slash"),
                          ("a\\b","backslash"),(" a","leading space"),("a ","trailing space"),
                          ("."*129,"over-limit"),(MARKER+"\n","secret newline")]:
            p.run(f"invalid identifier {key} {label}",data([dict(base[0],**{key:val}),*base[1:]]),2,
                  assert_generic=("secret" in label))
    p.run("unpaired UTF16 surrogate denied",control.replace(b'"id":"0"',b'"id":"\\ud800"',1),2)
    p.run("unescaped control character denied",control.replace(b'"id":"0"',b'"id":"\x1b0"',1),2)
    p.run("Android package single segment denied",data([ev("p","requested",pkg="single")]),2)
    for pkg in ("com..example",".com.example","com.example.","com.1example","com.example-dash","com._example"):
        p.run("invalid Android package "+pkg, data([ev("p","requested",pkg=pkg)]), 2)
    p.run("ID length boundary 128",data([ev("i"*128,"requested")]),1,[summary(state="requested",missing=CHECKS)])
    p.run("ID length 129 denied",data([ev("i"*129,"requested")]),2)
    p.run("batch ID length boundary 128",data([ev("r","requested",batch="b"*128)]),1,
        [summary("b"*128,state="requested",missing=CHECKS)])
    p.run("batch ID length 129 denied",data([ev("r","requested",batch="b"*129)]),2)
    pkg255="a"*253+".b"
    pkg256="a"*254+".b"
    p.run("package length boundary 255",data([ev("r","requested",pkg=pkg255)]),1,
        [summary(pkg=pkg255,state="requested",missing=CHECKS)])
    p.run("package length 256 denied",data([ev("r","requested",pkg=pkg256)]),2)
    # Author declared 1 MiB and 10000 raw events. Independent test uses
    # duplicates only, avoiding a large output and distinguishing count of
    # raw events from deduplicated events.
    byte_limit=1024*1024
    p.run("byte limit exactly 1 MiB",control+b" "*(byte_limit-len(control)),0,[summary()])
    p.run("byte limit 1 MiB + 1",control+b" "*(byte_limit+1-len(control)),2)
    p.run("overlimit input with valid JSON prefix followed by padding",control+b" "*byte_limit,2)
    item=ev("x","requested","b","a.b")
    p.run("raw event limit exactly 10000 duplicates",data([item]*10000),1,
        [summary("b","a.b",state="requested",missing=CHECKS)])
    p.run("raw event limit 10001 duplicates rejected",data([item]*10001),2)
    p.run("sensitive invalid JSON filename not echoed",None,2,
        path=make_bad_path(p,MARKER+".json"),assert_generic=True)

    # Candidate documentation specifies direct symlink rejection.
    # A nonregular-file hang is never acceptable.
    regular = p.directory/"regular.json"
    regular.write_bytes(control)
    link = p.directory/"link.json"
    link.symlink_to(regular)
    p.run("regular symlink rejected",None,2,
          [summary()],path=link,same_twice=True)
    broken = p.directory/"dangling.json"
    broken.symlink_to(p.directory/"missing.json")
    p.run("dangling symlink rejected",None,2,path=broken)
    p.run("missing file rejected",None,2,path=p.directory/"no-such-input")
    p.run("directory rejected",None,2,path=p.directory)
    fifo = p.directory/"fifo.json"
    os.mkfifo(fifo)
    p.run("FIFO must not block waiting for writer",None,2,path=fifo,immutable=False)
    fifo_link = p.directory/"fifo-link.json"
    fifo_link.symlink_to(fifo)
    p.run("symlink-to-FIFO must not block waiting for writer",None,2,path=fifo_link,immutable=False)
    p.run("human output pending exit",data(base[:2]),1,human=True,same_twice=True)
    p.run("human output complete exit",control,0,human=True,same_twice=True)


def make_bad_path(p,name):
    path=p.directory/name
    path.write_bytes(MARKER.encode())
    return path


def main():
    if len(sys.argv) != 3:
        print("usage: probe.py BINARY OUTPUT_JSON",file=sys.stderr); return 2
    with tempfile.TemporaryDirectory(prefix="transfer-security-", dir=pathlib.Path(__file__).parent) as td:
        p=Prober(sys.argv[1],td)
        probes(p)
        return int(p.emit(sys.argv[2]))


if __name__=="__main__":
    raise SystemExit(main())

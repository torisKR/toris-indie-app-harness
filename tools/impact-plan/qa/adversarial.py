#!/usr/bin/env python3
"""Independent black-box audit for impact-plan v1. Synthetic inputs only.

Usage: python3 adversarial.py /path/to/impact-plan [--seed 240930] [--no-stress]
The reference engine is deliberately tuple-prefix based, not implementation code.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import stat
import subprocess
import tempfile
import time
from collections import Counter

C = "PRIVATE_DO_NOT_ECHO_3CB1"
BASE = {
    "schema_version": 1,
    "apps": [
        {"id": "atlas", "root": "apps/atlas", "watch": ["packages/ui", "dev/api"]},
        {"id": "bison", "root": "apps/bison", "watch": ["packages/ui", "packages/engine", "apps/atlas/shared"]},
        {"id": "cinder", "root": "games/native", "watch": ["packages/uikit", "packages/engine"]},
    ],
    "global_paths": ["ci", "pnpm-lock.yaml", ".github/workflows"],
}
FALLBACKS = {"global_path", "incomplete_diff", "unknown_path"}


def jbytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def fold(s):
    return s.translate(str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"))


def parts(s):
    return tuple(fold(s).split("/"))


def overlaps(a, b):
    a, b = parts(a), parts(b)
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def descriptor(cfg, records, complete):
    """Reference algorithm intentionally scans all watches and all paths."""
    selected = set()
    reasons = set()
    if not complete:
        reasons.add("incomplete_diff")
    for record in records:
        for path in record[1:]:
            global_hit = any(overlaps(path, g) for g in cfg["global_paths"])
            matches = set(
                x["id"] for x in cfg["apps"]
                if any(overlaps(path, d) for d in [x["root"], *x["watch"]])
            )
            selected |= matches
            if global_hit:
                reasons.add("global_path")
            if not matches and not global_hit:
                reasons.add("unknown_path")
    if reasons:
        selected = {x["id"] for x in cfg["apps"]}
    return {
        "schema_version": 1,
        "scope": "declared-path-impact-only",
        "executed": False,
        "complete_asserted": complete,
        "change_records": len(records),
        "selected_apps": sorted(selected),
        "fallback_reasons": sorted(reasons),
    }


def wire(records):
    return b"".join(s.encode("utf-8") + b"\0" for record in records for s in record)


def paired_object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate output key")
        result[k] = v
    return result


def fingerprint(path):
    s = path.lstat()
    if stat.S_ISREG(s.st_mode):
        return (s.st_ino, s.st_size, s.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
    return (s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns)


class Audit:
    def __init__(self, binary, directory):
        self.binary = str(binary.resolve())
        self.root = directory
        self.config_path = directory / "config.json"
        self.changes_path = directory / "changes.gitdiff"
        self.totals = Counter()
        self.failures = []
        self.calls = 0
        self.slow = []

    def run(self, cfg_path, diff_path, complete=True, *, as_json=True, timeout=10,
            extra=()):
        before = {p: fingerprint(p) for p in {cfg_path, diff_path} if p.exists() or p.is_symlink()}
        command = [self.binary, "plan", "--config", str(cfg_path), "--changes", str(diff_path)]
        if complete:
            command.append("--complete")
        if as_json:
            command.append("--json")
        command.extend(extra)
        start = time.monotonic()
        self.calls += 1
        p = subprocess.run(command, capture_output=True, timeout=timeout)
        elapsed = time.monotonic() - start
        after = {q: fingerprint(q) for q in before}
        if before != after:
            raise AssertionError("input bytes/mtime/identity were changed")
        if elapsed > 0.5:
            self.slow.append((elapsed, len(p.stdout)))
        return p, elapsed

    def record(self, name, category, callback):
        self.totals[(category, "total")] += 1
        try:
            callback()
        except (AssertionError, UnicodeDecodeError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired, OSError) as exc:
            self.failures.append((category, name, str(exc)))
            print(f"FAIL [{category}] {name}: {exc}", flush=True)
        else:
            self.totals[(category, "passed")] += 1

    def valid(self, name, cfg, records, complete=True, *, category="fixed_valid",
              raw_cfg=None, raw_diff=None, expected=None, repeat=False, timeout=10):
        def check():
            self.config_path.write_bytes(jbytes(cfg) if raw_cfg is None else raw_cfg)
            self.changes_path.write_bytes(wire(records) if raw_diff is None else raw_diff)
            want = descriptor(cfg, records, complete) if expected is None else expected
            p, elapsed = self.run(self.config_path, self.changes_path, complete, timeout=timeout)
            assert p.returncode == 0, f"wanted exit 0, got {p.returncode}; stderr={p.stderr[:260]!r}"
            assert len(p.stdout.splitlines()) == 1, f"wanted one output line, got {p.stdout[:260]!r}"
            result = json.loads(p.stdout, object_pairs_hook=paired_object)
            assert type(result) is dict, "result is not an object"
            assert type(result["schema_version"]) is int, "schema_version type"
            assert type(result["executed"]) is bool, "executed type"
            assert type(result["complete_asserted"]) is bool, "complete_asserted type"
            assert type(result["change_records"]) is int, "change_records type"
            assert type(result["selected_apps"]) is list and all(type(x) is str for x in result["selected_apps"])
            assert type(result["fallback_reasons"]) is list and set(result["fallback_reasons"]) <= FALLBACKS
            assert result == want, f"unexpected plan: got {result!r}, want {want!r}"[:1500]
            assert C.encode() not in p.stdout + p.stderr, "raw input canary leaked"
            if repeat:
                q, _ = self.run(self.config_path, self.changes_path, complete, timeout=timeout)
                assert (q.returncode, q.stdout, q.stderr) == (p.returncode, p.stdout, p.stderr), "non-deterministic response"
            if category == "stress":
                print(f"STRESS {name}: {elapsed:.3f}s, config={self.config_path.stat().st_size} B, diff={self.changes_path.stat().st_size} B", flush=True)
        self.record(name, category, check)

    def invalid(self, name, *, cfg=BASE, records=(), raw_cfg=None, raw_diff=None,
                complete=True, category="fixed_invalid", repeat=False):
        def check():
            self.config_path.write_bytes(jbytes(cfg) if raw_cfg is None else raw_cfg)
            self.changes_path.write_bytes(wire(records) if raw_diff is None else raw_diff)
            p, _ = self.run(self.config_path, self.changes_path, complete)
            assert p.returncode == 2, f"wanted exit 2, got {p.returncode}; stdout={p.stdout[:260]!r}; stderr={p.stderr[:260]!r}"
            assert p.stdout == b"", f"invalid input emitted stdout: {p.stdout[:260]!r}"
            assert C.encode() not in p.stdout + p.stderr, f"raw input canary leaked: {p.stderr[:260]!r}"
            if repeat:
                q, _ = self.run(self.config_path, self.changes_path, complete)
                assert (q.returncode, q.stdout, q.stderr) == (p.returncode, p.stdout, p.stderr), "non-deterministic rejection"
        self.record(name, category, check)

    def file_error(self, name, cfg_path, diff_path, *, timeout=3):
        def check():
            p, _ = self.run(cfg_path, diff_path, timeout=timeout)
            assert p.returncode == 2 and p.stdout == b"", f"unsafe/unavailable input accepted; exit={p.returncode}, stdout={p.stdout[:260]!r}, stderr={p.stderr[:260]!r}"
            assert C.encode() not in p.stderr, f"raw path leaked: {p.stderr[:260]!r}"
        self.record(name, "filesystem", check)

    def finish(self):
        print("\nAUDIT SUMMARY")
        for category in sorted({x[0] for x in self.totals}):
            print(f"{category}: {self.totals[(category, 'passed')]}/{self.totals[(category, 'total')]}")
        total = sum(x for (cat, counter), x in self.totals.items() if counter == "total")
        print(f"TOTAL: {total - len(self.failures)}/{total}; subprocess calls={self.calls}")
        if self.slow:
            print(f"Slowest observed call: {max(self.slow)[0]:.3f}s")
        if self.failures:
            print("FAILED CASES:")
            for failure in self.failures:
                print(" | ".join(failure))
        return int(bool(self.failures))


def cfg_modify(field, value):
    cfg = copy.deepcopy(BASE)
    cfg[field] = value
    return cfg


def app_modify(field, value):
    cfg = copy.deepcopy(BASE)
    cfg["apps"][0][field] = value
    return cfg


def test_fixed(a):
    cases = [
        ("known-root", [("M", "apps/atlas/src/main.ts")], True),
        ("root-exact", [("T", "apps/atlas")], True),
        ("ancestor-apps", [("T", "apps")], True),
        ("ancestor-games", [("D", "games")], True),
        ("case-alias", [("A", "APPS/aTlAs/Assets/파일 Name.png")], True),
        ("shared-root", [("M", "packages/ui/component.ts")], True),
        ("shared-prefix-disambiguated", [("M", "packages/uikit/asset")], True),
        ("shared-ancestor", [("D", "packages")], True),
        ("watch-overlapping-root", [("M", "apps/atlas/shared/script")], True),
        ("watch-overlapping-root-ancestor", [("D", "apps/atlas")], True),
        ("watch-separate", [("M", "dev/api/schema")], True),
        ("exact-watch", [("M", "packages/engine")], True),
        ("unknown-near-root", [("M", "apps/atlas2/source")], True),
        ("unknown-near-global", [("A", "ci2/workflow")], True),
        ("unknown-private", [("A", f"{C}/path")], True),
        ("global-exact", [("M", "pnpm-lock.yaml")], True),
        ("global-ancestor", [("D", ".github")], True),
        ("global-case", [("A", "CI/build")], True),
        ("global-plus-unknown", [("A", "ci/build"), ("M", "unknown/file")], True),
        ("global-plus-unknown-incomplete", [("A", "ci"), ("D", "unknown")], False),
        ("unknown-plus-global", [("D", "unknown"), ("A", "ci")], True),
        ("empty-asserted", [], True),
        ("empty-unasserted", [], False),
        ("selective-unasserted", [("M", "games/native/x")], False),
        ("rename-source-destination", [("R100", "apps/atlas/src/x", "games/native/x")], True),
        ("rename-source-unknown", [("R095", "apps/atlas/x", "unknown/x")], True),
        ("rename-destination-global", [("R50", "apps/atlas/x", "ci/x")], True),
        ("copy-source-destination", [("C1", "games/native/a", "apps/bison/b")], True),
        ("copy-unknown-source", [("C100", "unknown/a", "apps/bison/b")], True),
        ("copy-case-and-spaces", [("C000", "apps/atlas/한국어 asset.png", "APPS/ATLAS/asset copy.png")], True),
        ("rewrite-M000", [("M000", "apps/bison/x")], True),
        ("rewrite-M100", [("M100", "games/native/x")], True),
        ("mixed-duplicates", [("M", "apps/atlas/x"), ("A", "apps/atlas/x"), ("D", "apps/atlas/x")], True),
        ("later-global-reason", [("A", C), ("D", "packages/ui"), ("M", "ci/x")], False),
        ("late-unknown-reason", [("A", "ci"), ("A", "apps/bison"), ("A", C)], False),
        ("app-filename-with-spaces", [("M", "games/native/sound effects/opening.wav")], True),
        ("unicode-file-name", [("M", "apps/bison/한글.json"), ("M", "games/native/العربية 🌱.txt")], True),
        ("direct-diff-windows-device-filename", [("M", "games/native/NUL.txt")], True),
        ("direct-diff-trailing-dot-name", [("M", "games/native/static/file.")], True),
        ("direct-diff-nonportable-star", [("M", "games/native/test*name")], True),
    ]
    for i, (name, records, complete) in enumerate(cases):
        a.valid(name, BASE, records, complete, repeat=i % 5 == 0)

    # Multiple different declarations deliberately overlap allowed watch/global
    # paths; the planner must not erase a global reason simply because a watch hits.
    cfg = copy.deepcopy(BASE)
    cfg["global_paths"].append("packages/ui")
    a.valid("global-watch-overlap", cfg, [("A", "packages/ui/test")])
    cfg["apps"][0]["watch"].append("packages/ui/child")
    a.valid("nested-watch-not-duplicate", cfg, [("M", "packages/ui/child/file")])
    reordered = copy.deepcopy(BASE)
    reordered["apps"].reverse()
    for app in reordered["apps"]:
        app["watch"].reverse()
    reordered["global_paths"].reverse()
    a.valid("unsorted-declarations", reordered, [("R99", "apps/atlas/x", "games/native/y")], repeat=True)
    a.valid("disjoint-similar-root", {
        "schema_version": 1, "apps": [{"id": "z9", "root": "app", "watch": []},
                                      {"id": "a", "root": "app-next", "watch": []}],
        "global_paths": []}, [("A", "app-next/x")])
    # An already-visited shared ancestor must not terminate the scan of
    # further exact/ancestor declarations on a later path. Keep an independent
    # fourth app untouched so a spurious all-app fallback cannot hide omission.
    cache_cfg = {"schema_version":1,
                 "apps":[{"id":"first","root":"apps/first","watch":["shared"]},
                         {"id":"second","root":"apps/second","watch":["shared"]},
                         {"id":"third","root":"apps/third","watch":["shared/z"]},
                         {"id":"outside","root":"outside","watch":[]}],
                 "global_paths":[]}
    a.valid("visited-shared-key-plus-late-nested-watch", cache_cfg,
            [("M","shared/a"),("M","shared/z/f")], repeat=True)
    a.valid("visited-shared-key-plus-late-exact-watch", cache_cfg,
            [("M","shared/a"),("T","shared/z")], repeat=True)
    a.valid("visited-shared-key-plus-late-global-unknown", {
            **copy.deepcopy(cache_cfg), "global_paths":["zz-global"]},
            [("M","shared/a"),("M","shared/z/f"),("M","zz-global/x"),("M","zz-unknown/x")])
    nested_roots = {"schema_version":1,
        "apps":[{"id":"a","root":"apps/a","watch":[]},
                {"id":"b","root":"apps/a-b","watch":[]},
                {"id":"c","root":"apps/a/deep","watch":[]}],
        "global_paths":[]}
    a.invalid("nonadjacent-root-ancestor", cfg=nested_roots)

    bad_json = [
        ("root-positional", b'[1,[["atlas","apps/atlas",[]]],[]]'),
        ("app-positional", b'{"schema_version":1,"apps":[["atlas","apps/atlas",[]]],"global_paths":[]}'),
        ("top-null", b'null'), ("top-string", jbytes(C)), ("top-array-empty", b'[]'),
        ("array-apps-null", b'{"schema_version":1,"apps":[null],"global_paths":[]}'),
        ("schema-bool", jbytes(cfg_modify("schema_version", True))),
        ("schema-float", b'{"schema_version":1.0,"apps":[{"id":"atlas","root":"apps/atlas","watch":[]}],"global_paths":[]}'),
        ("schema-negative", jbytes(cfg_modify("schema_version", -1))),
        ("schema-zero", jbytes(cfg_modify("schema_version", 0))),
        ("schema-huge", b'{"schema_version":99999999999999999999999,"apps":[],"global_paths":[]}'),
        ("extra-root-key", jbytes(cfg_modify(C, "echo"))),
        ("extra-app-key", jbytes(app_modify(C, True))),
        ("duplicate-schema-version", b'{"schema_version":1,"schema_version":1,"apps":[],"global_paths":[]}'),
        ("duplicate-apps-valid", b'{"schema_version":1,"apps":[{"id":"atlas","root":"apps/atlas","watch":[]}],"apps":[{"id":"atlas","root":"apps/atlas","watch":[]}],"global_paths":[]}'),
        ("duplicate-apps-escaped", b'{"schema_version":1,"apps":[{"id":"atlas","root":"apps/atlas","watch":[]}],"\\u0061pps":[{"id":"atlas","root":"apps/atlas","watch":[]}],"global_paths":[]}'),
        ("duplicate-app-id-valid", b'{"schema_version":1,"apps":[{"id":"atlas","id":"atlas","root":"apps/atlas","watch":[]}],"global_paths":[]}'),
        ("duplicate-app-root-valid", b'{"schema_version":1,"apps":[{"id":"atlas","root":"apps/atlas","root":"apps/atlas","watch":[]}],"global_paths":[]}'),
        ("duplicate-app-watch-valid", b'{"schema_version":1,"apps":[{"id":"atlas","root":"apps/atlas","watch":[],"watch":[]}],"global_paths":[]}'),
        ("duplicate-global-valid", b'{"schema_version":1,"apps":[{"id":"atlas","root":"apps/atlas","watch":[]}],"global_paths":[],"global_paths":[]}'),
        ("missing-apps", jbytes({"schema_version": 1, "global_paths": []})),
        ("missing-global", jbytes({"schema_version": 1, "apps": BASE["apps"]})),
        ("missing-version", jbytes({"apps": BASE["apps"], "global_paths": []})),
        ("missing-watch", b'{"schema_version":1,"apps":[{"id":"atlas","root":"apps/atlas"}],"global_paths":[]}'),
        ("missing-app-root", b'{"schema_version":1,"apps":[{"id":"atlas","watch":[]}],"global_paths":[]}'),
        ("missing-app-id", b'{"schema_version":1,"apps":[{"root":"apps/atlas","watch":[]}],"global_paths":[]}'),
        ("trailing-object", jbytes(BASE) + b'{}'),
        ("trailing-comma", jbytes(BASE)[:-1] + b',}'),
        ("truncated", jbytes(BASE)[:-1]), ("empty-json", b''),
        ("invalid-json-utf8", b'{"' + bytes([255]) + b'":1}'),
        ("bom", b'\xef\xbb\xbf' + jbytes(BASE)),
        ("json-nul", jbytes(BASE) + b'\0'),
        ("unpaired-surrogate", b'{"schema_version":1,"apps":[{"id":"atlas","root":"apps/\\ud800","watch":[]}],"global_paths":[]}'),
    ]
    for i, (name, payload) in enumerate(bad_json):
        a.invalid(name, raw_cfg=payload, repeat=i % 7 == 0)

    for label, field, values in [
        ("root-value", "root", [None, False, 1, [], {}, "", "apps//atlas", "apps/.", "apps/..", "/apps/atlas", "apps/atlas/", "C:folder", "c:/folder", "a\\b", "foo/aux.txt", "a/COM1", "a/lpt9.bin", "a/NUL", "a/con", "a/prn", "a/b.", "a/b c", "a/*", "a/?", "a/한글", "a/\tbad", "a/\0bad", "a/" + C + "*"]),
        ("id-value", "id", [None, False, 1, [], {}, "", "1atlas", "A", "a-", "a_b", "a.b", "a/b", "a ", "가", "a" * 65, C]),
        ("watch-value", "watch", [None, {}, False, "[\"x\"]", ["safe", None], [1], [["safe"]], [""], ["x", "X"], ["a/../b"], [f"private/{C}*"]]),
    ]:
        for i, value in enumerate(values):
            a.invalid(f"{label}-{i}", cfg=app_modify(field, value))
    for i, value in enumerate([None, {}, False, "", [1], ["x", "X"], [["a"]], ["a/"], ["a/COM2.txt"], [C + "?"]]):
        a.invalid(f"global-value-{i}", cfg=cfg_modify("global_paths", value))
    for i, value in enumerate([None, {}, False, "", [], [None], [False]]):
        a.invalid(f"apps-value-{i}", cfg=cfg_modify("apps", value))
    cfg = copy.deepcopy(BASE)
    cfg["apps"][1]["id"] = cfg["apps"][0]["id"]
    a.invalid("duplicate-id", cfg=cfg)
    for root in ["apps/atlas", "APPS/ATLAS", "apps/atlas/inner", "APPS", "apps"]:
        cfg = copy.deepcopy(BASE)
        cfg["apps"][1]["root"] = root
        a.invalid("intersecting-root-" + root, cfg=cfg)

    valid_prefix = wire([("A", "ci"), ("A", C)])
    bad_diff = [
        ("no-final-nul", b"M\0apps/atlas/x"),
        ("only-status", b"M\0"), ("only-name", b"apps/atlas/x\0"),
        ("extra-empty", b"M\0apps/atlas/x\0\0"),
        ("sole-empty", b"\0"), ("double-leading-nul", b"\0\0M\0apps/atlas/x\0"),
        ("name-empty", b"A\0\0"), ("rename-source-only", b"R100\0apps/atlas/x\0"),
        ("rename-dest-empty", b"R100\0apps/atlas/x\0\0"),
        ("copy-dest-empty", b"C1\0apps/atlas/x\0\0"),
        ("copy-no-final-nul", b"C100\0a\0b"),
        ("old-quoted-format", b"M\tapps/atlas/x\n"),
        ("status-extra-tab", b"M\t\0apps/atlas/x\0"), ("status-space", b" M\0apps/atlas/x\0"),
        ("unknown-after-fallback", valid_prefix + b"U\0apps/atlas/x\0"),
        ("truncated-after-fallback", valid_prefix + b"R100\0apps/atlas/x\0"),
        ("incomplete-invalid-status", valid_prefix + b"M101\0a\0"),
        ("invalid-status-utf8", b"\xff\0apps/atlas/x\0"),
        ("invalid-name-utf8", b"M\0apps/atlas/\xff\0"),
        ("invalid-name-truncated-utf8", b"M\0apps/atlas/\xe3\0"),
        ("invalid-name-overlong-utf8", b"M\0apps/atlas/\xc0\xaf\0"),
        ("invalid-name-surrogate-utf8", b"M\0apps/atlas/\xed\xa0\x80\0"),
        ("rename-invalid-second-utf8", b"R100\0apps/atlas/x\0apps/bison/\xff\0"),
        ("unknown-status-canary", C.encode() + b"\0apps/atlas/x\0"),
    ]
    for i, (name, payload) in enumerate(bad_diff):
        a.invalid(name, raw_diff=payload, complete=i % 2 == 0, repeat=i % 7 == 0)
    for status in ["A0", "D100", "T1", "M-1", "M101", "M0000", "M+1", "M1.0", "M１", "R", "R101", "R+1", "R0000", "C", "C-1", "C101", "C0000", "U", "X", "B", "Z", "a", "r100", "MM", "R100 C", "A\n"]:
        paths = ["apps/atlas/x", "apps/bison/x"] if status.startswith(("R", "C")) else ["apps/atlas/x"]
        a.invalid("status-" + repr(status), records=[(status, *paths)])
    for i, path in enumerate(["", "/", "/apps/atlas", "C:x", "D:/x", "apps//atlas/x", "apps/atlas/", "apps/atlas/.", "apps/atlas/..", "./apps/atlas", "../apps/atlas", "apps/atlas/../x", "apps/atlas\\x", "apps/atlas/line\nname", "apps/atlas/tab\tname", "apps/atlas/\rname", "apps/atlas/\x1bname", "apps/atlas/\x7fname", "apps/atlas/\u0085name", "apps/atlas/\u009fname", C+"\x01"]):
        a.invalid(f"invalid-diff-path-{i}", records=[("M", path)])
        if i % 4 == 0:
            a.invalid(f"invalid-rename-destination-{i}", records=[("R100", "apps/atlas/x", path)])
            a.invalid(f"invalid-rename-source-{i}", records=[("R100", path, "apps/atlas/x")])


def test_limits(a, stress):
    # Exact byte ceilings are meaningful even with valid trailing whitespace.
    cfg_raw = jbytes(BASE)
    raw_cfg_max = cfg_raw + b" " * ((1 << 20) - len(cfg_raw))
    a.valid("config-byte-max", BASE, [], raw_cfg=raw_cfg_max, category="limits")
    a.invalid("config-byte-over", raw_cfg=raw_cfg_max + b" ", category="limits")

    # No filesystem component lengths are assumed: these are just logical paths.
    name4096 = "/".join(["a" * 127] * 31 + ["a" * 128])
    assert len(name4096.encode()) == 4096
    cfg = copy.deepcopy(BASE)
    cfg["apps"][0]["root"] = name4096
    # check equality rather than append or exceed path max
    a.valid("config-path-exact-4096", cfg, [("D", name4096)], category="limits")
    cfg["apps"][0]["root"] += "a"
    a.invalid("config-path-over-4096", cfg=cfg, category="limits")
    path = "apps/atlas/" + "x" * (4096 - len("apps/atlas/"))
    a.valid("diff-path-exact-4096", BASE, [("M", path)], category="limits")
    a.invalid("diff-path-over-4096", records=[("M", path+"x")], category="limits")
    # Byte versus Unicode codepoint length
    path = "apps/atlas/" + "한" * 1361 + "xx"
    assert len(path.encode()) == 4096
    a.valid("diff-utf8-byte-exact", BASE, [("M", path)], category="limits")
    a.invalid("diff-utf8-byte-over", records=[("M", path+"한")], category="limits")
    root = "/".join(["r"] * 128)
    cfg = copy.deepcopy(BASE)
    cfg["apps"][0]["root"] = root
    a.valid("config-depth-128", cfg, [("T", root)], category="limits")
    cfg["apps"][0]["root"] += "/r"
    a.invalid("config-depth-129", cfg=cfg, category="limits")
    path = "apps/atlas/" + "/".join(["x"]*126)
    a.valid("diff-depth-128", BASE, [("M", path)], category="limits")
    a.invalid("diff-depth-129", records=[("M", path+"/x")], category="limits")
    cfg = app_modify("id", "a" + "9"*63)
    a.valid("id-length-64", cfg, [("M", "apps/atlas")], category="limits")
    cfg = app_modify("watch", [f"w/z{x}" for x in range(128)])
    a.valid("watch-count-128", cfg, [("M", "w/z127/x")], category="limits")
    cfg["apps"][0]["watch"].append("w/z128")
    a.invalid("watch-count-129", cfg=cfg, category="limits")
    cfg = cfg_modify("global_paths", [f"g/z{x}" for x in range(128)])
    a.valid("global-count-128", cfg, [("A", "g/z127/x")], category="limits")
    cfg["global_paths"].append("g/z128")
    a.invalid("global-count-129", cfg=cfg, category="limits")
    cfg = {"schema_version": 1, "apps": [{"id": f"app{x}", "root": f"apps/a{x}", "watch": []} for x in range(1000)],
           "global_paths": []}
    a.valid("app-count-1000", cfg, [("M", "apps/a999/f")], category="limits")
    cfg["apps"].append({"id": "app1000", "root": "apps/a1000", "watch": []})
    a.invalid("app-count-1001", cfg=cfg, category="limits")

    records = [("M", "apps/atlas/x")] * 10000
    a.valid("record-count-10000", BASE, records, category="limits")
    a.invalid("record-count-10001", records=records+[("M", "ci/x")], category="limits")
    records = [("R100", "apps/atlas/x", "apps/bison/x")] * 10000
    want = {"schema_version":1, "scope":"declared-path-impact-only", "executed":False,
            "complete_asserted":True, "change_records":10000,
            "selected_apps":["atlas","bison"], "fallback_reasons":[]}
    a.valid("diff-path-field-max-20000", BASE, records, expected=want, category="limits")
    a.invalid("diff-path-count-over-20000", records=records+[("R100", "apps/atlas/x", "apps/bison/x")], category="limits")
    path4093 = "apps/atlas/" + "x" * (4093 - len("apps/atlas/"))
    records = [("M", path4093)]*1024
    payload = wire(records)
    assert len(payload) == (4 << 20)
    a.valid("diff-byte-max", BASE, records, raw_diff=payload, category="limits", timeout=30)
    a.invalid("diff-byte-over", raw_diff=payload+wire([("M", "apps/atlas/z")]), category="limits")

    cfg = {"schema_version":1, "apps":[{"id":f"app{x:04d}", "root":f"apps/a{x:04d}",
             "watch":[f"shared/common-prefix/{'x'*36}/owner{x:04d}/w{y}" for y in range(9)]} for x in range(1000)],
           "global_paths":[]}
    assert sum(1 + len(a["watch"]) for a in cfg["apps"]) == 10000
    a.valid("declarations-count-10000", cfg, [("M", "apps/a0999/x")], category="limits")
    over = copy.deepcopy(cfg)
    over["global_paths"].append("ci")
    a.invalid("declarations-count-over-10000", cfg=over, category="limits")
    if stress:
        # Long common prefixes, late exact hit: no unknown/global short-circuit.
        records = [("M", f"shared/common-prefix/{'x'*36}/owner{i%1000:04d}/w{i%9}/file") for i in range(10000)]
        want = {"schema_version":1,"scope":"declared-path-impact-only","executed":False,
                "complete_asserted":True,"change_records":10000,
                "selected_apps":sorted(x["id"] for x in cfg["apps"]),"fallback_reasons":[]}
        a.valid("max-declarations-and-records", cfg, records, expected=want, category="stress", timeout=120)
        # Every path unknown, late malformed field must still reject here (small
        # record count to isolate correctness elsewhere, max cost tested above).
        records = [("R100", f"shared/common-prefix/{'x'*36}/unknown{i}", "unknown/path") for i in range(10000)]
        want["fallback_reasons"] = ["unknown_path"]
        a.valid("max-rename-unknown-paths", cfg, records, expected=want, category="stress", timeout=120)
        # Deliberately select almost every app repeatedly through overlapping
        # exact ancestors (999 of 1000; never reaches the all-selected shortcut).
        # This exposes repeated app-ID union costs that path cardinality alone hides.
        watched = ["/".join(["shared"] + [f"p{j}" for j in range(i)]) for i in range(9)]
        overlap_cfg = {"schema_version":1,
            "apps":[{"id":f"app-{i:04d}-" + "x"*55, "root":f"apps/a{i:04d}",
                     "watch": watched if i < 999 else []} for i in range(1000)],
            "global_paths":[]}
        overlap_records = [("R100", watched[-1]+f"/old{i}", watched[-1]+f"/new{i}")
                           for i in range(10000)]
        overlap_want = {"schema_version":1,"scope":"declared-path-impact-only",
                        "executed":False,"complete_asserted":True,"change_records":10000,
                        "selected_apps":sorted(x["id"] for x in overlap_cfg["apps"][:-1]),
                        "fallback_reasons":[]}
        a.valid("max-overlapping-watch-union-nearly-all-apps", overlap_cfg,
                overlap_records, expected=overlap_want, category="stress", timeout=120)
        # Deep common prefix and many distinct declarations force repeated
        # BTree string comparisons rather than simple shared-key lookups.
        deep = "/".join(["abcdefg"]*110)
        deep_cfg = {"schema_version":1,"apps":[{"id":f"a{i:04d}",
            "root":f"apps/a{i:04d}","watch":[deep+f"/w{i:04d}"]} for i in range(500)],
            "global_paths":[]}
        deep_records = [("R100",deep+f"/w{i%499:04d}/old{i}",deep+f"/w{i%499:04d}/new{i}")
                        for i in range(2000)]
        assert len(jbytes(deep_cfg)) <= (1 << 20) and len(wire(deep_records)) <= (4 << 20)
        deep_want = {"schema_version":1,"scope":"declared-path-impact-only",
                    "executed":False,"complete_asserted":True,"change_records":2000,
                    "selected_apps":sorted(x["id"] for x in deep_cfg["apps"][:-1]),
                    "fallback_reasons":[]}
        a.valid("deep-common-prefix-many-distinct-watches", deep_cfg, deep_records,
                expected=deep_want, category="stress", timeout=120)


def test_file_surface(a):
    a.config_path.write_bytes(jbytes(BASE))
    a.changes_path.write_bytes(wire([("M", "apps/atlas/x")]))
    link_config = a.root / (C + "_config_link")
    link_config.symlink_to(a.config_path)
    link_diff = a.root / (C + "_changes_link")
    link_diff.symlink_to(a.changes_path)
    broken = a.root / (C + "_broken")
    broken.symlink_to(a.root / "missing-target")
    directory = a.root / (C + "_folder")
    directory.mkdir()
    fifo = a.root / (C + "_fifo")
    os.mkfifo(fifo)
    for label, path in [("symlink-config", link_config), ("broken-config", broken),
                        ("directory-config", directory), ("fifo-config", fifo),
                        ("missing-config", a.root/(C+"_missing")), ("device-config", Path("/dev/null"))]:
        a.file_error(label, path, a.changes_path)
    for label, path in [("symlink-diff", link_diff), ("broken-diff", broken),
                        ("directory-diff", directory), ("fifo-diff", fifo),
                        ("missing-diff", a.root/(C+"_missing")), ("device-diff", Path("/dev/null"))]:
        a.file_error(label, a.config_path, path)
    def text_check():
        a.changes_path.write_bytes(wire([("M", C + "/outside")]))
        p, _ = a.run(a.config_path, a.changes_path, as_json=False)
        assert p.returncode == 0
        assert C.encode() not in p.stdout + p.stderr
        for app in BASE["apps"]:
            assert app["id"].encode() in p.stdout, f"missing selected app {app['id']!r}"
    a.record("text-mode-no-path-echo", "filesystem", text_check)


def random_config(rng):
    n = rng.randint(1, 11)
    apps = []
    for i in range(n):
        pool = ["shared/p" + str(j) for j in range(8)] + ["apps/a" + str(j) + "/nested" for j in range(n)]
        watch = rng.sample(pool, rng.randint(0, min(7,len(pool))))
        apps.append({"id":f"app-{i}", "root":f"apps/a{i}", "watch":watch})
    rng.shuffle(apps)
    global_pool = [".github/workflows", "lock", "shared/p0", "all/tooling", "apps/a0/nested"]
    return {"schema_version":1,"apps":apps,"global_paths":rng.sample(global_pool, rng.randint(0,len(global_pool)))}


def random_path(rng, cfg):
    decl = [p for app in cfg["apps"] for p in [app["root"], *app["watch"]]] + cfg["global_paths"]
    choice = rng.randrange(9)
    p = rng.choice(decl)
    if choice == 0:
        p = p + "/file"
    elif choice == 1:
        p = p.split("/")[0]
    elif choice == 2:
        p = p + "x/leaf"
    elif choice == 3:
        p = "unknown/" + str(rng.randrange(1000))
    elif choice == 4:
        p = fold(p).upper()
    elif choice == 5:
        p += "/사용자 자료 🌱"
    elif choice == 6:
        p += "/file."
    elif choice == 7:
        p = p + "/x/y"
    return p


def random_records(rng, cfg):
    records = []
    for i in range(rng.randrange(0, 21)):
        status = rng.choice(["A", "D", "M", "T", "M0", "M050", "M100", "R99", "R0", "R100", "C001", "C099"])
        record = (status, random_path(rng,cfg))
        if status.startswith(("R", "C")):
            record += (random_path(rng,cfg),)
        records.append(record)
    return records


def test_seeded(a, seed):
    rng = random.Random(seed)
    for i in range(360):
        cfg = random_config(rng)
        records = random_records(rng, cfg)
        a.valid(f"seed-valid-{i}", cfg, records, rng.choice([True,True,False]),
                category="seed_valid", repeat=i%40==0)
    for i in range(160):
        cfg = random_config(rng)
        records = random_records(rng,cfg)
        mode = i % 8
        if mode == 0:
            # Global/unknown fallback already found, yet remaining input malformed.
            payload = wire(records) + wire([("M", C)]) + b"R100\0apps/a0/f\0"
            a.invalid(f"seed-invalid-{i}", cfg=cfg, raw_diff=payload, complete=bool(i%3),
                      category="seed_invalid")
        elif mode == 1:
            cfg["apps"][0]["root"] += "/.."
            a.invalid(f"seed-invalid-{i}", cfg=cfg, records=records, category="seed_invalid")
        elif mode == 2:
            cfg["apps"][0]["watch"].extend([C, C.lower()])
            a.invalid(f"seed-invalid-{i}", cfg=cfg, records=records, category="seed_invalid")
        elif mode == 3:
            cfg["global_paths"].extend([C, C.lower()])
            a.invalid(f"seed-invalid-{i}", cfg=cfg, records=records, category="seed_invalid")
        elif mode == 4:
            payload = wire(records) + b"\xff\0" + C.encode() + b"\0"
            a.invalid(f"seed-invalid-{i}", cfg=cfg, raw_diff=payload, category="seed_invalid")
        elif mode == 5:
            payload = wire(records) + wire([("R100", "apps/a0/f", "/absolute")])
            a.invalid(f"seed-invalid-{i}", cfg=cfg, raw_diff=payload, category="seed_invalid")
        elif mode == 6:
            payload = jbytes(cfg)[:-1] + b',"schema_version":1}'
            a.invalid(f"seed-invalid-{i}", raw_cfg=payload, records=records, category="seed_invalid")
        else:
            # Struct positional coercion attempt with otherwise valid fields
            cfg["apps"][0] = [cfg["apps"][0][x] for x in ["id", "root", "watch"]]
            a.invalid(f"seed-invalid-{i}", cfg=cfg, records=records, category="seed_invalid")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("--seed", type=int, default=240930)
    p.add_argument("--no-stress", action="store_true")
    args = p.parse_args()
    if not args.binary.is_file():
        p.error("binary must exist")
    with tempfile.TemporaryDirectory(prefix="impact-security-") as d:
        a = Audit(args.binary, Path(d))
        test_fixed(a)
        test_limits(a, not args.no_stress)
        test_file_surface(a)
        test_seeded(a, args.seed)
        return a.finish()


if __name__ == "__main__":
    raise SystemExit(main())

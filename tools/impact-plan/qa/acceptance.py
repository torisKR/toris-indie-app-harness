#!/usr/bin/env python3
"""Independent impact-plan acceptance suite. Standard-library only, synthetic inputs."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
MASK = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
SENTINEL = "SECRET_SENTINEL_9746"
BASE = {
    "schema_version": 1,
    # Intentionally unsorted; expected output sorted.
    "apps": [
        {"id": "omega", "root": "apps/omega", "watch": ["shared/other", "common/api"]},
        {"id": "alpha", "root": "apps/alpha", "watch": ["shared/math", "common/api"]},
        {"id": "alpha-kit", "root": "apps/alphakit", "watch": ["shared/math"]},
        {"id": "garden", "root": "games/garden", "watch": ["apps/alpha/assets"]},
    ],
    "global_paths": ["package-lock.json", ".github/workflows", "toolchains"],
}
SEED = 0x55AC7
CASE_COUNT = 600


def encoded(config):
    return json.dumps(config, ensure_ascii=False, separators=(",", ":")).encode()


def fold(path):
    return tuple(part.translate(MASK) for part in path.split("/"))


def intersects(path, declared):
    """Component-wise symmetric ancestry; deliberately not a string-prefix check."""
    p, d = fold(path), fold(declared)
    shorter, longer = (p, d) if len(p) <= len(d) else (d, p)
    return shorter == longer[:len(shorter)]


def expected(config, records, complete):
    all_apps = {a["id"] for a in config["apps"]}
    affected = set()
    fallback = set() if complete else {"incomplete_diff"}
    for status, *paths in records:
        for path in paths:
            if any(intersects(path, q) for q in config["global_paths"]):
                fallback.add("global_path")
                continue
            owners = {
                a["id"] for a in config["apps"]
                if any(intersects(path, q) for q in [a["root"], *a["watch"]])
            }
            if owners:
                affected |= owners
            else:
                fallback.add("unknown_path")
    if fallback:
        affected = all_apps
    return {
        "schema_version": 1,
        "scope": "declared-path-impact-only",
        "executed": False,
        "complete_asserted": complete,
        "change_records": len(records),
        "selected_apps": sorted(affected),
        "fallback_reasons": sorted(fallback),
    }


def diff_bytes(records):
    return b"".join(
        b"".join(s.encode("utf-8") + b"\0" for s in row) for row in records
    )


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(path):
    path = Path(path)
    st = path.stat()
    return (st.st_size, st.st_mtime_ns, sha(path))


class Harness:
    def __init__(self, binary, scratch):
        self.bin = Path(binary).resolve()
        self.scratch = Path(scratch)
        self.config = self.scratch / "config.json"
        self.changes = self.scratch / "changes.z"
        self.passed = {}
        self.failed = []
        self.calls = 0

    def run(self, config, changes, complete=True, json_mode=True, extra=()):
        args = [str(self.bin), "plan", "--config", str(config), "--changes", str(changes)]
        if complete:
            args.append("--complete")
        if json_mode:
            args.append("--json")
        args.extend(extra)
        self.calls += 1
        try:
            p = subprocess.run(args, capture_output=True, timeout=20, check=False)
        except subprocess.TimeoutExpired as e:
            raise AssertionError("command timed out (possible blocking input)") from e
        return (p.returncode, p.stdout, p.stderr)

    def check_result(self, name, result, want):
        rc, out, err = result
        if want is None:
            assert rc == 2, f"invalid input returned {rc}, out={out[:300]!r} err={err[:300]!r}"
            assert out == b"", f"invalid input produced stdout: {out[:300]!r}"
            assert SENTINEL.encode() not in err, "diagnostic leaked tainted input"
        else:
            assert rc == 0, f"valid input returned {rc}, err={err[:300]!r}"
            assert len(out.splitlines()) == 1, f"not a single JSON line: {out[:300]!r}"
            # Avoid Python's bool == int equality accidentally accepting wrong JSON types.
            actual = json.loads(out)
            assert type(actual) is dict
            assert set(actual) == set(want), f"wrong keys: {sorted(actual)}"
            for k, v in want.items():
                assert type(actual[k]) is type(v), f"{k}: wrong type {type(actual[k])}"
                assert actual[k] == v, f"{k}: actual={actual[k]!r}, expected={v!r}"
            assert not err, f"unexpected valid stderr: {err[:300]!r}"
        assert SENTINEL.encode() not in out, "output leaked tainted input"

    def case(self, name, config, changes, want, complete=True, group="fixed"):
        try:
            self.config.write_bytes(config if isinstance(config, bytes) else encoded(config))
            self.changes.write_bytes(changes)
            before = snapshot(self.config), snapshot(self.changes)
            first = self.run(self.config, self.changes, complete)
            second = self.run(self.config, self.changes, complete)
            assert first == second, "non-deterministic rc/stdout/stderr"
            self.check_result(name, first, want)
            assert (snapshot(self.config), snapshot(self.changes)) == before, "input mutated"
        except Exception as e:
            self.failed.append((group, name, str(e)))
            print(f"FAIL [{group}] {name}: {e}", flush=True)
        else:
            self.passed[group] = self.passed.get(group, 0) + 1

    def valid(self, name, records, complete=True, config=None, group="fixed"):
        config = BASE if config is None else config
        self.case(name, config, diff_bytes(records), expected(config, records, complete), complete, group)

    def invalid(self, name, config=BASE, changes=b"", complete=True, group="negative"):
        self.case(name, config, changes, None, complete=complete, group=group)

    def custom(self, name, callback, group="cli-file"):
        try:
            callback()
        except Exception as e:
            self.failed.append((group, name, str(e)))
            print(f"FAIL [{group}] {name}: {e}", flush=True)
        else:
            self.passed[group] = self.passed.get(group, 0) + 1


def fixed(h):
    rows = [
        ("empty-complete", [], True),
        ("empty-incomplete", [], False),
        ("root-exact", [("D", "apps/alpha")], True),
        ("root-child", [("M", "apps/alpha/src/a.ts")], True),
        ("root-child-incomplete", [("M", "apps/alpha/src/a.ts")], False),
        ("component-prefix-not-string", [("A", "apps/alphakit/new")], True),
        ("unrecognized-prefix-falls-all", [("A", "apps/alpha-new/src")], True),
        ("case-insensitive", [("M", "APPS/aLpHa/src/A.ts")], True),
        ("ancestor", [("T", "apps")], True),
        ("ancestor-watch", [("D", "shared")], True),
        ("ancestor-global", [("A", ".github")], True),
        ("watch-exact", [("T", "shared/math")], True),
        ("watch-multi-app", [("M", "shared/math/src/lib.rs")], True),
        ("watch-other-app-root", [("M", "apps/alpha/assets/walk.png")], True),
        ("watch-root-ancestor", [("T", "apps/alpha")], True),
        ("watch-near-miss", [("M", "shared/mathx")], True),
        ("global-exact", [("M", "package-lock.json")], True),
        ("global-config-change", [("M", "impact-config.json")], True),
        ("global-case-child", [("M", "TOOLCHAINS/bin/x")], True),
        ("global-and-known", [("M", ".github/workflows/build.yml"), ("M", "apps/alpha/a")], True),
        ("global-and-unknown", [("M", "package-lock.json"), ("M", "README.md")], True),
        ("all-fallback-reasons", [("M", "package-lock.json"), ("M", "README.md")], False),
        ("unknown-input-taint-not-leaked", [("M", SENTINEL)], True),
        ("unicode-space", [("A", "games/garden/한국어 파일 이름.png")], True),
        ("bracket-literal", [("A", "apps/omega/assets/[x].png")], True),
        ("nonportable-diff-path-colon", [("A", "apps/alpha/file:alt")], True),
        ("nonportable-diff-path-device-name", [("A", "apps/alpha/CON.txt")], True),
        ("nonportable-diff-path-trailing-dot", [("A", "apps/alpha/file.")], True),
        ("nonportable-diff-path-space-prefix", [("A", "apps/alpha/ file")], True),
        ("casefold-only-ascii", [("M", "apps/alphakİt/x")], True),
        ("rename-between-apps", [("R100", "apps/alpha/a", "apps/omega/b")], True),
        ("rename-between-apps-reverse", [("R100", "apps/omega/b", "apps/alpha/a")], True),
        ("rename-old-unknown", [("R095", "plugins/old", "apps/alpha/a")], True),
        ("rename-new-unknown", [("R0", "apps/alpha/a", "misc/a")], True),
        ("copy-both", [("C100", "shared/math/a", "apps/omega/b")], True),
        ("copy-global", [("C001", "games/garden/a", "toolchains/a")], True),
        ("scored-modification", [("M090", "apps/omega/a")], True),
        ("zero-modification-score", [("M0", "apps/omega/a")], True),
        ("full-modification-score", [("M100", "apps/omega/a")], True),
        ("all-single-statuses", [("A", "apps/alpha/a"), ("D", "apps/alpha/b"), ("T", "apps/alpha/c"), ("M", "apps/alpha/d")], True),
        ("dedup-repeated-record", [("M", "apps/alpha/a")] * 3, True),
        ("multiple-fallback-no-duplicate-app", [("M", "README"), ("A", "other"), ("M", ".github/workflows/a"), ("M", "package-lock.json")], True),
        ("all-apps-then-unknown", [("M", "apps"), ("M", "games"), ("M", "zz-unknown")], True),
        ("all-apps-then-global", [("M", "apps"), ("M", "games"), ("M", "toolchains")], True),
        ("unknown-relative-path-not-opened", [("M", "nonexistent/foo")], True),
        ("watched-root-overlap", [("M", "common/api/client")], True),
    ]
    for name, records, complete in rows:
        h.valid(name, records, complete)
    overlap = copy.deepcopy(BASE)
    overlap["global_paths"].append("apps/alpha/assets")
    own_config = copy.deepcopy(BASE)
    own_config["global_paths"].append("impact-config.json")
    h.valid("declared-global-config-change", [("M", "impact-config.json")], config=own_config)
    h.valid("global-overlap-app-watch", [("M", "apps/alpha/assets/foo")], config=overlap)
    h.valid("global-overlap-ancestor", [("D", "apps")], config=overlap)
    nested = copy.deepcopy(BASE)
    nested["apps"][0]["watch"].append("shared/math/deep")
    # Repeated parent key selection must not prevent unseen descendant key owners.
    h.valid("cache-shared-ancestor-then-deep-owner", [
        ("M","shared/math/a"), ("M","shared/math/b"), ("M","shared/math/deep/x")
    ], config=nested)
    h.valid("cache-deep-owner-then-new-ancestor-watch", [
        ("M","shared/math/deep/x"), ("M","shared/math/z"), ("D","shared")
    ], config=nested)
    h.valid("cache-exact-ancestor-and-descendants", [
        ("T","shared/math"), ("M","shared/math/a"), ("M","shared/other/z")
    ], config=nested)
    min_config = {"schema_version": 1, "apps": [{"id": "a", "root": "r", "watch": []}], "global_paths": []}
    h.valid("minimal-config", [("M", "r/x")], config=min_config)
    h.valid("minimal-empty-complete", [], config=min_config)


def negatives(h):
    app = BASE["apps"][0]
    for label, raw in [
        ("empty", b""), ("whitespace", b" \n\t"), ("bad-utf8", b"\xff"),
        ("root-array", encoded([1, BASE["apps"], BASE["global_paths"]])),
        ("root-string", b'"x"'), ("root-null", b"null"), ("root-number", b"1"),
        ("trailing-json", encoded(BASE) + b" {}"),
        ("duplicate-top-version", encoded(BASE).replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1')),
        ("duplicate-top-apps", encoded(BASE)[:-1] + b',"apps":[]}'),
        ("duplicate-top-global", encoded(BASE)[:-1] + b',"global_paths":[]}'),
        ("duplicate-app-id", encoded(BASE).replace(b'"id":"omega"', b'"id":"omega","id":"omega"')),
        ("duplicate-app-root", encoded(BASE).replace(b'"root":"apps/omega"', b'"root":"apps/omega","root":"apps/omega"')),
        ("duplicate-app-watch", encoded(BASE).replace(b'"watch":["shared/other","common/api"]', b'"watch":[],"watch":["shared/other","common/api"]')),
        ("escaped-duplicate-top-key", encoded(BASE)[:-1] + b',"schema_versi\\u006fn":1}'),
        ("escaped-duplicate-app-key", encoded(BASE).replace(b'"id":"omega"', b'"id":"omega","i\\u0064":"omega"')),
        ("unknown-top-taint", encoded(BASE)[:-1] + f',"{SENTINEL}":1}}'.encode()),
        ("unknown-app-taint", encoded(BASE).replace(b'"id":"omega"', f'"id":"omega","{SENTINEL}":0'.encode())),
        ("app-array", encoded({**BASE, "apps": [[app["id"], app["root"], app["watch"]]]})),
        ("app-null", encoded({**BASE, "apps": [None]})),
        ("app-string", encoded({**BASE, "apps": ["x"]})),
        ("mixed-app-array", encoded({**BASE, "apps": [app, ["q", "q", []]]})),
    ]:
        h.invalid("config-" + label, config=raw)
    for key in BASE:
        cfg = copy.deepcopy(BASE)
        del cfg[key]
        h.invalid("config-missing-top-" + key, config=cfg)
    for key in app:
        cfg = copy.deepcopy(BASE)
        del cfg["apps"][0][key]
        h.invalid("config-missing-app-" + key, config=cfg)
    for bad in [0, 2, True, "1", 1.0, None, -1, 2**64]:
        cfg = {**BASE, "schema_version": bad}
        h.invalid("config-version-" + repr(bad), config=cfg)
    for key, vals in [
        ("apps", [[], {}, "x", None, True]),
        ("global_paths", [None, {}, "x", [1], [None], [""]]),
    ]:
        for i, bad in enumerate(vals):
            h.invalid(f"config-{key}-type-{i}", config={**BASE, key: bad})
    for key, vals in [
        ("id", [None, 1, True, "", "3app", "Alpha", "alpha_", "alpha-", "a"*65, "한국어", SENTINEL]),
        ("root", [None, 1, [], "", ".", "..", "/a", "a/", "a//b", "a/./b", "a/../b", "a/b.", "a/ space", "a\\b", "C:/x", "C:x", "a/b:*", "a/[x]", "a/한국어", "a/nul", "a/CON.txt", "a/lpt9.x", "a/AUX", "a/com1", "a/" + "z"*4095, "/".join(["a"]*129)]),
        ("watch", [None, "shared/a", {}, [True], [None], [12], ["/a"], ["a/?"], ["a/COM2.txt"], ["a", "A"], ["/".join(["a"]*129)]]),
    ]:
        for i, bad in enumerate(vals):
            cfg = copy.deepcopy(BASE)
            cfg["apps"][0][key] = bad
            h.invalid(f"config-app-{key}-{i}", config=cfg)
    for i, paths in enumerate([
        ["code", "Code"], ["/root"], ["a/../b"], ["a\\b"], ["a/con.log"], ["xyz/abc."], ["x/*"], ["/".join(["x"]*129)],
    ]):
        h.invalid(f"config-global-invalid-{i}", config={**BASE, "global_paths": paths})
    for name, field, value in [
        ("duplicate-id", "id", "alpha"),
        ("duplicate-root", "root", "apps/ALPHA"),
        ("overlap-root-ancestor", "root", "apps"),
        ("overlap-root-descendant", "root", "apps/alpha/sub"),
    ]:
        cfg = copy.deepcopy(BASE)
        cfg["apps"][0][field] = value
        h.invalid("config-"+name, config=cfg)
    cfg = {**BASE, "apps": [
        {"id":"a", "root":"apps/a", "watch":[]},
        {"id":"mid", "root":"apps/a-other", "watch":[]},
        {"id":"nested","root":"apps/a/z", "watch":[]},
    ]}
    h.invalid("config-root-overlap-with-intermediate-sibling", config=cfg)
    bad_changes = [
        ("no-final-nul", b"M\0apps/alpha/a"),
        ("status-only", b"M\0"),
        ("empty-status", b"\0apps/alpha/a\0"),
        ("empty-path", b"M\0\0"),
        ("extra-empty-field", b"M\0apps/alpha/a\0\0"),
        ("double-prefix", b"M\0\0M\0apps/alpha/a\0"),
        ("raw-non-nul-style", b"M\tapps/alpha/a\n"),
        ("tab-before-nul", b"M\tapps/alpha/a\0"),
        ("R-no-score", b"R\0apps/alpha/a\0apps/omega/b\0"),
        ("C-no-score", b"C\0apps/alpha/a\0apps/omega/b\0"),
        ("R-truncated", b"R100\0apps/alpha/a\0"),
        ("C-truncated", b"C100\0apps/alpha/a\0"),
        ("R-empty-old", b"R100\0\0apps/omega/b\0"),
        ("R-empty-new", b"R100\0apps/alpha/a\0\0"),
        ("invalid-status-utf8", b"\xff\0apps/alpha/a\0"),
        ("invalid-path-utf8", b"M\0apps/alpha/\xff\0"),
        ("R-invalid-new-utf8", b"R100\0apps/alpha/a\0\xff\0"),
        ("tainted-status", SENTINEL.encode()+b"\0apps/alpha/a\0"),
        ("tainted-path", b"M\0../"+SENTINEL.encode()+b"\0"),
    ]
    for st in ["U", "X", "B", "Z", "a", "M101", "M-1", "M0000", "M+1", "A100", "D01", "T100", "R101", "C101", "R-1", "C+1", "R0000", "C0x1", "M1a", " M"]:
        bad_changes.append(("invalid-status-"+st, diff_bytes([(st, "apps/alpha/a", "apps/omega/b")]) if st.startswith(("R","C")) else diff_bytes([(st, "apps/alpha/a")])))
    for p in [".", "..", "/apps/alpha/a", "apps/alpha/", "apps/alpha//a", "apps/alpha/./a", "apps/alpha/../a", "apps\\alpha\\a", "C:/a", "c:x", "apps/alpha/a\n", "apps/alpha/a\t", "apps/alpha/a\x1b", "apps/alpha/a\x7f", "x"*4097, "/".join(["a"]*129)]:
        bad_changes.append(("invalid-path-"+repr(p[:60]), diff_bytes([("M", p)])))
    for name, changes in bad_changes:
        h.invalid("diff-"+name, changes=changes)
    h.invalid("invalid-tail-after-global", changes=diff_bytes([("M", "package-lock.json")]) + b"B\0z\0")
    h.invalid("invalid-tail-after-unknown", changes=diff_bytes([("M", "README")]) + b"M\0")
    h.invalid("invalid-tail-after-fallback-incomplete", changes=b"M\0", complete=False)


def boundaries(h):
    min_config = {"schema_version": 1, "apps": [{"id": "a", "root": "r", "watch": []}], "global_paths": []}
    cfg = copy.deepcopy(min_config)
    cfg["apps"][0]["id"] = "a"*64
    h.valid("max-id-64", [], config=cfg, group="boundary")
    cfg = copy.deepcopy(min_config)
    cfg["apps"][0]["root"] = "a"*4096
    h.valid("max-config-path-4096", [("M", "a"*4096)], config=cfg, group="boundary")
    cfg = copy.deepcopy(min_config)
    cfg["apps"][0]["root"] = "/".join(["a"]*128)
    h.valid("max-config-depth-128", [("M", cfg["apps"][0]["root"])], config=cfg, group="boundary")
    cfg = copy.deepcopy(min_config)
    cfg["apps"][0]["watch"] = [f"watch/p{i}" for i in range(128)]
    h.valid("max-watch-128", [("M", "watch/p127/x")], config=cfg, group="boundary")
    cfg["apps"][0]["watch"].append("watch/p128")
    h.invalid("over-watch-129", config=cfg, group="boundary")
    cfg = {**min_config, "global_paths": [f"global/p{i}" for i in range(128)]}
    h.valid("max-global-128", [("M", "global/p127/x")], config=cfg, group="boundary")
    cfg["global_paths"].append("global/p128")
    h.invalid("over-global-129", config=cfg, group="boundary")
    cfg = {**min_config, "apps": [{"id": f"a{i}", "root": f"apps/a{i}", "watch": []} for i in range(1000)]}
    h.valid("max-apps-1000", [("M", "apps/a999/x")], config=cfg, group="boundary")
    cfg["apps"].append({"id":"a1000", "root":"apps/a1000", "watch":[]})
    h.invalid("over-apps-1001", config=cfg, group="boundary")
    cfg = {**min_config, "apps": [{"id": f"a{i}", "root": f"apps/a{i}", "watch": [f"shared/a{i}/p{j}" for j in range(99)]} for i in range(100)]}
    assert sum(1+len(a["watch"]) for a in cfg["apps"]) == 10000
    h.valid("max-declarations-10000", [("M", "shared/a99/p98/x")], config=cfg, group="boundary")
    h.invalid("over-declarations-10001", config={**cfg,"global_paths":["extra"]}, group="boundary")
    raw = encoded(min_config)
    pad = 1024*1024 - len(raw)
    h.case("config-1mib", raw + b" "*pad, b"", expected(min_config, [], True), group="boundary")
    h.invalid("config-over-1mib", config=raw + b" "*(pad+1), group="boundary")
    path = "apps/alpha/" + "z"*(4096-len("apps/alpha/"))
    h.valid("max-diff-path-4096", [("M", path)], group="boundary")
    utf8_room = 4096 - len("apps/alpha/")
    path = "apps/alpha/" + "한"*(utf8_room//3) + "x"*(utf8_room%3)
    assert len(path.encode()) == 4096
    h.valid("max-diff-utf8-bytes-4096", [("M", path)], group="boundary")
    h.invalid("diff-utf8-over-4096", changes=diff_bytes([("M", path+"x")]), group="boundary")
    h.valid("max-diff-depth-128", [("M", "apps/alpha/" + "/".join(["x"]*126))], group="boundary")
    h.valid("max-records-10000", [("M", "apps/alpha/x")]*10000, group="boundary")
    h.invalid("over-records-10001", changes=diff_bytes([("M", "apps/alpha/x")]*10001), group="boundary")
    h.valid("max-path-fields-20000", [("R100", "apps/alpha/x", "apps/omega/y")]*10000, group="boundary")
    h.invalid("over-path-fields-20002", changes=diff_bytes([("R100", "apps/alpha/x", "apps/omega/y")]*10001), group="boundary")
    # Simultaneously saturate all declaration, record and path-field limits.
    # 999 app owners share the selected watch; one intentionally remains unselected.
    # The expected result is analytical, avoiding a slow O(200M) Python oracle.
    cfg = {**min_config, "apps": [
        {"id": f"a{i:04d}", "root": f"apps/a{i:04d}",
         "watch": [f"shared/{j}" if i<999 else f"unrelated/{j}" for j in range(9)]}
        for i in range(1000)
    ]}
    assert len(cfg["global_paths"]) + sum(1+len(a["watch"]) for a in cfg["apps"]) == 10000
    records = [("R100",f"shared/0/old{i}",f"shared/1/new{i}") for i in range(10000)]
    want = {**expected(min_config, [], True), "change_records":10000,
            "selected_apps":[f"a{i:04d}" for i in range(999)]}
    h.case("combined-10000-declarations-20000-distinct-fields", cfg, diff_bytes(records), want, group="boundary")
    # 1,024 records each exactly 4,096 bytes, input == 4 MiB. No line > path cap.
    path = "apps/alpha/" + "z"*(4093-len("apps/alpha/"))
    records = [("M", path)]*1024
    raw = diff_bytes(records)
    assert len(raw) == 4*1024*1024
    h.case("changes-4mib", BASE, raw, expected(BASE, records, True), group="boundary")
    h.invalid("changes-over-4mib", changes=diff_bytes(records[:-1]+[("M", path+"z")]), group="boundary")


def git_env():
    env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_SYSTEM=os.devnull, GIT_TERMINAL_PROMPT="0")
    return env


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          timeout=30, check=True, env=git_env()).stdout


def write(repo, rel, data):
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data if isinstance(data, bytes) else data.encode())


def tree(repo):
    git(repo, "add", "-A", "--", ".")
    return git(repo, "write-tree").strip().decode("ascii")


def actual_records(raw):
    if not raw:
        return []
    assert raw[-1:] == b"\0"
    fields = raw[:-1].split(b"\0")
    out = []
    i = 0
    while i < len(fields):
        status = fields[i].decode("ascii")
        path_count = 2 if status[0] in "RC" else 1
        paths = tuple(x.decode("utf-8") for x in fields[i+1:i+1+path_count])
        assert len(paths) == path_count
        out.append((status, *paths))
        i += 1 + path_count
    return out


def git_cases(h):
    repo = h.scratch / "synthetic-git"
    repo.mkdir()
    git(repo, "init", "-q")
    original = "rename source unique text\n"*200
    copy_content = "copy only original data line\n"*201
    write(repo, "apps/alpha/move.txt", original)
    write(repo, "shared/math/source.txt", copy_content)
    write(repo, "games/garden/delete.txt", "deleted once")
    write(repo, "games/garden/기존 파일.png", b"original")
    write(repo, "apps/alpha/other.txt", "different content")
    old = tree(repo)
    (repo/"apps/omega").mkdir(parents=True)
    (repo/"apps/alpha/move.txt").rename(repo/"apps/omega/moved.txt")
    write(repo, "apps/omega/copy.txt", copy_content)
    (repo/"games/garden/delete.txt").unlink()
    write(repo, "games/garden/기존 파일.png", b"modified")
    write(repo, "games/garden/새 파일.png", b"new")
    new = tree(repo)
    raw = git(repo, "diff", "--name-status", "-z", "-M", "-C", "--find-copies-harder", old, new, "--")
    records = actual_records(raw)
    record_set = set(records)
    assert ("R100","apps/alpha/move.txt","apps/omega/moved.txt") in record_set, records
    assert ("C100","shared/math/source.txt","apps/omega/copy.txt") in record_set, records
    assert ("D","games/garden/delete.txt") in record_set
    assert ("M","games/garden/기존 파일.png") in record_set
    assert ("A","games/garden/새 파일.png") in record_set
    assert len(records) == 5 and expected(BASE, records, True)["selected_apps"] == ["alpha","alpha-kit","garden","omega"], records
    h.case("actual-git-rename-copy-delete-unicode", BASE, raw, expected(BASE, records, True), group="git")
    h.case("actual-git-incomplete-assertion-absent", BASE, raw, expected(BASE, records, False), complete=False, group="git")
    write(repo, ".github/workflows/build.yml", "synthetic global")
    write(repo, "undocumented/path.txt", "synthetic unknown")
    newer = tree(repo)
    raw = git(repo, "diff", "--name-status", "-z", new, newer, "--")
    records = actual_records(raw)
    assert set(records) == {("A",".github/workflows/build.yml"),("A","undocumented/path.txt")}
    h.case("actual-git-global-unknown", BASE, raw, expected(BASE, records, True), group="git")
    before = newer
    for i in range(350):
        write(repo, f"apps/alpha/longlist/file-{i:04d}.txt", f"new {i}")
    write(repo, "apps/omega/zz-tail.txt", "last affected app")
    after = tree(repo)
    raw = git(repo, "diff", "--name-status", "-z", before, after, "--")
    records = actual_records(raw)
    assert len(records) == 351 and records[-1] == ("A","apps/omega/zz-tail.txt")
    assert expected(BASE, records, True)["selected_apps"] == ["alpha", "omega"]
    h.case("actual-git-351-paths-tail-owner", BASE, raw, expected(BASE, records, True), group="git")
    for i in range(350,3000):
        write(repo, f"apps/alpha/longlist/file-{i:04d}.txt", f"new {i}")
    after = tree(repo)
    raw = git(repo, "diff", "--name-status", "-z", before, after, "--")
    records = actual_records(raw)
    assert len(records) == 3001 and records[-1] == ("A","apps/omega/zz-tail.txt")
    assert expected(BASE, records, True)["selected_apps"] == ["alpha", "omega"]
    h.case("actual-git-3001-paths-tail-owner", BASE, raw, expected(BASE, records, True), group="git")
    # A real Git tree entry with mode 160000; never traverse or initialize a submodule.
    gitlink = h.scratch / "synthetic-gitlink"
    gitlink.mkdir()
    git(gitlink, "init", "-q")
    git(gitlink, "update-index", "--add", "--cacheinfo", "160000,"+"1"*40+",components/submodule")
    first = git(gitlink, "write-tree").strip().decode("ascii")
    git(gitlink, "update-index", "--add", "--cacheinfo", "160000,"+"2"*40+",components/submodule")
    second = git(gitlink, "write-tree").strip().decode("ascii")
    raw = git(gitlink, "diff", "--name-status", "-z", first, second, "--")
    assert actual_records(raw) == [("M","components/submodule")]
    cfg = copy.deepcopy(BASE)
    cfg["apps"][0]["watch"].append("components/submodule/ui")
    assert expected(cfg, actual_records(raw), True)["selected_apps"] == ["omega"]
    h.case("actual-gitlink-change-ancestor", cfg, raw, expected(cfg, actual_records(raw), True), group="git")
    # A file-to-symlink type change in the *synthetic Git tree*, never dereference it.
    if hasattr(os, "symlink"):
        before = after
        f = repo/"apps/alpha/longlist/file-0000.txt"
        f.unlink()
        f.symlink_to("now-a-gitlink-like-path")
        after = tree(repo)
        raw = git(repo, "diff", "--name-status", "-z", before, after, "--")
        assert actual_records(raw) == [("T", "apps/alpha/longlist/file-0000.txt")]
        h.case("actual-git-file-type-change", BASE, raw, expected(BASE, actual_records(raw), True), group="git")


def cli_cases(h):
    h.config.write_bytes(encoded(BASE))
    h.changes.write_bytes(diff_bytes([("M", "apps/alpha/x")]))
    before = snapshot(h.config), snapshot(h.changes)
    def repeat(cfg, ch, want, extra=(), complete=True):
        first = h.run(cfg, ch, complete, True, extra)
        second = h.run(cfg, ch, complete, True, extra)
        assert first == second, "nondeterministic command response"
        h.check_result("cli", first, want)
    h.custom("unknown-flag", lambda:repeat(h.config,h.changes,None,("--unknown-flag",)))
    h.custom("duplicate-config-flag", lambda:repeat(h.config,h.changes,None,("--config",str(h.config))))
    h.custom("duplicate-changes-flag", lambda:repeat(h.config,h.changes,None,("--changes",str(h.changes))))
    h.custom("missing-config", lambda:repeat(h.scratch/"missing-config",h.changes,None))
    h.custom("missing-diff", lambda:repeat(h.config,h.scratch/"missing-changes",None))
    h.custom("config-directory", lambda:repeat(h.scratch,h.changes,None))
    h.custom("diff-directory", lambda:repeat(h.config,h.scratch,None))
    if hasattr(os, "symlink"):
        cs, ds = h.scratch/"config-link", h.scratch/"changes-link"
        cs.symlink_to(h.config)
        ds.symlink_to(h.changes)
        h.custom("config-direct-symlink", lambda:repeat(cs,h.changes,None))
        h.custom("diff-direct-symlink", lambda:repeat(h.config,ds,None))
    if hasattr(os, "mkfifo"):
        fifo = h.scratch/"blocking-fifo"
        os.mkfifo(fifo)
        h.custom("config-fifo-no-block", lambda:repeat(fifo,h.changes,None))
        h.custom("diff-fifo-no-block", lambda:repeat(h.config,fifo,None))
    def text():
        first = h.run(h.config,h.changes,True,False)
        second = h.run(h.config,h.changes,True,False)
        assert first == second and first[0] == 0 and first[1], first
        assert b"alpha" in first[1] and SENTINEL.encode() not in first[1]
    h.custom("text-plan-deterministic", text)
    h.custom("cli-input-unchanged", lambda:(
        None if (snapshot(h.config),snapshot(h.changes)) == before else (_ for _ in ()).throw(AssertionError("CLI inputs changed"))
    ))


def seeded(h):
    rng = random.Random(SEED)
    statuses = ["A","D","M","T","M000","M100","R0","R050","R100","C1","C099","C100"]
    for n in range(CASE_COUNT):
        ids = [f"app-{i:02d}" for i in range(rng.randint(1,10))]
        roots = [f"app-space/{i}" for i in range(len(ids))]
        rng.shuffle(ids)
        app_rows = []
        for i, app_id in enumerate(ids):
            watch_choices = [f"shared/w{j}" for j in range(6)]
            if rng.choice([True, False]):
                watch_choices += [r+"/assets" for r in roots]
            watches = rng.sample(watch_choices, rng.randint(0,min(4,len(watch_choices))))
            app_rows.append({"id":app_id,"root":roots[i],"watch":watches})
        glob = rng.sample(["lock.json",".github","build-tools","shared/global"], rng.randint(0,4))
        cfg = {"schema_version": 1, "apps": app_rows, "global_paths": glob}
        declared = [p for row in app_rows for p in [row["root"], *row["watch"]]] + glob
        known = declared or ["nonexistent"]
        pool = sorted({
            *known,
            *(p+"/한국어 와 spaces.txt" for p in known),
            *(p+"/x/y" for p in known),
            *(p.split("/")[0] for p in known),
            *(p.upper()+"/z" for p in known),
            *(p+"-near/z" for p in known),
            "other/unknown", "readme.md", SENTINEL,
        })
        records = []
        for _ in range(rng.randrange(0,17)):
            status = rng.choice(statuses)
            count = 2 if status[0] in "RC" else 1
            records.append((status, *(rng.choice(pool) for _ in range(count))))
        # Some valid cases are complete or incomplete with only known, unknown, global and/or empty combinations.
        complete = rng.randrange(4) != 0
        h.valid(f"seed-{n:04d}", records, complete=complete, config=cfg, group="seeded")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary")
    parser.add_argument("--quick", action="store_true", help="skip seeded cases and byte/record boundaries")
    parser.add_argument("--report", type=Path, help="optional JSON summary path")
    args = parser.parse_args()
    start = time.monotonic()
    assert Path(args.binary).is_file(), f"binary not found: {args.binary}"
    with tempfile.TemporaryDirectory(prefix="impact-fixtures-", dir=HERE) as tmp:
        h = Harness(args.binary, tmp)
        fixed(h)
        negatives(h)
        if not args.quick:
            boundaries(h)
        cli_cases(h)
        try:
            git_cases(h)
        except Exception as e:
            h.failed.append(("git", "fixture-generation", str(e)))
            print(f"FAIL [git] fixture-generation: {e}", flush=True)
        if not args.quick:
            seeded(h)
        report = {
            "groups_passed": dict(sorted(h.passed.items())),
            "passed": sum(h.passed.values()),
            "failed": len(h.failed),
            "failures": h.failed,
            "cli_invocations": h.calls,
            "seed": SEED,
            "seeded_cases": 0 if args.quick else CASE_COUNT,
            "elapsed_s": round(time.monotonic()-start, 3),
            "binary_sha256": sha(Path(args.binary)),
            "git": subprocess.check_output(["git","--version"], text=True).strip(),
        }
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
        return 1 if h.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

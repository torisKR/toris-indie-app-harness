#!/usr/bin/env python3
"""Independent ci-head-audit v0.1 acceptance: normalized synthetic snapshots only."""
import argparse
from collections import Counter
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import time

HEAD = "1234567890abcdef1234567890abcdef12345678"
OLD = "fedcba9876543210fedcba9876543210fedcba98"
THIRD = "a" * 40
U64MAX = 2**64 - 1
LIMIT = 4 * 1024 * 1024
SEED = 0xC1A06
NOT_DONE = ["queued", "in_progress", "waiting", "requested", "pending"]
CONCLUSIONS = ["success", "failure", "neutral", "cancelled", "skipped",
               "timed_out", "action_required", "stale", "startup_failure"]
STATES = [("completed", c) for c in CONCLUSIONS] + [(s, None) for s in NOT_DONE]
SENTINEL = "SYNTHETIC_UNRELATED_ONLY_13F04"

def requirement(name="build / linux", app=42):
    return {"name": name, "app_id": app}

def observation(run=1, name="build / linux", app=42, sha=HEAD,
                status="completed", conclusion="success"):
    return {"check_run_id": run, "name": name, "app_id": app, "head_sha": sha,
            "status": status, "conclusion": conclusion}

def snapshot(required=None, observed=None, *, sha=HEAD, complete=True):
    return {"schema_version": 1, "head_sha": sha, "snapshot_complete": complete,
            "required": [requirement()] if required is None else required,
            "observed": [observation()] if observed is None else observed}

def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

def oracle(s):
    """Aggregate eligible records, independently of CLI implementation."""
    eligible = [r for r in s["observed"] if r["head_sha"] == s["head_sha"]]
    counts = Counter((r["name"], r["app_id"]) for r in eligible)
    successes = {(r["name"], r["app_id"]) for r in eligible
                 if r["status"] == "completed" and r["conclusion"] == "success"}
    checks = []
    for q in s["required"]:
        key = (q["name"], q["app_id"])
        count = counts[key]
        verdict = ("missing" if count == 0 else "ambiguous" if count > 1 else
                   "pass" if key in successes else "not_success")
        checks.append({**q, "verdict": verdict})
    return {"status": "pass" if s["snapshot_complete"] and
            all(x["verdict"] == "pass" for x in checks) else "blocked",
            "head_sha": s["head_sha"], "snapshot_complete": s["snapshot_complete"],
            "checks": checks}

def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def same_types(a, b):
    assert type(a) is type(b), f"type mismatch: {type(a)!r} vs {type(b)!r}"
    if isinstance(a, dict):
        assert a.keys() == b.keys(), f"key mismatch: {a.keys()} vs {b.keys()}"
        for k in b:
            same_types(a[k], b[k])
    elif isinstance(a, list):
        assert len(a) == len(b), f"length mismatch: {len(a)} vs {len(b)}"
        for x, y in zip(a, b):
            same_types(x, y)
    else:
        assert a == b, f"{a!r} != {b!r}"

class Harness:
    def __init__(self, binary, temp):
        self.bin = Path(binary).resolve(strict=True)
        self.temp = Path(temp)
        self.path = self.temp / "head evidence.json"
        self.calls = 0
        self.passed = Counter()
        self.failed = []

    def run(self, argv, timeout=10):
        self.calls += 1
        try:
            p = subprocess.run([str(self.bin), *map(str, argv)], capture_output=True,
                               timeout=timeout, check=False)
            return p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired as e:
            raise AssertionError(f"timeout ({timeout}s) on {argv!r}") from e

    @staticmethod
    def check_output(result, want):
        rc, out, err = result
        assert b"panicked at" not in err, f"panic: {err[:300]!r}"
        if want is None:
            assert rc == 2, f"invalid input rc={rc}, stdout={out[:500]!r}, stderr={err[:500]!r}"
            # Specification permits diagnostics, but no valid success object.
            if out.strip():
                try:
                    asjson = json.loads(out)
                except (ValueError, UnicodeError):
                    asjson = None
                assert not (isinstance(asjson, dict) and asjson.get("status") == "pass"), \
                    f"invalid produced pass JSON: {out[:500]!r}"
            return
        expected_rc = 0 if want["status"] == "pass" else 1
        assert rc == expected_rc, f"rc={rc} wanted={expected_rc}, stdout={out[:500]!r}, stderr={err[:500]!r}"
        # Detect duplicate output keys rather than relying on last-key wins parser.
        def pairs(xs):
            result = {}
            for key, val in xs:
                assert key not in result, f"duplicate output key {key!r}"
                result[key] = val
            return result
        actual = json.loads(out, object_pairs_hook=pairs)
        same_types(actual, want)
        assert SENTINEL.encode() not in out, "unrelated input leaked into output"
        assert not err, f"valid input diagnostic: {err[:300]!r}"

    def case(self, label, obj, valid=True, group="fixed", want=None):
        try:
            data = obj if isinstance(obj, bytes) else encode(obj)
            if valid and want is None:
                want = oracle(obj)
            self.path.write_bytes(data)
            start_hash = hashlib.sha256(data).hexdigest()
            result = self.run(["check", self.path, "--json"])
            self.check_output(result, want if valid else None)
            assert sha256(self.path) == start_hash, "input modified"
            self.passed[group] += 1
        except (AssertionError, ValueError, UnicodeError, OSError) as err:
            self.failed.append({"case": label, "group": group, "error": str(err)[:1600]})

    def cli(self, label, args, expected=None, human=False):
        try:
            rc, out, err = self.run(args)
            if human:
                assert rc == expected, f"human mode rc={rc} wanted={expected}; stdout={out[:500]!r}; stderr={err[:500]!r}"
                assert out.strip(), "no human-readable output"
                assert SENTINEL.encode() not in out, "unrelated input leaked"
                assert any(x in (out + err).lower() for x in (b"local", b"offline")), "human output lacks local-only caveat"
                assert not b"panicked at" in err
            else:
                self.check_output((rc, out, err), expected)
            self.passed["cli"] += 1
        except (AssertionError, ValueError, UnicodeError, OSError) as err:
            self.failed.append({"case": label, "group": "cli", "error": str(err)[:1600]})

def fixed(h):
    for i, (status, conclusion) in enumerate(STATES):
        s = snapshot(observed=[observation(status=status, conclusion=conclusion)])
        h.case(f"status-{status}-{conclusion}", s)
        s["snapshot_complete"] = False
        h.case(f"incomplete-{status}-{conclusion}", s)
    cases = {
        "zero-observations": snapshot(observed=[]),
        "wrong-sha": snapshot(observed=[observation(sha=OLD)]),
        "wrong-app": snapshot(observed=[observation(app=43)]),
        "wrong-name-case": snapshot(observed=[observation(name="Build / linux")]),
        "wrong-name-punctuation": snapshot(observed=[observation(name="build/linux")]),
        "unrelated-only": snapshot(observed=[observation(name=SENTINEL)]),
        "mixed-stale-current": snapshot(observed=[observation(2, sha=OLD), observation(1)]),
        "mixed-wrong-app-current": snapshot(observed=[observation(1, app=43), observation(2)]),
        "mixed-case-current": snapshot(observed=[observation(1, name="Build / linux"), observation(2)]),
        "ambiguous-two-success": snapshot(observed=[observation(1), observation(2)]),
        "ambiguous-failed-success": snapshot(observed=[observation(100, conclusion="failure"), observation(1)]),
        "ambiguous-success-queued": snapshot(observed=[observation(1), observation(100, status="queued", conclusion=None)]),
        "ambiguous-two-nonsuccess": snapshot(observed=[observation(1, conclusion="neutral"), observation(2, conclusion="skipped")]),
        "ambiguous-three": snapshot(observed=[observation(1), observation(2), observation(3)]),
        "irrelevant-ambiguous": snapshot(observed=[observation(1), observation(2, name=SENTINEL), observation(3, name=SENTINEL)]),
        "old-sha-ambiguous": snapshot(observed=[observation(1), observation(2, sha=OLD), observation(3, sha=OLD)]),
        "app-name-distinct": snapshot(required=[requirement(app=43), requirement(), requirement("mac", 42)],
                                      observed=[observation(3, "mac"), observation(1), observation(2, app=43)]),
        "case-distinct-names": snapshot(required=[requirement("build / linux"), requirement("Build / linux")],
                                      observed=[observation(1, "Build / linux"), observation(2)]),
        "mixed-distinct-verdicts": snapshot(required=[requirement("Windows"), requirement("Linux"), requirement("macOS"), requirement("Review")],
                                      observed=[observation(1, "Linux"), observation(2, "macOS", conclusion="failure"),
                                                observation(3, "Review"), observation(4, "Review")]),
        "unicode-no-normalization": snapshot(required=[requirement("검사 é")], observed=[observation(name="검사 e\u0301")]),
        "unicode-exact": snapshot(required=[requirement("윈도우 ✅")], observed=[observation(name="윈도우 ✅")]),
        "spaces-internal": snapshot(required=[requirement("ci  ui")], observed=[observation(name="ci  ui")]),
        "internal-unicode-space": snapshot(required=[requirement("ci\u00a0ui")], observed=[observation(name="ci\u00a0ui")]),
        "output-no-unrelated": snapshot(observed=[observation(1), observation(2, name=SENTINEL)]),
        "different-head-target": snapshot(sha=OLD, observed=[observation(1, sha=OLD), observation(2)]),
        "all-required-missing": snapshot(required=[requirement("one"), requirement("two", 99)], observed=[]),
        "head-leading-zeros": snapshot(sha="0"*39+"1", observed=[observation(sha="0"*39+"1")]),
        "quoted-name": snapshot(required=[requirement('test "a" \\ b')], observed=[observation(name='test "a" \\ b')]),
        "min-positive-ids": snapshot(required=[requirement(app=1)], observed=[observation(1, app=1)]),
        "max-positive-ids": snapshot(required=[requirement(app=U64MAX)], observed=[observation(U64MAX, app=U64MAX)]),
    }
    for label, s in cases.items():
        h.case(label, s)
    h.case("valid-pretty-whitespace", json.dumps(snapshot(), indent=2).encode()+b" \n\t", want=oracle(snapshot()))

def malformed(h):
    def inv(label, data):
        h.case(label, data, valid=False, group="malformed")
    b = snapshot()
    for loc, row in [("root", b), ("required", b["required"][0]), ("observed", b["observed"][0])]:
        def get(s):
            return s if loc == "root" else s[loc][0]
        for key in row:
            s = copy.deepcopy(b)
            del get(s)[key]
            inv(f"{loc}-missing-{key}", s)
            s = copy.deepcopy(b); get(s)["unknown_key"] = "unexpected"
            # unknown field at each location dedup.
            if key == next(iter(row)):
                inv(f"{loc}-unknown-key", s)
            # JSON textual duplicate, including keys that normalize after escaping.
            raw = encode(b)
            keybytes = json.dumps(key).encode()+b":"
            # Target a record by editing only its sub-object.
            inner = encode(row)
            kv = keybytes + encode(row[key])
            for escaped in [False, True]:
                dupkey = ((b'"\\u%04x'%ord(key[0])) + key[1:].encode() + b'":') if escaped else keybytes
                mutated = inner.replace(kv, kv+b","+dupkey+encode(row[key]), 1)
                assert mutated != inner
                inv(f"{loc}-duplicate-{key}-escaped-{escaped}", raw.replace(inner, mutated, 1))
    # Duplicate even when conflicting values: neither first nor last should be trusted.
    raw = encode(b)
    inv("duplicate-conflict-complete", raw.replace(b'"snapshot_complete":true', b'"snapshot_complete":false,"snapshot_complete":true'))
    inv("duplicate-conflict-conclusion", raw.replace(b'"conclusion":"success"', b'"conclusion":"failure","conclusion":"success"'))
    inv("duplicate-conflict-head", raw.replace(b'"head_sha":"'+HEAD.encode()+b'"', b'"head_sha":"'+OLD.encode()+b'","head_sha":"'+HEAD.encode()+b'"', 1))
    for x in (None, [], [1, HEAD, True, b["required"], b["observed"]], "", 1, True, "null"):
        inv("root-not-object-"+repr(x)[:80], x)
    for loc in ("required", "observed"):
        for x in (None, {}, 1, False, "[]"):
            s = copy.deepcopy(b); s[loc] = x; inv(f"{loc}-not-array-{x!r}", s)
        for x in (None, 1, True, "", list(b[loc][0].values())):
            s = copy.deepcopy(b); s[loc] = [x]; inv(f"{loc}-row-not-object-{x!r}", s)
    for x in [0, 2, -1, True, False, "1", 1.0, None, [], {}]:
        s = copy.deepcopy(b); s["schema_version"] = x; inv(f"schema-{x!r}", s)
    for x in [0, 1, "true", None, [], {}]:
        s = copy.deepcopy(b); s["snapshot_complete"] = x; inv(f"complete-{x!r}", s)
    for loc in ("root", "observed"):
        for x in ["0"*40, HEAD.upper(), HEAD[:-1], HEAD+"0", "g"+HEAD[1:],
                  " "+HEAD, HEAD+" ", HEAD+"\n", "１"+HEAD[1:], None, 1, [], True]:
            s = copy.deepcopy(b); (s if loc=="root" else s["observed"][0])["head_sha"]=x
            inv(f"{loc}-bad-sha-{x!r}", s)
    for loc, key in [("required", "app_id"), ("observed", "app_id"), ("observed", "check_run_id")]:
        for x in [0, -1, U64MAX+1, True, False, 1.0, 1e2, "1", [], {}, None]:
            s = copy.deepcopy(b); s[loc][0][key] = x
            inv(f"{loc}-{key}-{x!r}", s)
    for loc in ("required", "observed"):
        for x in ["", " ", "\t", " x", "x ", "\u00a0x", "x\u3000", "x\nY",
                  "x\tY", "x\rY", "x\0Y", "x\x1fY", "x\x7fY", "x\x85Y",
                  "x\x9fY", "a"*201, "한"*67, "😀"*51, None, 1, [], True]:
            s = copy.deepcopy(b); s[loc][0]["name"] = x
            inv(f"{loc}-bad-name-{x!r}", s)
    # Explicitly forbidden invisible/bidi/display controls from the reviewed contract.
    forbidden = ([0x00AD, 0x034F, 0x061C, 0x180E, 0xFEFF, 0xE0001] +
                 list(range(0x200B, 0x2010)) + list(range(0x2028, 0x202F)) +
                 list(range(0x2060, 0x2070)) + list(range(0xFFF9, 0xFFFC)) +
                 list(range(0xE0020, 0xE0080)))
    for loc in ("required", "observed"):
        for cp in forbidden:
            s = copy.deepcopy(b); s[loc][0]["name"] = "검사"+chr(cp)+"UI"
            inv(f"{loc}-forbidden-display-U+{cp:04X}", s)
    for x in ["success", "COMPLETED", "completed ", "cancelled", "", "in-progress", 0, True, [], ["completed"], {"completed":None}, None]:
        s = copy.deepcopy(b); s["observed"][0]["status"] = x; inv(f"status-{x!r}", s)
    for x in ["SUCCESS", "success ", "running", "cancelled ", "canceled", "",
              0, True, [], ["success"], {"success":None}, None]:
        s = copy.deepcopy(b); s["observed"][0]["conclusion"] = x; inv(f"completed-conclusion-{x!r}", s)
    for status in NOT_DONE:
        for conclusion in CONCLUSIONS + ["unknown", False, 1, [], {}]:
            s = snapshot(observed=[observation(status=status, conclusion=conclusion)])
            inv(f"not-done-{status}-{conclusion!r}", s)
    inv("duplicate-required-exact", snapshot(required=[requirement(), requirement()]))
    inv("duplicate-check-id-exact", snapshot(observed=[observation(), observation()]))
    inv("duplicate-check-id-wrong-sha", snapshot(observed=[observation(), observation(sha=OLD)]))
    inv("duplicate-check-id-wrong-name-app", snapshot(observed=[observation(), observation(name=SENTINEL, app=999999)]))
    inv("empty-required", snapshot(required=[]))
    inv("too-many-required", snapshot(required=[requirement(f"job{i}") for i in range(257)]))
    inv("too-many-observed", snapshot(observed=[observation(i+1) for i in range(10001)]))
    for name, raw in {
        "empty-file": b"", "only-whitespace": b" \r\n\t", "malformed-json": b"{",
        "truncated": encode(b)[:-1], "trailing-garbage": encode(b)+b"\n{}",
        "utf8-invalid": encode(b).replace(b"build / linux", b"build / \xffinux"),
        "utf8-bom": b"\xef\xbb\xbf"+encode(b), "utf8-trailing-bad": encode(b)+b"\xff",
        "invalid-surrogate": encode(b).replace(b"build / linux", b"\\ud800"),
        "invalid-low-surrogate": encode(b).replace(b"build / linux", b"\\udc00"),
        "json-nan": encode(b).replace(b'"app_id":42', b'"app_id":NaN',1),
        "json-leading-zero": encode(b).replace(b'"app_id":42', b'"app_id":042',1),
        "json-plus-sign": encode(b).replace(b'"app_id":42', b'"app_id":+42',1),
        "json-negative-zero": encode(b).replace(b'"app_id":42', b'"app_id":-0',1),
        "json-exponent": encode(b).replace(b'"app_id":42', b'"app_id":42e0',1),
        "non-json-comment": encode(b)+b"//trailing",
        "trailing-comma": encode(b)[:-1]+b",}",
    }.items():
        inv(name, raw)

def boundaries(h):
    variants = [
        ("single-byte-200", "a"*200),
        ("three-byte-199", "한"*66+"x"),
        ("three-byte-200", "한"*66+"xy"),
        ("four-byte-200", "😀"*50),
        ("quote-backslash", '"'+'\\'*199),
    ]
    for label, name in variants:
        s = snapshot(required=[requirement(name)], observed=[observation(name=name)])
        h.case("name-"+label, s, group="boundary")
    required = [requirement(f"os / matrix {i}", i+1) for i in range(256,0,-1)]
    observed = [observation(i+1, name=q["name"], app=q["app_id"]) for i,q in enumerate(reversed(required))]
    h.case("256-required-all-success", snapshot(required, observed), group="boundary")
    h.case("256-required-one-missing-last", snapshot(required, observed[1:]), group="boundary")
    # 10,000 records, each strict and unique. Place the useful match last.
    observed = [observation(i, name=f"{SENTINEL}-{i}", sha=OLD if i%2 else HEAD)
                for i in range(1,10000)] + [observation(10000)]
    h.case("exact-10000-observed", snapshot(observed=observed), group="boundary")
    h.case("exact-10000-with-no-match", snapshot(observed=observed[:-1]+[observation(10000, sha=OLD)]), group="boundary")
    h.case("exact-10000-ambiguous", snapshot(observed=[observation(1)]+observed[1:]), group="boundary")
    raw = encode(snapshot())
    padded = raw + b" "*(LIMIT-len(raw))
    h.case("exact-4MiB", padded, want=oracle(snapshot()), group="boundary")
    h.case("over-4MiB", padded+b" ", valid=False, group="boundary")
    h.case("less-than-4MiB", padded[:-1], want=oracle(snapshot()), group="boundary")

def seeded(h, count):
    rng = random.Random(SEED)
    names = ["android", "ios", "Windows", "windows", "검사 / 앱", "test é", "test e\u0301", "0", "api / 2"]
    apps = [1, 42, 43, 44, U64MAX]
    keys = [(name, app) for name in names for app in apps]
    for idx in range(count):
        selected = rng.sample(keys, rng.randint(1,15))
        require = [requirement(*k) for k in selected]
        target = rng.choice([HEAD, OLD, THIRD])
        obs = []
        # Structured coverage: some all-pass and partial-pass, many stale/ambiguous mixed.
        for name, app in selected:
            mode = rng.randrange(10)
            if idx%10 == 0: mode = 0
            elif idx%10 == 1: mode = 0  # but incomplete snapshot
            if mode <= 2:
                obs.append((name, app, target, "completed", "success"))
            elif mode == 3:
                pass
            elif mode == 4:
                obs.append((name, app, OLD if target != OLD else HEAD, "completed", "success"))
            elif mode == 5:
                obs.append((name, app, target, *rng.choice(STATES[1:])))
            elif mode == 6:
                obs.append((name, app, target, "completed", "success"))
                obs.append((name, app, target, *rng.choice(STATES)))
            elif mode == 7:
                obs.append((name, app, target, "completed", "success"))
                obs.append((name, app, OLD if target != OLD else HEAD, *rng.choice(STATES)))
            elif mode == 8:
                obs.append((name, app, target, *rng.choice(STATES)))
                obs.append((name, app, target, *rng.choice(STATES)))
            else:
                obs.append((name, app, target, "completed", "success"))
                obs.append((name+"-other", app, target, "completed", "failure"))
        for _ in range(rng.randrange(10)):
            obs.append((SENTINEL, rng.choice(apps), rng.choice([HEAD, OLD, THIRD]), *rng.choice(STATES)))
        rng.shuffle(obs)
        ids = rng.sample(range(1,1000000), len(obs))
        seen = [observation(run,*row) for run,row in zip(ids, obs)]
        complete = (idx%10==0 or (idx%10!=1 and rng.random()>.15))
        s = snapshot(require, seen, sha=target, complete=complete)
        h.case(f"seed-valid-{idx}", s, group="seed-valid")
        # Derived malformed case independently alters one invariant every third case.
        if idx%3 == 0:
            broken = copy.deepcopy(s)
            mode = rng.randrange(8)
            if mode == 0: broken["required"].append(copy.deepcopy(broken["required"][0]))
            elif mode == 1: broken["observed"].append(observation(0))
            elif mode == 2: broken["required"][0]["app_id"] = str(broken["required"][0]["app_id"])
            elif mode == 3: broken["snapshot_complete"] = int(complete)
            elif mode == 4: broken["observed"].append(observation(U64MAX,status="queued",conclusion="success"))
            elif mode == 5: broken["required"][0]["name"] += "\n"
            elif mode == 6: broken["observed"].append(observation(U64MAX,status="completed",conclusion=None))
            else: broken["head_sha"] = "0"*40
            h.case(f"seed-malformed-{idx}-{mode}", broken, valid=False, group="seed-malformed")

def cli(h):
    good = h.temp/"valid.json"
    bad = h.temp/"invalid.json"
    blocked = h.temp/"blocked.json"
    good.write_bytes(encode(snapshot()))
    bad.write_bytes(b"{")
    blocked.write_bytes(encode(snapshot(observed=[])))
    for label,args in [
        ("no-args", []), ("wrong-verb", ["audit", good]), ("missing-path", ["check"]),
        ("unknown-option", ["check", good, "--bad-option"]),
        ("duplicate-json-option", ["check", good, "--json", "--json"]),
        ("extra-positional", ["check", good, "other"]),
        ("invalid-human", ["check", bad]), ("missing-file", ["check", h.temp/"missing", "--json"]),
        ("directory", ["check", h.temp, "--json"]),
    ]:
        h.cli(label, args)
    # POSIX FIFO must be rejected before opening, otherwise process times out.
    if hasattr(os,"mkfifo"):
        fifo = h.temp/"fifo"
        os.mkfifo(fifo)
        h.cli("fifo-not-regular", ["check", fifo, "--json"])
    h.cli("human-pass", ["check", good], expected=0, human=True)
    h.cli("human-blocked", ["check", blocked], expected=1, human=True)
    h.cli("json-valid-file", ["check", good, "--json"], expected=oracle(snapshot()))
    h.cli("json-blocked", ["check", blocked, "--json"], expected=oracle(snapshot(observed=[])))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("binary")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--seed-cases", type=int, default=600)
    args = ap.parse_args()
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="ci-head-audit-qa-") as temp:
        h = Harness(args.binary, temp)
        fixed(h); malformed(h); boundaries(h); seeded(h,args.seed_cases); cli(h)
        report = {"binary_sha256":sha256(h.bin),"seed":SEED,"seed_cases":args.seed_cases,
                  "cli_calls":h.calls, "passed":sum(h.passed.values()),
                  "failed":len(h.failed), "passed_by_group":dict(h.passed),
                  "failures":h.failed, "elapsed_seconds":round(time.monotonic()-start,3)}
        if args.report:
            args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 1 if h.failed else 0

if __name__ == "__main__":
    raise SystemExit(main())

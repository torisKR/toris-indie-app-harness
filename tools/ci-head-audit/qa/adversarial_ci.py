#!/usr/bin/env python3
"""Independent security acceptance of the offline normalized ci-head-audit contract.

Synthetic local files only. No network or account interactions.
Usage: python3 adversarial_ci.py path/to/ci-head-audit --report report.json
"""
import argparse
import copy
import hashlib
import json
import os
import pathlib
import random
import socket
import subprocess
import tempfile
import threading
import time
from collections import Counter

HEAD = "1234567890abcdef1234567890abcdef12345678"
OLD = "f" * 40
MAX = 4 * 1024 * 1024
U64 = (1 << 64) - 1
ACTIVE = ["queued", "in_progress", "waiting", "requested", "pending"]
CONCLUSIONS = ["success", "failure", "neutral", "cancelled", "skipped",
               "timed_out", "action_required", "stale", "startup_failure"]


def requirement(name="Rust fixture / macos-latest / game", app_id=42):
    return {"name": name, "app_id": app_id}


def record(run_id=1, name="Rust fixture / macos-latest / game", app_id=42,
           head=HEAD, status="completed", conclusion="success"):
    return {"check_run_id": run_id, "name": name, "app_id": app_id,
            "head_sha": head, "status": status, "conclusion": conclusion}


def snapshot(required=None, observed=None, complete=True, head=HEAD):
    return {"schema_version": 1, "head_sha": head, "snapshot_complete": complete,
            "required": [requirement()] if required is None else required,
            "observed": [record()] if observed is None else observed}


def enc(obj):
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def expected(s):
    # Independent oracle: count full identity tuples from normalized records.
    checks = []
    for req in s["required"]:
        matching = [r for r in s["observed"]
                    if r["head_sha"] == s["head_sha"]
                    and r["name"] == req["name"] and r["app_id"] == req["app_id"]]
        if not matching:
            verdict = "missing"
        elif len(matching) > 1:
            verdict = "ambiguous"
        elif matching[0]["status"] == "completed" and matching[0]["conclusion"] == "success":
            verdict = "pass"
        else:
            verdict = "not_success"
        checks.append({**req, "verdict": verdict})
    passed = s["snapshot_complete"] and all(c["verdict"] == "pass" for c in checks)
    return (0 if passed else 1, {"status": "pass" if passed else "blocked",
                                "head_sha": s["head_sha"], "checks": checks,
                                "snapshot_complete": s["snapshot_complete"]})


def set_field(path, value=None, delete=False):
    s = snapshot()
    cursor = s
    for part in path[:-1]:
        cursor = cursor[part]
    if delete:
        del cursor[path[-1]]
    else:
        cursor[path[-1]] = value
    return s


class Probe:
    def __init__(self, binary, tmp):
        self.bin = binary
        self.temp = pathlib.Path(tmp)
        self.path = self.temp / "input.json"
        self.count = Counter()
        self.fail = []
        self.times = []
        self.calls = 0
        self.info = []

    def call(self, args, timeout=6):
        self.calls += 1
        start = time.perf_counter()
        try:
            p = subprocess.run([str(self.bin), *map(str, args)], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=timeout)
            return p.returncode, p.stdout, p.stderr, time.perf_counter() - start
        except subprocess.TimeoutExpired as e:
            return -999, e.stdout or b"", e.stderr or b"", time.perf_counter() - start

    def assess(self, category, name, result, code, body=None):
        rc, stdout, stderr, elapsed = result
        reason = None
        if rc != code:
            reason = f"exit {rc}, expected {code}"
        elif body is not None:
            try:
                actual = json.loads(stdout)
                if json.dumps(actual,sort_keys=True) != json.dumps(body,sort_keys=True):
                    reason = f"JSON mismatch: actual={str(actual)[:500]}, expected={str(body)[:500]}"
            except (ValueError, UnicodeError) as e:
                reason = f"JSON parse failure: {e}"
        elif code == 2:
            try:
                actual = json.loads(stdout)
            except (ValueError, UnicodeError):
                actual = None
            if isinstance(actual, dict) and actual.get("status") in ("pass", "blocked"):
                reason = "invalid input emitted a success/blocked evidence JSON"
        self.count[category + "_total"] += 1
        if reason is None:
            self.count[category + "_pass"] += 1
        else:
            self.fail.append({"case":name,"category":category,"reason":reason,
                              "stdout":repr(stdout[:300]),"stderr":repr(stderr[:300])})
        self.times.append((elapsed, name))

    def raw(self, category, name, raw, code=2, body=None):
        self.path.write_bytes(raw)
        self.assess(category, name, self.call(["check",self.path,"--json"]), code, body)

    def val(self, category, name, obj):
        code, body = expected(obj)
        self.raw(category, name, enc(obj), code, body)

    def inv(self, name, obj):
        self.raw("malformed", name, enc(obj))


def exercise(p):
    p.val("identity", "ordinary exact check", snapshot())
    p.val("identity", "incomplete snapshot blocks success", snapshot(complete=False))
    p.val("identity", "stale success only", snapshot(observed=[record(head=OLD)]))
    p.val("identity", "wrong app success only", snapshot(observed=[record(app_id=43)]))
    p.val("identity", "wrong case success only", snapshot(observed=[record(name=requirement()["name"].upper())]))
    p.val("identity", "different check name prefix", snapshot(observed=[record(name=requirement()["name"]+" / fake")]))
    p.val("identity", "same ID name but different head irrelevant", snapshot(observed=[record(head=OLD),record(2)]))
    p.val("identity", "fresh failure not masked by stale success", snapshot(observed=[record(head=OLD), record(2,conclusion="failure")]))
    p.val("identity", "wrong app success not masking failure", snapshot(observed=[record(app_id=43), record(2,conclusion="failure")]))
    p.val("identity", "two distinct completed successful same identity ambiguous", snapshot(observed=[record(),record(2)]))
    for a,b in (("failure","success"),("success","failure"),("skipped","success"),("success","cancelled")):
        p.val("identity", f"distinct reruns {a}+{b} ambiguous", snapshot(observed=[record(2,conclusion=a),record(1,conclusion=b)]))
    p.val("identity", "completed + queued ambiguous", snapshot(observed=[record(),record(8,status="queued",conclusion=None)]))
    p.val("identity", "no observations", snapshot(observed=[]))
    p.val("identity", "same name different required app ids legal", snapshot(required=[requirement(app_id=43),requirement()], observed=[record(2,app_id=43),record()]))
    p.val("identity", "head differs from fixed fixture matches only actual snapshot", snapshot(head=OLD, observed=[record(head=OLD)]))
    for status in ACTIVE:
        p.val("status", status, snapshot(observed=[record(status=status,conclusion=None)]))
    for conclusion in CONCLUSIONS:
        p.val("status", "completed-"+conclusion, snapshot(observed=[record(conclusion=conclusion)]))
    for name in ["한국어 / iOS 배포","A  B","é","e\u0301","a𝒳🌐","a"*200,"가"*66+"ab","a:b/test 🔬"]:
        p.val("names", "valid name "+repr(name)[:70], snapshot(required=[requirement(name)], observed=[record(name=name)]))
    p.val("names", "canonically equivalent but exact different", snapshot(required=[requirement("é")],observed=[record(name="e\u0301")]))
    p.val("names", "visually confusable Cyrillic a exact different", snapshot(required=[requirement("a")],observed=[record(name="а")]))
    p.val("names", "unrelated observed names must not be emitted",
          snapshot(observed=[record(),record(2,name="SENSITIVE_OBSERVED_SENTINEL_NOT_REQUIRED")]))
    p.val("bounds","max id",snapshot(required=[requirement(app_id=U64)],observed=[record(U64,app_id=U64)]))
    p.val("bounds","min id",snapshot(required=[requirement(app_id=1)],observed=[record(1,app_id=1)]))

    # Exact object and type checks at each boundary.
    for path in [[],["required",0],["observed",0]]:
        parent = snapshot()
        obj = parent
        for key in path:
            obj=obj[key]
        p.inv("positional sequence "+repr(path), set_field(path,list(obj.values())) if path else list(obj.values()))
        for key in obj:
            p.inv("missing "+repr(path+[key]),set_field(path+[key],delete=True))
        p.inv("unknown field "+repr(path),set_field(path+["extra"], True))
        for val in ([],None,False,0,"record"):
            p.inv("wrong object type "+repr(path)+repr(val),set_field(path,val) if path else val)
    for name in ["required","observed"]:
        for val in (None,True,{},0,"[]"):
            p.inv(f"{name} wrong vector type {val!r}",set_field([name],val))
    for val in (0,2,-1,1.0,True,"1",None,[],{}):
        p.inv(f"schema_version invalid {val!r}",set_field(["schema_version"],val))
    for val in (0,1,"true","false",None,[],{}):
        p.inv(f"snapshot_complete invalid {val!r}",set_field(["snapshot_complete"],val))
    for path in (["head_sha"],["observed",0,"head_sha"]):
        for val in ("0"*40,"f"*39,"f"*41,"F"*40,"g"*40,HEAD+"\n"," "+HEAD,HEAD[:39]+"é",None,True,1,[],{}):
            p.inv(f"{path!r} invalid {val!r}",set_field(path,val))
    for path in (["required",0,"app_id"],["observed",0,"app_id"],["observed",0,"check_run_id"]):
        for val in (0,-1,1.0,1.5,U64+1,True,False,"1",None,[],{}):
            p.inv(f"{path!r} invalid {val!r}",set_field(path,val))
    for path in (["required",0,"name"],["observed",0,"name"]):
        for val in (""," "*10," A","A ","\u00a0A","A\u3000","A\nB","A\rB","A\tB","A\x00B","A\x1b[2JB","A\x7fB","A\u0085B","a"*201,"가"*67,None,True,1,[],{}):
            p.inv(f"{path!r} invalid {val!r}",set_field(path,val))
    for status in ("", "Completed", "success", "complete","not_requested",None,True,0,[],["completed"],{},{"completed":None}):
        p.inv("status invalid "+repr(status),set_field(["observed",0,"status"],status))
    for conclusion in ("", "Success", "queued", "error",None,True,0,[],["success"],{},{"success":None}):
        p.inv("completed conclusion invalid "+repr(conclusion),set_field(["observed",0,"conclusion"],conclusion))
    for status in ACTIVE:
        for c in ("success","failure","neutral",False,1,{},[]):
            p.inv(f"active status {status} non-null {c!r}",snapshot(observed=[record(status=status,conclusion=c)]))
    p.inv("duplicate required identity",snapshot(required=[requirement(),requirement()]))
    p.inv("duplicate check run id distinct head",snapshot(observed=[record(),record(head=OLD)]))
    p.inv("duplicate check run id distinct app",snapshot(observed=[record(),record(app_id=43)]))
    p.inv("duplicate check run id identical record",snapshot(observed=[record(),record()]))
    p.inv("zero required checks",snapshot(required=[]))

    raw=enc(snapshot())
    # Duplicate fields, including escaped duplicate key and constrained null.
    for key, value in [("schema_version","1"),("head_sha",json.dumps(HEAD)),("snapshot_complete","true"),("required","[]"),("observed","[]")]:
        p.raw("duplicate", "duplicate root "+key,raw[:-1]+b','+json.dumps(key).encode()+b':'+value.encode()+b'}')
    p.raw("duplicate","duplicate escaped version",raw[:-1]+b',"schema_versio\\u006e":1}')
    for key in requirement():
        x=enc(requirement())
        replacement=x[:-1]+b','+json.dumps(key).encode()+b':'+enc(requirement()[key])+b'}'
        p.raw("duplicate","duplicate required "+key,raw.replace(x,replacement,1))
    for key in record():
        d=record()
        x=enc(d)
        replacement=x[:-1]+b','+json.dumps(key).encode()+b':'+enc(d[key])+b'}'
        p.raw("duplicate","duplicate observed "+key,raw.replace(x,replacement,1))
    running=snapshot(observed=[record(status="queued",conclusion=None)])
    p.raw("duplicate","duplicate explicit null",enc(running).replace(b'"conclusion":null',b'"conclusion":null,"conclusion":null'))
    p.raw("duplicate","escaped duplicate nested conclusion",raw.replace(b'"conclusion":"success"',b'"conclusion":"success","conclusio\\u006e":"failure"'))
    for name, data in [
        ("empty",b""),("truncated",raw[:-1]),("trailing record",raw+b"{}"),
        ("trailing junk",raw+b"non-json"),("utf8 invalid",raw.replace(b"game",b"ga\xffme",1)),
        ("BOM",b"\xef\xbb\xbf"+raw),("unescaped newline",raw.replace(b"game",b"g\name",1)),
        ("unpaired high surrogate",raw.replace(b"game",b"g\\ud800ame",1)),
        ("unpaired low surrogate",raw.replace(b"game",b"g\\udfffame",1)),
        ("numeric exponential id",raw.replace(b'"app_id":42',b'"app_id":4.2e1',1)),
        ("leading zero id",raw.replace(b'"app_id":42',b'"app_id":042',1)),
        ("JSON NaN",raw.replace(b'"app_id":42',b'"app_id":NaN',1)),
        ("JSON Inf",raw.replace(b'"app_id":42',b'"app_id":Infinity',1)),
        ("deep recursion",b"["*1500+b"0"+b"]"*1500),
    ]:
        p.raw("malformed",name,data)

    reqs=[requirement(f"check-{i:03d}") for i in range(256)]
    obs=[record(i+1,name=r["name"]) for i,r in enumerate(reqs)]
    p.val("bounds","256 required and 256 successful",snapshot(required=reqs[::-1],observed=obs))
    p.raw("bounds","257 required",enc(snapshot(required=reqs+[requirement("one-over-256")],observed=obs)))
    many = [record(i+1,name=f"unrelated-{i:05d}") for i in range(9999)] + [record(10000)]
    p.val("bounds","10000 exact run maximum last record",snapshot(observed=many))
    p.raw("bounds","10001 observations",enc(snapshot(observed=many+[record(10001)])))
    p.raw("bounds","exact byte cap with trailing whitespace",raw+b" "*(MAX-len(raw)),*expected(snapshot()))
    p.raw("bounds","above byte cap with trailing whitespace",raw+b" "*(MAX-len(raw)+1))
    long_name="X"*200
    many_ambiguous=[record(i+1,name=long_name) for i in range(10000)]
    large=snapshot(required=[requirement(long_name)]+[requirement("X"*195+f"{i:05d}") for i in range(255)], observed=many_ambiguous)
    assert len(enc(large))<=MAX
    p.val("bounds","max records long ambiguous stress",large)
    p.val("bounds","max required with every current and many irrelevant",snapshot(required=reqs,observed=obs+[record(i+257,name=f"old-{i}",head=OLD) for i in range(9744)]))

    # Filesystem and CLI. FIFO symlinks cannot make the offline validator hang.
    p.assess("filesystem","missing file",p.call(["check",p.temp/"missing","--json"]),2)
    p.assess("filesystem","directory",p.call(["check",p.temp,"--json"]),2)
    if hasattr(os,"mkfifo"):
        fifo=p.temp/"fifo"
        os.mkfifo(fifo)
        p.assess("filesystem","FIFO",p.call(["check",fifo,"--json"],timeout=2),2)
        lnk=p.temp/"fifo-link"
        lnk.symlink_to(fifo)
        p.assess("filesystem","symlink to FIFO",p.call(["check",lnk,"--json"],timeout=2),2)
        lnk2=p.temp/"broken-link"
        lnk2.symlink_to(p.temp/"missing-target")
        p.assess("filesystem","broken symlink",p.call(["check",lnk2,"--json"]),2)
        if hasattr(socket,"AF_UNIX"):
            sockpath=p.temp/"socket"
            try:
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.bind(str(sockpath))
                    p.assess("filesystem","unix socket",p.call(["check",sockpath,"--json"]),2)
            except OSError as e:
                p.info.append({"observation":"Unix socket test unavailable", "error":str(e)})
        # A symlinked parent directory swaps from a regular file to a FIFO
        # after a pathname metadata pre-check. open flags + handle metadata
        # must reject the FIFO without blocking; a valid regular read may pass.
        regular_dir=p.temp/"regular-dir"
        fifo_dir=p.temp/"fifo-dir"
        regular_dir.mkdir()
        fifo_dir.mkdir()
        (regular_dir/"input").write_bytes(raw)
        os.mkfifo(fifo_dir/"input")
        live=p.temp/"live-dir"
        live.symlink_to(regular_dir,target_is_directory=True)
        swap=p.temp/"live-swap"
        stop=threading.Event()
        def swap_target():
            target=fifo_dir
            while not stop.is_set():
                swap.symlink_to(target,target_is_directory=True)
                os.replace(swap,live)
                target=regular_dir if target==fifo_dir else fifo_dir
        th=threading.Thread(target=swap_target,daemon=True)
        th.start()
        try:
            raced=Counter()
            for i in range(64):
                result=p.call(["check",live/"input","--json"],timeout=3)
                raced[result[0]]+=1
                if result[0]==0:
                    p.assess("filesystem_race",f"parent swap {i}",result,*expected(snapshot()))
                else:
                    p.assess("filesystem_race",f"parent swap {i}",result,2)
            p.info.append({"observation":"parent directory race regular/FIFO exit distribution", "exits":dict(raced)})
        finally:
            stop.set()
            th.join()
    if pathlib.Path("/dev/null").exists():
        p.assess("filesystem","character device",p.call(["check","/dev/null","--json"]),2)
    p.path.write_bytes(raw)
    for args in ([],["check"],["check",p.path,"--bad"],["check",p.path,"--json","--json"],
                 ["wrong",p.path],["check",p.path,"--json","ignored"]):
        p.assess("cli","bad CLI "+repr(args),p.call(args),2)
    human=p.call(["check",p.path])
    p.assess("cli","human success exit",human,0)
    if b"local" not in human[1].lower() and b"local" not in human[2].lower():
        p.info.append({"observation":"human success does not explicitly say local","stdout":repr(human[1]),"stderr":repr(human[2])})

    # Root approved explicit invisible/display control restrictions.
    display_controls=[0x00AD,0x034F,0x061C,0x180E,*range(0x200B,0x2010),
                      *range(0x2028,0x202F),*range(0x2060,0x2070),0xFEFF,
                      *range(0xFFF9,0xFFFC),0xE0001,*range(0xE0020,0xE0080)]
    for cp in display_controls:
        name="check"+chr(cp)+"success"
        obj=snapshot(required=[requirement(name)],observed=[record(name=name)])
        p.raw("display_controls", f"required format U+{cp:04X}",enc(obj))
        p.raw("display_controls", f"observed unrelated format U+{cp:04X}",
              enc(snapshot(observed=[record(),record(2,name=name)])))

    # Seeded valid multi-identity and invalid mutation, independent expected contract.
    rng=random.Random(0xC17EAB)
    names=["Rust / win", "Rust / mac", "Rust / linux", "Rust / linux / beta", "é", "e\u0301","한글", "check"]
    for i in range(320):
        req_pool=[requirement(n,a) for n in names for a in [1,42,123,U64]]
        req=rng.sample(req_pool,rng.randint(1,10))
        head=rng.choice([HEAD,OLD])
        runs=[]
        for run_id in range(1,rng.randint(1,45)):
            item=rng.choice(req if rng.random()<0.65 else req_pool)
            stat=rng.choice(["completed"]*5+ACTIVE)
            runs.append(record(run_id, item["name"], item["app_id"], rng.choice([head,head,HEAD,OLD]),stat,
                               rng.choice(CONCLUSIONS) if stat=="completed" else None))
        if i%4==0:
            # Ensure nontrivial positive cases, then inject stale and unrelated evidence.
            other=OLD if head==HEAD else HEAD
            runs=[record(j+1,r["name"],r["app_id"],head) for j,r in enumerate(req)]
            runs += [record(j+len(req)+1,r["name"],r["app_id"],other) for j,r in enumerate(req)]
        rng.shuffle(runs)
        obj=snapshot(req,runs,rng.random()<0.85,head)
        p.val("seeded_valid",f"seeded {i}",obj)
        corrupt=copy.deepcopy(obj)
        if i%6==0:
            corrupt["required"] += [copy.deepcopy(req[0])]
        elif i%6==1:
            corrupt["head_sha"]=head.upper()
        elif i%6==2:
            corrupt["observed"].append(record(U64,status="queued",conclusion="success"))
        elif i%6==3:
            corrupt["required"][0]["name"] += "\x1b"
        elif i%6==4:
            corrupt["observed"].append(record(0))
        else:
            corrupt["snapshot_complete"]=1
        p.raw("seeded_invalid",f"mutation {i}",enc(corrupt))


def main():
    a=argparse.ArgumentParser()
    a.add_argument("binary",type=pathlib.Path)
    a.add_argument("--report",type=pathlib.Path)
    args=a.parse_args()
    binary=args.binary.resolve()
    start=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="ci-head-security-") as tmp:
        p=Probe(binary,tmp)
        exercise(p)
        total=sum(v for k,v in p.count.items() if k.endswith("_total"))
        report={"binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(),"total_assertions":total,
                "passed":total-len(p.fail),"failed":len(p.fail),"cli_calls":p.calls,"counts":dict(sorted(p.count.items())),
                "elapsed_s":round(time.perf_counter()-start,3),
                "slowest":[[round(t,3),n] for t,n in sorted(p.times,reverse=True)[:8]],
                "failures":p.fail,"informational":p.info}
    if args.report:
        args.report.write_text(json.dumps(report,ensure_ascii=True,indent=2)+"\n")
    print(json.dumps(report,ensure_ascii=True,indent=2))
    raise SystemExit(bool(report["failed"]))


if __name__=="__main__":
    main()

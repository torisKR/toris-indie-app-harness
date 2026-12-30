#!/usr/bin/env python3
"""Offline synthetic adversarial contract probes. No live service access or real notice data."""
import copy
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
from collections import Counter

FIELDS = ("id", "thread_id", "kind", "app_id", "version", "submission_id")
KINDS = ("play_update_live", "play_rating_live", "ios_review_issue", "ios_review_approved")
LIMITS = {name: "not_evaluated" for name in
          ("transfer_completion", "installed_version", "rollout", "ios_public", "review_reason")}
MARKER = "SYNTHETIC_PRIVACY_MARKER_DO_NOT_ECHO_02"
PS = "com.example.synthetic"
IA = "901000001"
SUB = "demo-submission-1"

def notice(id="e1", thread="t1", kind=KINDS[0], app=None, version=None, sub=None):
    if app is None:
        app = IA if kind.startswith("ios_") else PS
    if kind.startswith("ios_"):
        if version is None: version = "1.2.3"
        if sub is None: sub = SUB
    return dict(zip(FIELDS, (id, thread, kind, app, version, sub)))

def payload(notices):
    return encode({"schema_version": 1, "notices": notices})

def encode(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

def expect(notices):
    unique = {n["id"]: n for n in notices}.values()
    kinds = Counter(n["kind"] for n in unique)
    play, ios = {}, {}
    for n in unique:
        app, kind = n["app_id"], n["kind"]
        if kind.startswith("play_"):
            row = play.setdefault(app, {"app_id": app, "update_notices": 0, "rating_notices": 0})
            row["update_notices" if kind==KINDS[0] else "rating_notices"] += 1
        else:
            key = app, n["version"], n["submission_id"]
            row = ios.setdefault(key, {"app_id": app, "version": key[1], "submission_id": key[2],
                                      "issue_notices": 0, "approval_notices": 0})
            row["issue_notices" if kind==KINDS[2] else "approval_notices"] += 1
    return {"schema_version": 1, "summary": {
        "unique_notices": len(unique),
        "play_update_notices": kinds[KINDS[0]], "play_rating_notices": kinds[KINDS[1]],
        "ios_review_issue_notices": kinds[KINDS[2]], "ios_review_approval_notices": kinds[KINDS[3]],
        "distinct_ios_issue_submissions": sum(r["issue_notices"]>0 for r in ios.values()),
        "distinct_ios_approved_submissions": sum(r["approval_notices"]>0 for r in ios.values()),
    }, "play_apps": [play[k] for k in sorted(play)], "ios_submissions": [ios[k] for k in sorted(ios)],
       "limits": LIMITS}

def fingerprint(path):
    if path.is_file():
        s = path.stat()
        return hashlib.sha256(path.read_bytes()).hexdigest(), s.st_size, s.st_mtime_ns
    return None

class Probe:
    def __init__(self, binary, work):
        self.binary = str(pathlib.Path(binary).resolve(strict=True))
        self.work = pathlib.Path(work)
        self.records = []
        self.n = 0

    def run(self, name, body, rc, expected=None, path=None, generic=False, repeat=False, human=False):
        self.n += 1
        path = pathlib.Path(path) if path else self.work/f"synthetic-{self.n}.json"
        if body is not None:
            path.write_bytes(body)
        before = fingerprint(path)
        cmd = [self.binary, "summarize", str(path)] + ([] if human else ["--json"])
        item = {"name":name,"expected_exit":rc,"input":path.name}
        start = time.monotonic()
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=4)
            item.update(exit=r.returncode, stdout=r.stdout.decode("utf-8","replace")[:2000],
                        stderr=r.stderr.decode("utf-8","replace")[:500])
            assert r.returncode == rc, f"wanted {rc}, observed {r.returncode}"
            if rc == 2:
                assert not r.stdout, "invalid input emitted partial report"
                assert r.stderr.strip(), "invalid input no diagnostic"
            else:
                assert not r.stderr, f"unexpected stderr: {r.stderr[:200]!r}"
                if not human:
                    actual = json.loads(r.stdout)
                    assert actual == expected, f"mismatch expected {expected!r} observed {actual!r}"
                else:
                    assert r.stdout.strip(), "empty human report"
            if generic:
                assert MARKER.encode() not in r.stdout + r.stderr, "raw sensitive input was echoed"
            if repeat:
                rr = subprocess.run(cmd,capture_output=True,timeout=4)
                assert (r.returncode,r.stdout,r.stderr)==(rr.returncode,rr.stdout,rr.stderr), "nondeterministic output"
            assert fingerprint(path)==before, "input modified"
        except Exception as e:
            item.update(ok=False, failure=repr(e))
        else:
            item["ok"]=True
        item["elapsed_ms"]=round((time.monotonic()-start)*1000)
        self.records.append(item)
        print(("PASS" if item["ok"] else "FAIL"),name,item.get("exit",""),item.get("failure",""),flush=True)

    def valid(self,name,ns,**kw):
        self.run(name,payload(ns),0,expect(ns),**kw)
    def invalid(self,name,ns,**kw):
        self.run(name,payload(ns),2,**kw)

    def emit(self, outfile):
        n=sum(x["ok"] for x in self.records)
        summary={"binary_sha256":hashlib.sha256(pathlib.Path(self.binary).read_bytes()).hexdigest(),
                 "total":len(self.records),"passed":n,"failed":len(self.records)-n,"cases":self.records}
        pathlib.Path(outfile).write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(f"TOTAL={summary['total']} PASS={summary['passed']} FAIL={summary['failed']}",flush=True)
        return summary["failed"]!=0

def mutate(row, key, value):
    return dict(row,**{key:value})

def probes(p):
    play = notice()
    playrating = notice("e2",kind=KINDS[1])
    issue = notice("e3",kind=KINDS[2])
    approved = notice("e4",kind=KINDS[3])
    # Realistic independent raw message evidence, not thread or current store state.
    p.valid("all four kinds", [play,playrating,issue,approved],repeat=True)
    p.valid("one thread three Play apps => three update notices",
        [notice(f"thread-event{i}",thread="same-thread",app=f"com.example.game{i}")for i in range(3)],repeat=True)
    p.valid("same thread same app distinct update messages counted as notices",
        [play, mutate(play,"id","e5")])
    p.valid("same package rating only is not update notice", [playrating])
    p.valid("same submission repeated issue, issue/approval coexist", 
        [issue, mutate(issue,"id","e6"), approved],repeat=True)
    p.valid("duplicate identical records replay is no-op", [play,issue,approved,play,issue,approved],repeat=True)
    p.run("same ID semantically identical despite order/escaped strings",
        b'{"schema_version":1,"notices":['+encode(play)+b','+
        encode(dict(reversed(list(play.items())))).replace(b'"e1"',b'"\\u00651"')+b']}',0,expect([play]),repeat=True)
    p.valid("cross-thread same submission distinct issue notices",
        [issue,dict(issue,id="e7",thread_id="different-thread")])
    p.valid("lexical sorting and separate version/submission groups",
        [notice("e8",kind=KINDS[3],app="901000010",version="1.0",sub="subz"),
         notice("e9",kind=KINDS[2],app="901000002",version="2",sub="subb"),
         notice("e10",kind=KINDS[2],app="901000002",version="10",sub="suba"),
         notice("e11",app="a.z"),notice("e12",app="a.a")],repeat=True)
    for field,val in (("thread_id","thread-other"),("kind",KINDS[1]),("app_id","com.example.other")):
        p.invalid(f"global message ID conflict on {field}",[play,mutate(play,field,val)],generic=True)
    for field,val in (("version","1.2.4"),("submission_id","sub-other"),("thread_id","t-other"),
                      ("kind",KINDS[3]),("app_id","901000002")):
        p.invalid(f"global iOS ID conflict on {field}",[issue,mutate(issue,field,val)])
    p.invalid("submission ID bound to exact app", [issue,dict(approved,app_id="901000002")])
    p.invalid("submission ID bound to exact version", [issue,dict(approved,version="1.3.0")])
    p.invalid("submission ID conflicts even across issue-only records", [issue,dict(issue,id="e12",app_id="901000003")])
    p.invalid("submission ID conflicts even approval-only", [approved,dict(approved,id="e12",version="1.3.0")])
    # Strict outer shape and no accidental acceptance of Serde positional arrays/tagged variants.
    good=payload([play])
    for name,raw in {"empty":b"","root-null":b"null","root-array":b"[]","root-empty-object":b"{}",
        "missing-schema":encode({"notices":[play]}),"missing-notices":b'{"schema_version":1}',
        "empty-notices":payload([]),"null-notices":b'{"schema_version":1,"notices":null}',
        "object-notices":encode({"schema_version":1,"notices":play}),
        "trailing-object":good+b'{}',"trailing-malformed":good+b'x',
        "trailing-comma":good[:-1]+b',}',"invalid-utf8":good+b'\xff',
        "BOM":b'\xef\xbb\xbf'+good,"truncated":good[:-1],"deep nesting":b'['*1000+b'0'+b']'*1000,
        "root positional full valid":encode([1,[play]]),"positional event full valid":payload([list(play.values())]),
        "mixed positional/object full valid":payload([play,list(issue.values())]),
        "tagged enum Play":payload([dict(play,kind={KINDS[0]:None})]),
        "tagged enum iOS":payload([dict(issue,kind={KINDS[2]:None})]),
        "trailing nul":good+b'\x00',
        }.items():
        p.run("malformed "+name,raw,2)
    for badver in (0,2,-1,"1",True,None,1.0,2**100,[1],{"v":1}):
        p.run(f"invalid schema_version {badver!r}",encode({"schema_version":badver,"notices":[play]}),2)
    for row in (play,issue):
        label="Play" if row is play else "iOS"
        for key in FIELDS:
            bad=dict(row)
            bad.pop(key)
            p.invalid(f"{label}: missing required {key}",[bad])
            for value in (True,123,[],{}):
                p.invalid(f"{label}: wrong type {key}/{type(value).__name__}",[dict(row,**{key:value})])
            if key not in ("version","submission_id") or row is issue:
                p.invalid(f"{label}: explicit null invalid for {key}",[dict(row,**{key:None})])
    p.invalid("Play version string invalid", [dict(play,version="1.0")])
    p.invalid("Play submission string invalid",[dict(play,submission_id="opaque")])
    p.invalid("Play rating known version not permitted",[dict(playrating,version="1.2.3")])
    # Duplicate keys even when decoded same; duplicate aliases after unicode escape.
    for f in FIELDS:
        fragment=encode(play)[1:-1]
        dup=encode({f:play[f]})[1:-1]
        raw=b'{"schema_version":1,"notices":[{'+fragment+b','+dup+b'}]}'
        p.run("duplicate identical event field "+f,raw,2)
        alias=('"\\u%04x%s"'%(ord(f[0]),f[1:])).encode()+b':'+encode(play[f])
        p.run("escaped duplicate field "+f,b'{"schema_version":1,"notices":[{'+fragment+b','+alias+b'}]}',2)
    for name,raw in (
        ("duplicate schema",good[:-1]+b',"schema_version":1}'),
        ("escaped duplicate schema",good[:-1]+b',"\\u0073chema_version":1}'),
        ("duplicate notices",good[:-1]+b',"notices":[]}')):
        p.run(name,raw,2)
    p.run("unknown root field not echoed",good[:-1]+b','+encode({MARKER:"x"})[1:],2,generic=True)
    p.invalid("unknown event key not echoed",[dict(play,**{MARKER:"x"})],generic=True)
    p.invalid("unknown event value not echoed",[dict(play,kind=MARKER)],generic=True)
    for kind in ("transfer_completed","ios_public_live","play_rollout","ios_rejected","play_update",""):
        p.invalid("unrecognized kind "+kind,[dict(play,kind=kind)])
    # Exact character constraints and no terminal injection.
    for key in ("id","thread_id","submission_id"):
        row=issue if key=="submission_id" else play
        for desc,bad in [("empty",""),("blank"," "),("newline","a\nb"),("nul","a\0b"),
            ("escape","a\x1bb"),("bidi","a\u202eb"),("unicode","한글"),("slash","a/b"),
            ("backslash","a\\b"),("dot-leading",".a"),("dash-leading","-a"),("underscore-leading","_a"),
            ("trailing whitespace","a "),("length 129","a"*129),("marker/invalid",MARKER+"\n")]:
            p.invalid(f"identifier {key} {desc}", [dict(row,**{key:bad})],generic=True)
        p.valid(f"identifier {key} 128 bound",[dict(row,**{key:"a"*128})])
    for desc,appid in [("empty",""),("blank"," "),("single","example"),("empty segment","com..example"),
        ("leading dot",".com.example"),("trailing dot","com.example."),("digit prefix","com.1example"),
        ("underscore prefix","com._example"),("hyphen","com.ex-ample"),("unicode","com.한글"),
        ("newline marker","com."+MARKER+"\n"),("slash","com.ex/ample"),("length256","a."+"b"*254)]:
        p.invalid(f"bad Android id {desc}", [dict(play,app_id=appid)],generic=True)
    p.valid("Android id boundary 255",[dict(play,app_id="a."+"b"*253)])
    p.valid("Android uppercase underscore accepted grammar",[dict(play,app_id="Com.Ex_ample")])
    for desc,appid in [("zero","0"),("leading zero","01"),("negative","-1"),("plus","+1"),
        ("decimal","1.0"),("exponent","1e9"),("spaces"," 901000001"),("unicode digit","９０１"),
        ("empty",""),("newline marker",MARKER+"\n"),("length129","1"*129),("package","com.example.invalid")]:
        p.invalid(f"bad iOS app id {desc}",[dict(issue,app_id=appid)],generic=True)
    p.valid("iOS app ID bound 128",[dict(issue,app_id="1"*128)])
    for bad in (""," ","1.",".1","1..2","1.2.3.4","1a","v1","-1","+1","1.2-beta","1. 2",
                "１.２","1"*129,MARKER+"\n"):
        p.invalid(f"bad iOS version {bad[:18]!r}",[dict(issue,version=bad)],generic=True)
    for ver in ("0","1","1.2","1.2.3","0.01.002","1"*128):
        p.valid(f"canonical grammar iOS version {ver[:12]}",[dict(issue,version=ver)])
    # File, parse and event budgets.
    p.run("byte count exactly 1 MiB",good+b" "*(1048576-len(good)),0,expect([play]))
    p.run("byte count 1 MiB+1",good+b" "*(1048577-len(good)),2)
    p.run("valid prefix before oversized content",good+b" "*1048576,2)
    minimal=notice("x","t",KINDS[0],"a.b")
    exact=payload([minimal]*10000)
    excess=payload([minimal]*10001)
    assert len(exact)<=1048576 and len(excess)<=1048576,(len(exact),len(excess))
    p.run("raw events exactly 10000 duplicate notices",exact,0,expect([minimal]))
    p.run("raw 10001 duplicates must not bypass bound",excess,2)
    p.run("sensitive path+invalid contents generic",MARKER.encode(),2,
          path=p.work/(MARKER+".json"),generic=True)
    li=p.work/"working.json";li.write_bytes(good)
    sy=p.work/"link.json";sy.symlink_to(li)
    p.run("direct symlink rejected",None,2,path=sy,repeat=True)
    broken=p.work/"broken.json";broken.symlink_to(p.work/"not-present")
    p.run("dangling symlink rejected",None,2,path=broken)
    p.run("missing file rejected",None,2,path=p.work/"missing.json")
    p.run("directory rejected",None,2,path=p.work)
    if hasattr(os,"mkfifo"):
        fifo=p.work/"fifo.json";os.mkfifo(fifo)
        p.run("FIFO must not hang",None,2,path=fifo)
        fifolink=p.work/"fifo-link.json";fifolink.symlink_to(fifo)
        p.run("FIFO symlink must not hang",None,2,path=fifolink)
    p.valid("human report no mutation/repeat",[play,issue,approved],human=True,repeat=True)

def main():
    if len(sys.argv)!=3:
        print("usage: probe.py BINARY OUTPUT_JSON",file=sys.stderr);return 2
    with tempfile.TemporaryDirectory(prefix="notice-security-") as d:
        p=Probe(sys.argv[1],d)
        probes(p)
        return int(p.emit(sys.argv[2]))
if __name__=="__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Independent synthetic black-box acceptance for round08. No external resources."""
from __future__ import annotations
import argparse
import collections
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import re
import subprocess
import stat
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Optional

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
CAP = 128 * 1024
DIGEST = "a" * 64
DIGEST_2 = "b" * 64
KINDS = ("synthetic", "local-attestation")
MARKER = "QAMARKER_do_not_echo_924601"
SAFE_JSON_KEYS = frozenset({
    "verdict", "record_kind", "artifact_match", "passed", "missing",
    "failed", "not_run", "diagnostic", "disclaimer",
})
VERDICTS = {0:"CHECKLIST_COMPLETE", 1:"CHECKLIST_INCOMPLETE", 2:"INVALID_INPUT"}

def fixture(kind="synthetic"):
    return {
        "schema_version": 1,
        "profile": "location-gated-anonymous-chat",
        "record_kind": kind,
        "intended_artifact_sha256": DIGEST,
        "tested_artifact_sha256": DIGEST,
        "checks": [
            {"id": cid, "status":"pass", "evidence_id": f"{MARKER}_{n:02}"}
            for n,cid in enumerate(CASE_IDS)
        ],
    }

def encode(obj):
    return json.dumps(obj, ensure_ascii=True, separators=(",",":")).encode("utf-8")

def expected(obj):
    status = {x["id"]:x["status"] for x in obj["checks"]}
    match = obj["intended_artifact_sha256"] == obj["tested_artifact_sha256"]
    failed = sorted(k for k,v in status.items() if v == "fail")
    not_run = sorted(k for k,v in status.items() if v == "not_run")
    missing = sorted(set(CASE_IDS) - set(status))
    count = sum(v == "pass" for v in status.values())
    return (
        0 if match and count == len(CASE_IDS) else 1,
        obj["record_kind"], match, count, missing, failed, not_run,
    )

@dataclass
class Trial:
    name: str
    category: str
    payload: Optional[bytes]
    expected_status: int
    expectation: Optional[tuple] = None
    mode: str = "json"
    special: Optional[str] = None
    args: Optional[list] = None
    additional_private: tuple = ()

def build_trials():
    t = []
    def put(name, cat, obj=None, *, invalid=False, raw=None, mode="json", special=None, args=None, private=()):
        want = None if invalid else expected(obj)
        if raw is None and obj is not None:
            raw=encode(obj)
        t.append(Trial(name,cat,raw,2 if invalid else want[0],want,mode,special,args,tuple(private)))
    def change(name, cat, f, invalid=False, base=None, mode="json"):
        o=copy.deepcopy(fixture() if base is None else base)
        f(o)
        put(name,cat,o,invalid=invalid,mode=mode)

    # Valid controls / boundaries and status semantics.
    for kind in KINDS:
        base=fixture(kind)
        put("complete_"+kind,"valid",base)
        put("complete_human_"+kind,"human",base,mode="human")
        change("permutation_"+kind,"valid",lambda o:o["checks"].reverse(),base=base)
        change("equal_min_nonzero_digest_"+kind,"valid",lambda o:o.update(intended_artifact_sha256="0"*63+"1",tested_artifact_sha256="0"*63+"1"),base=base)
        change("equal_max_digest_"+kind,"valid",lambda o:o.update(intended_artifact_sha256="f"*64,tested_artifact_sha256="f"*64),base=base)
        change("digest_mismatch_"+kind,"incomplete",lambda o:o.update(tested_artifact_sha256=DIGEST_2),base=base)
        change("empty_checks_"+kind,"incomplete",lambda o:o.update(checks=[]),base=base)
        change("all_failed_"+kind,"incomplete",lambda o:[x.update(status="fail") for x in o["checks"]],base=base)
        change("all_not_run_"+kind,"incomplete",lambda o:[x.update(status="not_run",evidence_id=None) for x in o["checks"]],base=base)
        change("all_not_run_human_"+kind,"human",lambda o:[x.update(status="not_run",evidence_id=None) for x in o["checks"]],base=base,mode="human")
        for n,cid in enumerate(CASE_IDS):
            change(f"{kind}_single_missing_{cid}","incomplete",lambda o,n=n:o["checks"].pop(n),base=base)
            change(f"{kind}_single_failed_{cid}","incomplete",lambda o,n=n:o["checks"][n].update(status="fail"),base=base)
            change(f"{kind}_single_not_run_{cid}","incomplete",lambda o,n=n:o["checks"][n].update(status="not_run",evidence_id=None),base=base)
        for alias in ("A", "z", "0", "A_", "A-", "a1_B-2", "A"*64, "a" + "_"*63, "9" + "-"*63):
            change(f"{kind}_alias_len{len(alias)}_{alias[:4]}","valid",lambda o,v=alias:o["checks"][0].update(evidence_id=v),base=base)
        o=fixture(kind)
        o["checks"][0].update(status="not_run",evidence_id=None)
        o["checks"][1].update(status="fail")
        del o["checks"][2]
        o["tested_artifact_sha256"]=DIGEST_2
        put("combined_incomplete_"+kind,"incomplete",o)
        put("combined_incomplete_human_"+kind,"human",o,mode="human")
        o=fixture(kind)
        put("whitespace_"+kind,"valid",o,raw=b" \r\n\t"+encode(o)+b" \r\n\t")
        put("escaped_digits_"+kind,"valid",o,raw=encode(o).replace(b'"schema_version"',b'"schema_\\u0076ersion"').replace(b'"synthetic"',b'"synthe\\u0074ic"'))
        put("exact_byte_cap_"+kind,"bounds",o,raw=encode(o)+b" "*(CAP-len(encode(o))))
        put("over_byte_cap_"+kind,"bounds",invalid=True,raw=encode(o)+b" "*(CAP+1-len(encode(o))))

    # Top-level malformed JSON + exact required fields.
    for i,v in enumerate([None, True, False, 1, 1.0, "", MARKER, [], [fixture()], {}]):
        put(f"nonobject_or_empty_{i}","malformed",v,raw=encode(v),invalid=True)
    for key in fixture():
        change("missing_root_"+key,"malformed",lambda o,k=key:o.pop(k),True)
    for key,v in [(MARKER,MARKER),("extra",{"token":MARKER}),("notes",MARKER),("artifact_path","https://example.invalid/"+MARKER)]:
        change("extra_root_"+key,"malformed",lambda o,k=key,v=v:o.update({k:v}),True)
    for i,v in enumerate([True,False,0,2,-1,1.0,1.1,"1",None,[],{},float("nan"),float("inf"),float("-inf"),10**100]):
        change(f"schema_bad_{i}","malformed",lambda o,v=v:o.update(schema_version=v),True)
    for key,allowed in [("profile","location-gated-anonymous-chat"),("record_kind","synthetic")]:
        bad=[None,True,1,[],{}, "", MARKER, allowed.upper(), allowed+" ", " "+allowed, allowed+"\n", "synthetic\x00"]
        for i,v in enumerate(bad):
            change(f"{key}_bad_{i}","malformed",lambda o,k=key,v=v:o.update({k:v}),True)
    for k in ("intended_artifact_sha256","tested_artifact_sha256"):
        bad=[None,True,False,42,[],{}, "", "a"*63,"a"*65,"A"*64,"0"*64,"g"*64,"a"*63+"０","a"*63+"é","a"*63+"\n","a"*64+" "," "+DIGEST,"0x"+DIGEST,"\x00"+DIGEST,MARKER,"a"*63+"\u202e","a"*63+"\x00"]
        for i,v in enumerate(bad):
            change(f"{k}_bad_{i}","malformed",lambda o,k=k,v=v:o.update({k:v}),True)
    for i,v in enumerate([None,True,1,MARKER,{},{"id":"reviewer_access_without_location"},[1],[None],[True],["x"],[{}],[[]]]):
        change(f"checks_wrong_type_{i}","malformed",lambda o,v=v:o.update(checks=v),True)
    # Individual object members and ambiguous check records.
    for key in ("id","status","evidence_id"):
        change("check_missing_"+key,"malformed",lambda o,k=key:o["checks"][0].pop(k),True)
    for extra in ("path", "url", "report_text", "credentials",MARKER):
        change("check_extra_"+extra,"malformed",lambda o,k=extra:o["checks"][0].update({k:MARKER}),True)
    for i,v in enumerate([None,True,False,0,1,[],{}, "", MARKER,"Reviewer_access_without_location","reviewer_access_without_location ","reviewer_access_without_location\n","reviewer_access_without_locatioñ","reviewer_access_without_location\x00", "stage_1",CASE_IDS[1]]):
        change(f"check_id_bad_{i}","malformed",lambda o,v=v:o["checks"][0].update(id=v),True)
    for i,v in enumerate([None,True,False,0,1,[],{}, "", MARKER,"PASS","Pass"," pass","pass ","passed","not-run","not_run ","pass\n","pass\x00","faíl"]):
        change(f"check_status_bad_{i}","malformed",lambda o,v=v:o["checks"][0].update(status=v),True)
    for i,v in enumerate([None,True,False,0,1,1.0,[],{}, "", " " ,"-a","_a",".a","a.b","a/b","a\\b","a:b","a+b","a=b","a?b","a#b","a b","a\tb","a\nb","a\x00b","A"*65,"a\u202e","a\u200b","é","반드시","１","🧪","https://example.invalid/"+MARKER]):
        for stat in ("pass","fail"):
            change(f"{stat}_alias_bad_{i}","malformed",lambda o,v=v,s=stat:o["checks"][0].update(status=s,evidence_id=v),True)
    for i,v in enumerate(["x","",True,0,{},[],MARKER]):
        change(f"not_run_alias_nonnull_{i}","malformed",lambda o,v=v:o["checks"][0].update(status="not_run",evidence_id=v),True)
    for stat in ("pass","fail"):
        change("duplicate_alias_"+stat,"malformed",lambda o,s=stat:o["checks"][1].update(status=s,evidence_id=o["checks"][0]["evidence_id"]),True)
    change("duplicate_alias_case_sensitive_control","valid",lambda o:(o["checks"][0].update(evidence_id="case_A"),o["checks"][1].update(evidence_id="case_a")))
    for n,cid in enumerate(CASE_IDS):
        change(f"duplicate_id_{n}","malformed",lambda o,n=n:o["checks"].append(copy.deepcopy(o["checks"][n])),True)
    def dup_conflict(o):
        new=copy.deepcopy(o["checks"][0])
        new.update(status="fail",evidence_id="conflicting_case")
        o["checks"].append(new)
    change("duplicate_id_conflict", "malformed",dup_conflict,True)
    # Nested and top-level duplicate field keys, including escaped equivalent keys.
    base=encode(fixture())
    for j,(needle,replacement) in enumerate([
        (b'"schema_version":1',b'"schema_version":1,"schema_version":1'),
        (b'"schema_version":1',b'"schema_version":2,"schema_version":1'),
        (b'"profile":"location-gated-anonymous-chat"',b'"profile":"location-gated-anonymous-chat","profi\\u006ce":"location-gated-anonymous-chat"'),
        (b'"record_kind":"synthetic"',b'"record_kind":"synthetic","record_kind":"local-attestation"'),
        (b'"checks":[',b'"checks":[],"checks":['),
        (b'"status":"pass"',b'"status":"pass","status":"fail"'),
        (b'"status":"pass"',b'"status":"pass","statu\\u0073":"pass"'),
        (b'"id":"reviewer_access_without_location"',b'"id":"reviewer_access_without_location","id":"reviewer_access_without_location"'),
        (b'"evidence_id":',b'"evidence_id":null,"evidence_id":'),
        (b'"tested_artifact_sha256":',b'"tested_artifact_sha256":"'+b'a'*64+b'","tested_artifact_sha256":'),
    ]):
        assert needle in base
        put(f"duplicate_field_{j}","malformed",invalid=True,raw=base.replace(needle,replacement,1))
    # JSON corruption and bounded parser failure.
    for i,raw in enumerate([
        b"",b" ",b"{",b"[]{}",b"{}\x00",base+b"null",base+b"\xff",
        b"\xef\xbb\xbf"+base,base[:-1],b"[1,]",b'{"x":1,}',
        base.replace(b'"schema_version":1',b'"schema_version":01'),
        base.replace(b'"schema_version":1',b'"schema_version":+1'),
        base.replace(b'"schema_version":1',b'"schema_version":NaN'),
        base.replace(b'"schema_version":1',b'"schema_version":Infinity'),
        base.replace(b'"schema_version":1',b'"schema_version":-Infinity'),
        b"["*12000+b"0"+b"]"*12000,
        b'{"nested":'*12000+b"0"+b"}"*12000,
        base.replace(MARKER.encode(),b"\xed\xa0\x80",1),
        base.replace(MARKER.encode(),b"\\ud800",1),
    ]):
        # Second nested case exceeds cap too; first is under cap and exercises depth failure.
        put(f"raw_bad_{i}","malformed",invalid=True,raw=raw)
    for padding in (1,2,255,4096):
        put(f"over_cap_{padding}","bounds",invalid=True,raw=base+b" "*(CAP+padding-len(base)))
    # CLI path and argument misuse. Extra args can contain the sentinel, output must not echo it.
    for special in ("missing","directory","symlink","dangling_symlink","fifo","stdin"):
        put("path_"+special,"cli",invalid=True,raw=base,special=special)
    put("no_args","cli",invalid=True,args=[],raw=base)
    put("unknown_arg","cli",invalid=True,args=["--"+MARKER],raw=base)
    put("unknown_arg_after_file","cli",invalid=True,args=["{file}","--"+MARKER,"--json"],raw=base)
    put("extra_positional","cli",invalid=True,args=["{file}",MARKER,"--json"],raw=base)
    put("flag_missing_file","cli",invalid=True,args=["--json"],raw=base)
    # Final boundary: explicit UNC/device/URL-like inputs must reject before file access.
    # POSIX can legitimately create literal backslash filenames and directories with
    # a URI-shaped spelling; use local, harmless markers to prove rejection is
    # semantic (not merely a missing-file error). Never resolve any real host.
    for name,special in (
        ("double_slash_absolute","double_slash_absolute"),
        ("triple_slash_absolute","triple_slash_absolute"),
        ("unc_backslash","unc_backslash"),
        ("unc_device_question","unc_device_question"),
        ("unc_device_dot","unc_device_dot"),
        ("mixed_slash_backslash","mixed_slash_backslash"),
        ("mixed_backslash_slash","mixed_backslash_slash"),
        ("uri_file","uri_file"),
        ("uri_https","uri_https"),
        ("uri_custom","uri_custom"),
        ("uri_backslash","uri_backslash"),
    ):
        put("explicit_path_"+name,"strict_cli",invalid=True,raw=base,special=special)
    for flag in ("--help","-h"):
        put("help_standalone_"+flag,"strict_cli",invalid=True,args=[flag],raw=base)
        put("help_json_"+flag,"strict_cli",invalid=True,args=[flag,"--json"],raw=base)
        put("help_after_file_"+flag,"strict_cli",invalid=True,args=["{file}",flag],raw=base)
    put("relative_regular_path_control","strict_cli",fixture(),special="relative_path")
    put("human_invalid","human",invalid=True,raw=b'{"' + MARKER.encode()+b'":1}',mode="human")

    # Seeded cases generated independently from the written contract.
    rng=random.Random(80020261230)
    for i in range(384):
        o=fixture(rng.choice(KINDS))
        # Explicitly include all-pass controls, sometimes subset, and sometimes wrong digest.
        if i % 7:
            selected=[]
            for x in o["checks"]:
                if rng.random()<.17:
                    continue
                x["status"]=rng.choice(("pass","pass","fail","not_run"))
                if x["status"]=="not_run":
                    x["evidence_id"]=None
                selected.append(x)
            o["checks"]=selected
            if rng.random()<.3:
                o["tested_artifact_sha256"]=DIGEST_2
        rng.shuffle(o["checks"])
        put(f"seed_valid_{i}","seeded_valid",o)
    for i in range(384):
        o=fixture(rng.choice(KINDS))
        n=rng.randrange(9)
        choice=rng.randrange(14)
        x=o["checks"][n]
        if choice==0:
            o["checks"].append(copy.deepcopy(x))
        elif choice==1:
            x["evidence_id"]=o["checks"][(n+1)%9]["evidence_id"]
        elif choice==2:
            x["status"]=rng.choice(["Pass","invalid",True,None,float("nan"),"not_run"]) # not_run retains non-null evidence
        elif choice==3:
            x["evidence_id"]=rng.choice([None,True,1,"-",MARKER+"/","a"*65,[]])
        elif choice==4:
            x["id"]=rng.choice([None,"",MARKER,CASE_IDS[(n+1)%9],False,[]])
        elif choice==5:
            o["record_kind"]=rng.choice([None,"unknown",MARKER,True,1,[]])
        elif choice==6:
            o["schema_version"]=rng.choice([True,False,1.0,2,None,"1"])
        elif choice==7:
            o["tested_artifact_sha256"]=rng.choice(["0"*64,"F"*64,"a"*65,"x"*64,None,1])
        elif choice==8:
            del x[rng.choice(["id","status","evidence_id"])]
        elif choice==9:
            del o[rng.choice(list(o.keys()))]
        elif choice==10:
            x[MARKER]=MARKER
        elif choice==11:
            o[MARKER]=MARKER
        elif choice==12:
            o["checks"]=[1]
        else:
            x["status"]="not_run"
            x["evidence_id"]=rng.choice(["",0,MARKER,True])
        put(f"seed_invalid_{i}","seeded_malformed",o,invalid=True)
    return t

def validate_result(trial, completed, path):
    errs=[]
    stdout=completed.stdout
    stderr=completed.stderr
    full=stdout+"\n"+stderr
    if completed.returncode!=trial.expected_status:
        errs.append(f"exit={completed.returncode}, expected={trial.expected_status}")
    forbidden=(MARKER, str(path), DIGEST, DIGEST_2, "Traceback (most recent call last)") + trial.additional_private
    if any(v and v in full for v in forbidden):
        errs.append("untrusted content or traceback echoed")
    if trial.mode=="human":
        if VERDICTS[trial.expected_status] not in full:
            errs.append("human output lacks verdict")
        if trial.expected_status!=2 and trial.expectation[1] not in full:
            errs.append("human output lacks record_kind")
        return errs
    # CLI usage errors may have no machine-readable JSON unless --json was passed; require no echoes and exit 2.
    if trial.args is not None and "--json" not in trial.args:
        return errs
    if trial.special=="stdin" and "--json" not in full and not stdout.strip():
        return errs
    try:
        out=json.loads(stdout)
    except Exception:
        if trial.args is not None:
            # Usage failures can be emitted as sanitized diagnostics even if --json specified;
            # JSON contract applies to parsed FILE inputs, not necessarily malformed argv.
            return errs
        return errs+["stdout not a single JSON document"]
    if type(out) is not dict:
        return errs+["output not object"]
    if set(out)!=SAFE_JSON_KEYS:
        errs.append(f"wrong JSON keys ({sorted(SAFE_JSON_KEYS-set(out))} missing, {len(set(out)-SAFE_JSON_KEYS)} unexpected)")
        return errs
    if out["verdict"]!=VERDICTS[trial.expected_status]:
        errs.append("wrong verdict")
    if type(out["passed"]) is not int or not 0<=out["passed"]<=9:
        errs.append("passed count type or bounds")
    if out["record_kind"] not in (*KINDS,None):
        errs.append("record_kind outside known enum")
    if out["artifact_match"] is not None and type(out["artifact_match"]) is not bool:
        errs.append("artifact_match outside bool|null")
    for key in ("missing","failed","not_run"):
        value=out[key]
        if type(value) is not list or any(type(v) is not str or v not in CASE_IDS for v in value):
            errs.append(f"{key} values beyond fixed case set")
        elif len(set(value))!=len(value):
            errs.append(f"{key} duplicate output IDs")
    if out["diagnostic"] is not None and (type(out["diagnostic"]) is not str or re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}",out["diagnostic"]) is None):
        errs.append("diagnostic not static-looking enum or null")
    if not isinstance(out["disclaimer"],str) or not out["disclaimer"].strip():
        errs.append("missing disclaimer")
    if trial.expectation is not None:
        _,kind,match,count,missing,failed,not_run=trial.expectation
        for key,value in [("record_kind",kind),("artifact_match",match),("passed",count)]:
            if out[key]!=value:
                errs.append(f"{key} mismatch")
        for key,value in [("missing",missing),("failed",failed),("not_run",not_run)]:
            if isinstance(out[key],list) and all(isinstance(v,str) for v in out[key]) and sorted(out[key])!=value:
                errs.append(f"{key} mismatch")
    return errs

def run_case(script,root,tr,idx):
    case=root / f"case-{idx:04d}"
    case.mkdir()
    path=case/(MARKER+".json")
    try:
        if tr.special=="directory":
            path.mkdir()
        elif tr.special=="missing":
            pass
        elif tr.special in ("symlink","dangling_symlink"):
            target=case/"synthetic-target.json"
            if tr.special=="symlink":
                target.write_bytes(tr.payload)
            try:
                path.symlink_to(target)
            except (NotImplementedError,OSError):
                return {"name":tr.name,"category":tr.category,"skip":"symlink capability unavailable"}
        elif tr.special=="fifo":
            if not hasattr(os,"mkfifo"):
                return {"name":tr.name,"category":tr.category,"skip":"FIFO capability unavailable"}
            os.mkfifo(path)
        elif tr.special=="stdin":
            pass
        else:
            path.write_bytes(tr.payload if tr.payload is not None else b"")
        sep=chr(92)
        explicit_paths = {
            "double_slash_absolute": "/" + str(path),
            "triple_slash_absolute": "//" + str(path),
            "unc_backslash": sep*2+"example.invalid"+sep+"fixture"+sep+MARKER,
            "unc_device_question": sep*2+"?"+sep+"fixture"+sep+MARKER,
            "unc_device_dot": sep*2+"."+sep+"fixture"+sep+MARKER,
            "mixed_slash_backslash": "/"+sep+MARKER,
            "mixed_backslash_slash": sep+"/"+MARKER,
            "uri_file": "file://fixture/"+MARKER,
            "uri_https": "https://example.invalid/"+MARKER,
            "uri_custom": "qa+local.test://fixture/"+MARKER,
            "uri_backslash": "file:"+sep*2+"fixture"+sep+MARKER,
        }
        if tr.special in explicit_paths and os.name=="posix":
            spelling=explicit_paths[tr.special]
            # A relative POSIX interpretation is wholly inside the test dir.
            # Double-slash absolute variants already address our synthetic fixture.
            if not spelling.startswith("/"):
                synthetic=case/spelling
                synthetic.parent.mkdir(parents=True,exist_ok=True)
                synthetic.write_bytes(tr.payload)
        if tr.args is not None:
            argv=[str(path) if v=="{file}" else v for v in tr.args]
        elif tr.special=="stdin":
            argv=["-","--json"]
        elif tr.special in explicit_paths:
            argv=[explicit_paths[tr.special],"--json"]
        elif tr.special=="relative_path":
            argv=[path.name,"--json"]
        else:
            argv=[str(path)] + (["--json"] if tr.mode=="json" else [])
        names_before=sorted(x.name for x in case.iterdir())
        file_before=(path.read_bytes() if tr.special is None else None)
        completed=subprocess.run(
            [sys.executable,str(script),*argv],
            cwd=case,
            input=(tr.payload if tr.special=="stdin" else b""),
            capture_output=True, timeout=5,
        )
        completed.stdout=completed.stdout.decode("utf-8","replace")
        completed.stderr=completed.stderr.decode("utf-8","replace")
        errs=validate_result(tr,completed,path)
        if sorted(x.name for x in case.iterdir()) != names_before:
            errs.append("unexpected filesystem entry created or removed")
        if file_before is not None and (not path.exists() or not stat.S_ISREG(path.lstat().st_mode) or path.read_bytes()!=file_before):
            errs.append("input file mutated")
        result={"name":tr.name,"category":tr.category,"expected_exit":tr.expected_status,"actual_exit":completed.returncode}
        if errs:
            result["errors"]=errs
        else:
            if tr.mode=="json" and completed.stdout:
                try:
                    parsed=json.loads(completed.stdout)
                    if isinstance(parsed,dict):
                        result["diagnostic"]=parsed.get("diagnostic")
                        result["disclaimer"]=parsed.get("disclaimer")
                except Exception:
                    pass
        return result
    except subprocess.TimeoutExpired:
        return {"name":tr.name,"category":tr.category,"expected_exit":tr.expected_status,"errors":["timeout"]}
    except (OSError,ValueError) as e:
        return {"name":tr.name,"category":tr.category,"expected_exit":tr.expected_status,"errors":[f"QA harness error: {type(e).__name__}"]}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("script",type=Path)
    p.add_argument("--report",type=Path,default=Path(__file__).parent/"report.json")
    p.add_argument("--jobs",type=int,default=4)
    p.add_argument("--filter",default="")
    p.add_argument("--expected-sha")
    a=p.parse_args()
    script=a.script.resolve()
    assert script.is_file(),script
    initial_sha=hashlib.sha256(script.read_bytes()).hexdigest()
    if a.expected_sha is not None:
        assert initial_sha==a.expected_sha,"checker SHA before QA differs from pinned SHA"
    trials=build_trials()
    if a.filter: trials=[x for x in trials if re.search(a.filter,x.name)]
    start=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="review-qa-",dir=Path(__file__).resolve().parent) as tmp:
        root=Path(tmp)
        with ThreadPoolExecutor(max_workers=a.jobs) as pool:
            results=list(pool.map(lambda q:run_case(script,root,q[1],q[0]),enumerate(trials)))
    fail=[r for r in results if r.get("errors")]
    skip=[r for r in results if r.get("skip")]
    final_sha=hashlib.sha256(script.read_bytes()).hexdigest()
    assert final_sha==initial_sha,"checker bytes changed during QA"
    summary={
        "total":len(results),"passed":len(results)-len(fail)-len(skip),"failed":len(fail),"skipped":len(skip),
        "elapsed_seconds":round(time.monotonic()-start,3),
        "categories":dict(collections.Counter(r["category"] for r in results)),
        "expected_exits":dict(collections.Counter(str(r.get("expected_exit")) for r in results if not r.get("skip"))),
        "diagnostics":sorted({str(r.get("diagnostic")) for r in results if "diagnostic" in r}),
        "disclaimers":sorted({str(r.get("disclaimer")) for r in results if "disclaimer" in r}),
        "script_sha256":final_sha,
        "script_sha256_before":initial_sha,
        "harness_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "failures":fail,"skips":skip,
    }
    a.report.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return bool(fail)

if __name__=="__main__":
    raise SystemExit(main())

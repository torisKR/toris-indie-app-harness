#!/usr/bin/env python3
"""Independent offline black-box acceptance checks.

All records are invented fixtures. Inputs are local normalized notices, not
authenticated Google/Apple events, live ownership, publication or review status.
No third-party packages or network required.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

FIELDS = ("id", "thread_id", "kind", "app_id", "version", "submission_id")
UPDATE = "play_update_live"
RATING = "play_rating_live"
ISSUE = "ios_review_issue"
APPROVED = "ios_review_approved"
PACKAGE_A = "com.example.alpha"
PACKAGE_B = "org.example.beta"
PACKAGE_C = "net.example.gamma"
APPLE_A = "9000000001"
APPLE_B = "9000000002"
SUB_A = "demo-submission-a"
SUB_B = "demo-submission-b"
SENTINEL = "SYNTHETIC_DO_NOT_ECHO_NOTICE_9153"
LIMITS = dict.fromkeys(("transfer_completion", "installed_version", "rollout", "ios_public", "review_reason"), "not_evaluated")
SUMMARY_FIELDS = (
    "unique_notices", "play_update_notices", "play_rating_notices",
    "ios_review_issue_notices", "ios_review_approval_notices",
    "distinct_ios_issue_submissions", "distinct_ios_approved_submissions",
)
CASES = []


def notice(i, kind=UPDATE, app_id=PACKAGE_A, version=None, submission_id=None, thread="demo-thread"):
    return dict(id=f"demo-notice-{i}", thread_id=thread, kind=kind,
                app_id=app_id, version=version, submission_id=submission_id)


def ios(i, kind=ISSUE, app=APPLE_A, version="1.0", sub=SUB_A, thread="demo-thread"):
    return notice(i, kind, app, version, sub, thread)


def doc(records, **extras):
    return {"schema_version": 1, "notices": records, **extras}


def enc(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def play_row(app, updates, ratings):
    return dict(app_id=app, update_notices=updates, rating_notices=ratings)


def ios_row(app, version, sub, issues, approvals):
    return dict(app_id=app, version=version, submission_id=sub,
                issue_notices=issues, approval_notices=approvals)


def expected(counts, play=(), apple=()):
    """Explicit independent expected summary and records, not notice-processing implementation."""
    return dict(schema_version=1, summary=dict(zip(SUMMARY_FIELDS, counts)),
                play_apps=list(play), ios_submissions=list(apple), limits=LIMITS)


def valid(name, records, exp, *, raw=False):
    CASES.append((name, records if raw else enc(doc(records)), 0, exp, False))


def invalid(name, obj, *, raw=False, secret=False):
    CASES.append((name, obj if raw else enc(obj), 2, None, secret))


# Valid scenarios. One shared conversation, distinct message IDs/packages.
valid("single-update", [notice(1)], expected((1,1,0,0,0,0,0), [play_row(PACKAGE_A,1,0)]))
valid("single-rating-not-public-update", [notice(1,RATING)], expected((1,0,1,0,0,0,0), [play_row(PACKAGE_A,0,1)]))
valid("shared-thread-three-distinct-updates", [notice(1,UPDATE,PACKAGE_B),notice(2,UPDATE,PACKAGE_A),notice(3,UPDATE,PACKAGE_C)],
      expected((3,3,0,0,0,0,0), [play_row(PACKAGE_A,1,0),play_row(PACKAGE_C,1,0),play_row(PACKAGE_B,1,0)]))
valid("same-thread-rating-and-update-not-pooled", [notice(1,RATING),notice(2,UPDATE)],
      expected((2,1,1,0,0,0,0), [play_row(PACKAGE_A,1,1)]))
valid("same-package-two-distinct-update-notices-not-two-apps", [notice(1),notice(2)],
      expected((2,2,0,0,0,0,0), [play_row(PACKAGE_A,2,0)]))
valid("same-package-across-threads", [notice(1),notice(2,RATING,thread="another-thread")],
      expected((2,1,1,0,0,0,0), [play_row(PACKAGE_A,1,1)]))
valid("distinct-messages-identical-body", [notice(1),notice(2),notice(3)],
      expected((3,3,0,0,0,0,0), [play_row(PACKAGE_A,3,0)]))
valid("repeated-id-noop", [notice(1),notice(2,RATING),copy.deepcopy(notice(1)),copy.deepcopy(notice(2,RATING))],
      expected((2,1,1,0,0,0,0), [play_row(PACKAGE_A,1,1)]))
reordered = dict(reversed(list(notice(1).items())))
valid("same-id-reordered-object-keys-noop", [notice(1),reordered],
      expected((1,1,0,0,0,0,0), [play_row(PACKAGE_A,1,0)]))
valid("only-ios-issue", [ios(1)], expected((1,0,0,1,0,1,0), apple=[ios_row(APPLE_A,"1.0",SUB_A,1,0)]))
valid("only-ios-approval-not-public-proof", [ios(1,APPROVED)], expected((1,0,0,0,1,0,1), apple=[ios_row(APPLE_A,"1.0",SUB_A,0,1)]))
valid("same-ios-submission-multiple-issue-notices", [ios(1),ios(2,thread="demo-other-thread"),ios(3),copy.deepcopy(ios(1))],
      expected((3,0,0,3,0,1,0), apple=[ios_row(APPLE_A,"1.0",SUB_A,3,0)]))
valid("same-ios-submission-multiple-approval-notices", [ios(1,APPROVED),ios(2,APPROVED)],
      expected((2,0,0,0,2,0,1), apple=[ios_row(APPLE_A,"1.0",SUB_A,0,2)]))
for name, sequence in (("issue-before-approval", [ios(1),ios(2,APPROVED)]),("approval-before-issue", [ios(2,APPROVED),ios(1)])):
    valid(name, sequence, expected((2,0,0,1,1,1,1), apple=[ios_row(APPLE_A,"1.0",SUB_A,1,1)]))
valid("same-app-distinct-submissions", [ios(1,sub=SUB_B),ios(2)],
      expected((2,0,0,2,0,2,0), apple=[ios_row(APPLE_A,"1.0",SUB_A,1,0),ios_row(APPLE_A,"1.0",SUB_B,1,0)]))
valid("different-versions-lexical-not-semver-order", [ios(1,version="2.0",sub=SUB_B),ios(2,version="10.0",sub=SUB_A)],
      expected((2,0,0,2,0,2,0), apple=[ios_row(APPLE_A,"10.0",SUB_A,1,0),ios_row(APPLE_A,"2.0",SUB_B,1,0)]))
valid("different-ios-apps-sorted", [ios(1,app=APPLE_B,sub=SUB_B),ios(2)],
      expected((2,0,0,2,0,2,0), apple=[ios_row(APPLE_A,"1.0",SUB_A,1,0),ios_row(APPLE_B,"1.0",SUB_B,1,0)]))
valid("single-segment-and-three-segment-ios-version", [ios(1,version="1"),ios(2,version="1.0.2",sub=SUB_B)],
      expected((2,0,0,2,0,2,0), apple=[ios_row(APPLE_A,"1",SUB_A,1,0),ios_row(APPLE_A,"1.0.2",SUB_B,1,0)]))
valid("mixed-evidence-same-thread", [ios(1,app=APPLE_B,sub=SUB_B,kind=APPROVED),notice(2,UPDATE,PACKAGE_B),ios(3),notice(4,RATING),notice(5),ios(6),ios(7,APPROVED),notice(2,UPDATE,PACKAGE_B)],
      expected((7,2,1,2,2,1,2), [play_row(PACKAGE_A,1,1),play_row(PACKAGE_B,1,0)],
               [ios_row(APPLE_A,"1.0",SUB_A,2,1),ios_row(APPLE_B,"1.0",SUB_B,0,1)]))

# All conflicting duplicates fail closed even after legal unrelated records.
for label, first, last in (
    ("kind",notice(1),notice(1,RATING)),
    ("thread",notice(1),notice(1,thread="other-thread")),
    ("package",notice(1),notice(1,app_id=PACKAGE_B)),
    ("platform-via-kind",notice(1),ios(1)),
    ("ios-version",ios(1),ios(1,version="2.0")),
    ("ios-submission-id",ios(1),ios(1,sub=SUB_B)),
    ("ios-app-id",ios(1),ios(1,app=APPLE_B)),
):
    invalid("conflicting-global-id-" + label, doc([first, notice(55), last]))
invalid("submission-id-shared-across-apps",doc([ios(1),ios(2,app=APPLE_B)]))
invalid("submission-id-shared-across-versions",doc([ios(1),ios(2,version="2.0")]))
invalid("submission-id-conflict-across-issue-approval",doc([ios(1),ios(2,APPROVED,app=APPLE_B)]))
invalid("invalid-final-record-no-partial-report",doc([notice(1),ios(2),notice(3,"transfer_completed")]))
for kind in ("public_update","transfer_completed","ios_public","ios_rejected","play_rollout","play_review_approved",SENTINEL):
    invalid("unsupported-kind-"+kind, doc([notice(1,kind)]), secret=(kind==SENTINEL))

# Exact schema. Strict object-only and string-only deserialization.
for value in (None, [], 1, "schema", True):
    invalid("root-not-object-"+type(value).__name__,value)
for version in (0,2,-1,True,1.0,"1",None,{},[]):
    invalid("bad-schema-version-"+repr(version),{"schema_version":version,"notices":[notice(1)]})
invalid("missing-schema-version",{"notices":[notice(1)]})
invalid("missing-notices",{"schema_version":1})
invalid("empty-notices",doc([]))
for value in (None,True,1,"record",{}):
    invalid("notices-not-array-"+type(value).__name__,doc(value))
for value in (None,True,1,"record",[]):
    invalid("notice-not-object-"+type(value).__name__,doc([value]))
invalid("unknown-root-field",doc([notice(1)],**{SENTINEL:True}),secret=True)
invalid("unknown-notice-field",doc([dict(notice(1),**{SENTINEL:True})]),secret=True)
for field in FIELDS:
    x=notice(1); del x[field]
    invalid("missing-play-notice-field-"+field,doc([x]))
    x=ios(1); del x[field]
    invalid("missing-ios-notice-field-"+field,doc([x]))
    for val in (False,123,{},[]):
        x=notice(1);x[field]=val
        invalid("wrong-play-notice-field-type-"+field+"-"+type(val).__name__,doc([x]))
        x=ios(1);x[field]=val
        invalid("wrong-ios-notice-field-type-"+field+"-"+type(val).__name__,doc([x]))
    if field not in ("version","submission_id"):
        x=notice(1);x[field]=None
        invalid("null-required-play-field-"+field,doc([x]))
    x=ios(1);x[field]=None
    invalid("null-required-ios-field-"+field,doc([x]))
for field in ("id","thread_id","app_id"):
    for val in (""," ","\n","\u001b","bad/id","é"):
        x=notice(1);x[field]=val
        invalid("invalid-play-identity-"+field+"-"+repr(val),doc([x]))
for field in ("version","submission_id"):
    for val in ("","1.0","null"):
        x=notice(1);x[field]=val
        invalid("play-null-required-field-"+field+"-"+repr(val),doc([x]))
for val in ("", "0", "-1", "+1", "0.5", " 12", "123x", "１２３", PACKAGE_A):
    invalid("invalid-ios-app-id-"+repr(val),doc([ios(1,app=val)]))
for val in ("", ".1", "1.", "1..0", "1.2.3.4", "1.2-beta", "v1.2", "-1", " 1.0", "1e2","１.０"):
    invalid("invalid-ios-app-version-"+repr(val),doc([ios(1,version=val)]))
for val in ("", " ", ".", "/x","hello world","한글","\u001bsub","a\nb"):
    invalid("invalid-ios-submission-id-"+repr(val),doc([ios(1,sub=val)]))
for val in ("example","com..example","com.example.","com.1example","com.example-dash","com._example",APPLE_A):
    invalid("invalid-android-package-"+repr(val),doc([notice(1,app_id=val)]))
invalid("root-positional-struct-array",[1,[notice(1)]])
invalid("notice-positional-struct-array",doc([[notice(1)[k] for k in FIELDS]]))
invalid("mixed-object-positional-notice-array",doc([notice(1),[notice(2)[k] for k in FIELDS]]))
for base in (notice(1),ios(1)):
    x=copy.deepcopy(base);x["kind"]={base["kind"]:None}
    invalid("tagged-kind-map-"+base["kind"],doc([x]))
    x=copy.deepcopy(base);x["kind"]=[base["kind"]]
    invalid("kind-array-"+base["kind"],doc([x]))
invalid("trailing-garbage",enc(doc([notice(1)]))+b" {}",raw=True)
invalid("truncated-json",enc(doc([notice(1)]))[:-2],raw=True)
invalid("invalid-utf8",b'{"schema_version":1,"notices":["\xff"]}',raw=True)
invalid("empty-document",b"",raw=True)
invalid("duplicate-root-key",b'{"schema_version":1,"schema_version":1,"notices":'+enc([notice(1)])+b'}',raw=True)
invalid("duplicate-notices-root-key",b'{"schema_version":1,"notices":'+enc([notice(1)])+b',"notices":'+enc([notice(1)])+b'}',raw=True)
for field in FIELDS:
    raw_record=enc(notice(1))[:-1]+b","+enc(field)+b":"+enc(notice(1)[field])+b"}"
    invalid("duplicate-notice-key-"+field,b'{"schema_version":1,"notices":['+raw_record+b']}',raw=True)
invalid("escaped-duplicate-key", b'{"schema_version":1,"sch\\u0065ma_version":1,"notices":'+enc([notice(1)])+b'}',raw=True)

# Resource caps independent from deduplication and whitespace trimming.
tiny = dict(id="m",thread_id="t",kind=UPDATE,app_id="a.b",version=None,submission_id=None)
small = enc(doc([tiny]))
valid("exact-byte-cap",small+b" "*(1024*1024-len(small)),expected((1,1,0,0,0,0,0),[play_row("a.b",1,0)]),raw=True)
invalid("exceeds-byte-cap",small+b" "*(1024*1024+1-len(small)),raw=True)
# At compact encoding this particular event must remain below 1 MiB; otherwise
# test only the event count separately in the security probe.
smallest = dict(id="m",thread_id="t",kind=RATING,app_id="a.b",version=None,submission_id=None)
raw10k=enc(doc([smallest]*10000)); raw10001=enc(doc([smallest]*10001))
if len(raw10001) <= 1024*1024:
    valid("exact-raw-notice-count-cap",raw10k,expected((1,0,1,0,0,0,0),[play_row("a.b",0,1)]),raw=True)
    invalid("exceeds-raw-notice-count-cap-even-duplicates",raw10001,raw=True)


def fingerprint(path):
    stat=path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(),stat.st_size,stat.st_mtime_ns


def strict_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError("duplicate key in output JSON")
        result[key]=value
    return result


def assert_output_shape(data):
    assert type(data) is dict and set(data)=={"schema_version","summary","play_apps","ios_submissions","limits"}, data
    assert type(data["schema_version"]) is int and data["schema_version"]==1,data
    assert type(data["summary"]) is dict and set(data["summary"])==set(SUMMARY_FIELDS),data
    assert all(type(n) is int and n>=0 for n in data["summary"].values()),data
    assert type(data["play_apps"]) is list and type(data["ios_submissions"]) is list and type(data["limits"]) is dict,data
    assert data["limits"]==LIMITS,data
    for row in data["play_apps"]:
        assert type(row) is dict and set(row)=={"app_id","update_notices","rating_notices"},row
        assert type(row["app_id"]) is str,row
        assert all(type(row[k]) is int and row[k]>=0 for k in ("update_notices","rating_notices")),row
    for row in data["ios_submissions"]:
        assert type(row) is dict and set(row)=={"app_id","version","submission_id","issue_notices","approval_notices"},row
        assert all(type(row[k]) is str for k in ("app_id","version","submission_id")),row
        assert all(type(row[k]) is int and row[k]>=0 for k in ("issue_notices","approval_notices")),row


def run_case(binary, case, directory):
    name,payload,rc,want,secret=case
    path=directory/"synthetic-notices.json"
    path.write_bytes(payload)
    before=fingerprint(path)
    command=[str(binary),"summarize",str(path),"--json"]
    first=subprocess.run(command,capture_output=True,timeout=15)
    assert fingerprint(path)==before,"first invocation changed input"
    second=subprocess.run(command,capture_output=True,timeout=15)
    assert fingerprint(path)==before,"second invocation changed input"
    first_tuple=(first.returncode,first.stdout,first.stderr)
    assert first_tuple==(second.returncode,second.stdout,second.stderr),"nondeterministic repeat status/output"
    assert first.returncode==rc,f"expected exit {rc}, got {first.returncode}: {first.stdout[:400]!r} {first.stderr[:400]!r}"
    if secret:
        assert SENTINEL.encode() not in first.stdout+first.stderr,"synthetic untrusted field or value leaked"
    if rc==2:
        assert not first.stdout,"malformed input emitted partial/stdout report"
    else:
        assert not first.stderr,"valid input unexpectedly emitted stderr"
        data=json.loads(first.stdout.decode("utf-8"),object_pairs_hook=strict_object)
        assert_output_shape(data)
        assert data==want,f"expected {want!r}; got {data!r}"
    return first_tuple


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary",type=Path)
    cli.add_argument("--report",type=Path)
    args=cli.parse_args()
    binary=args.binary.resolve(strict=True)
    failures=[]
    with tempfile.TemporaryDirectory(prefix="notice-qa-") as tmp:
        for case in CASES:
            name=case[0]
            try:
                run_case(binary,case,Path(tmp))
            except (AssertionError, ValueError, OSError, subprocess.SubprocessError) as exc:
                print("FAIL",name,str(exc))
                failures.append({"case":name,"expected_exit":case[2],"input_bytes":len(case[1]),
                                 "input_sha256":hashlib.sha256(case[1]).hexdigest(),"error":str(exc)})
            else:
                print("PASS",name)
    report={"cases":len(CASES),"passed":len(CASES)-len(failures),"failed":len(failures),"failures":failures,
            "valid_cases":sum(c[2]==0 for c in CASES),"invalid_cases":sum(c[2]==2 for c in CASES),
            "binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(),
            "runner_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "notes":"All fixtures invented. Each case runs twice and checks exact exit/stdout/stderr determinism and input SHA256, size and mtime. No actual Google/Apple data used."}
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if args.report:
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return bool(failures)


if __name__=="__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Seeded model-generated synthetic evidence and conflicts (offline only)."""
import random
import tempfile
import pathlib
import sys
from probe import Probe, notice, payload, KINDS, LIMITS

SEED=2026122902
N=100

def create_case(rng,i):
    ns=[]; play=[]; ios=[]; uid=0
    def factory(**kw):
        nonlocal uid
        uid += 1
        return notice(id=f"case{i}-message{uid}",thread=f"thread-{rng.randrange(3)}",**kw)
    for g in range(rng.randint(1,5)):
        app=f"com.example.case{i}.game{g}"
        update=rng.randint(0,4); rating=rng.randint(0,3)
        if not update+rating: rating=1
        ns.extend(factory(kind=KINDS[0],app=app) for _ in range(update))
        ns.extend(factory(kind=KINDS[1],app=app) for _ in range(rating))
        play.append({"app_id":app,"update_notices":update,"rating_notices":rating})
    for g in range(rng.randint(1,6)):
        app=str(901100000+i*10+g%2)
        version=rng.choice(["1","10","1.0","2.3.4"])
        sub=f"case{i}-demo-sub{g}"
        issue=rng.randint(0,4); approval=rng.randint(0,3)
        if not issue+approval: issue=1
        ns.extend(factory(kind=KINDS[2],app=app,version=version,sub=sub) for _ in range(issue))
        ns.extend(factory(kind=KINDS[3],app=app,version=version,sub=sub) for _ in range(approval))
        ios.append({"app_id":app,"version":version,"submission_id":sub,"issue_notices":issue,"approval_notices":approval})
    expected={"schema_version":1,"summary":{"unique_notices":uid,
        "play_update_notices":sum(x["update_notices"] for x in play),
        "play_rating_notices":sum(x["rating_notices"] for x in play),
        "ios_review_issue_notices":sum(x["issue_notices"] for x in ios),
        "ios_review_approval_notices":sum(x["approval_notices"] for x in ios),
        "distinct_ios_issue_submissions":sum(x["issue_notices"]>0 for x in ios),
        "distinct_ios_approved_submissions":sum(x["approval_notices"]>0 for x in ios),
    }, "play_apps":sorted(play,key=lambda x:x["app_id"]),
       "ios_submissions":sorted(ios,key=lambda x:(x["app_id"],x["version"],x["submission_id"])),
       "limits":LIMITS}
    replay=list(ns)
    replay.extend(rng.choice(ns) for _ in range(rng.randint(0,len(ns))))
    rng.shuffle(replay)
    return ns,replay,expected

def main():
    if len(sys.argv)!=3:
        print("usage: property_probe.py BINARY OUTPUT_JSON",file=sys.stderr);return 2
    rng=random.Random(SEED)
    with tempfile.TemporaryDirectory(prefix="notice-property-") as td:
        p=Probe(sys.argv[1],td)
        for i in range(N):
            ns,replay,expected=create_case(rng,i)
            p.run(f"seeded valid mixed notices #{i}",payload(replay),0,expected,repeat=i%25==0)
            p.run(f"reordered notices same report #{i}",payload(list(reversed(replay))),0,expected)
            victim=rng.choice(ns)
            conflict=dict(victim,thread_id="unrelated-thread")
            p.run(f"global notice ID conflict thread #{i}",payload(replay+[conflict]),2)
            ios=rng.choice([n for n in ns if n["kind"].startswith("ios_")])
            conflict=dict(ios,id=f"conflict-{i}",app_id="990000001")
            p.run(f"submission identity cross-app conflict #{i}",payload(replay+[conflict]),2)
            conflict=dict(ios,id=f"conflict-{i}",version="999.1")
            p.run(f"submission identity cross-version conflict #{i}",payload(replay+[conflict]),2)
        return int(p.emit(sys.argv[2]))
if __name__=="__main__":
    raise SystemExit(main())

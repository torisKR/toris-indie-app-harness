#!/usr/bin/env python3
"""Seeded synthetic interleaving/identity mutation probes; no production data."""
import random
import tempfile
import pathlib
import sys
from probe import Prober, CHECKS, summary, ev, data

SEED = 20261229
N = 100


def records(rng, case):
    # Expected outcomes derived directly from each generated group's prefix
    # and sampled checklist rather than replaying the event-state algorithm.
    groups=[]
    expected=[]
    for n in range(rng.randint(1,5)):
        pkg=f"com.example.synthetic{n%2}"
        batch=f"case{case}-batch{n//2}"
        phase=rng.choice(["requested","accepted","completed","verified"])
        if phase=="requested":
            kinds=["requested"]; checked=[]
        elif phase=="accepted":
            kinds=["requested","accepted"]; checked=[]
        elif phase=="completed":
            checked=rng.sample(CHECKS,rng.randrange(len(CHECKS)))
            kinds=["requested","accepted","completed",*checked]
        else:
            checked=rng.sample(CHECKS,len(CHECKS))
            kinds=["requested","accepted","completed",*checked]
        group=[ev(f"event{case}-{n}-{i}", k,batch,pkg) for i,k in enumerate(kinds)]
        groups.append(group)
        expected.append(summary(batch,pkg,phase,[c for c in CHECKS if c not in checked]))
    rng.shuffle(groups)
    ordered=[]
    while groups:
        n=rng.randrange(len(groups))
        item=groups[n].pop(0)
        ordered.append(item)
        # Emit an earlier identical event again; global idempotency should
        # survive interleaving and preserve grouping.
        if rng.random()<.25:
            ordered.append(rng.choice(ordered))
        if not groups[n]:
            groups.pop(n)
    expected.sort(key=lambda s:(s["batch_id"],s["package"]))
    expected_code=0 if all(s["state"]=="verified" for s in expected) else 1
    return ordered,expected,expected_code


def main():
    if len(sys.argv)!=3:
        print("usage: property_probe.py BINARY OUTPUT_JSON",file=sys.stderr);return 2
    rng=random.Random(SEED)
    with tempfile.TemporaryDirectory(prefix="transfer-property-",dir=pathlib.Path(__file__).parent) as td:
        p=Prober(sys.argv[1],td)
        for case in range(N):
            events,expected,code=records(rng,case)
            p.run(f"valid interleaved identity #{case}",data(events),code,expected,
                  same_twice=(case%25==0))
            # Add conflicting event ID; conflict must remain error even when
            # all target groups were previously verified.
            victim=rng.choice(events)
            mut=dict(victim,batch_id="unrelated")
            p.run(f"global ID batch conflict #{case}",data(events+[mut]),2)
            # Generate absent pair with accepted or evidence event, never
            # implicitly create a request or close an existing pair.
            victim=rng.choice(events)
            mut=dict(victim,id=f"mut{case}",batch_id="unrelated",
                     kind=rng.choice(["accepted","completed",*CHECKS]))
            p.run(f"absent pair attempted completion/evidence #{case}",data(events+[mut]),2)
        return int(p.emit(sys.argv[2]))


if __name__=="__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Offline human-output and command-line smoke tests with synthetic data only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from notice_acceptance import doc,enc,notice,ios,UPDATE,RATING,APPROVED,PACKAGE_A,PACKAGE_B,APPLE_A,SUB_A,fingerprint,assert_output_shape


def run(binary,args,expected):
    r=subprocess.run([str(binary),*map(str,args)],capture_output=True,timeout=10)
    assert r.returncode==expected,(args,expected,r.returncode,r.stdout[:400],r.stderr[:400])
    if expected==2:
        assert not r.stdout,("invalid invocation emitted stdout",args,r.stdout[:200])
    else:
        assert not r.stderr,("valid invocation emitted stderr",args,r.stderr[:200])
    return r


def main():
    binary=Path(sys.argv[1]).resolve(strict=True)
    checks=0
    with tempfile.TemporaryDirectory(prefix="notice-cli-") as tmp:
        p=Path(tmp)
        f=p/"합성 알림 with spaces.json"
        valid_cases=[
            ("play-update",[notice(1)],(PACKAGE_A,)),
            ("play-rating",[notice(1,RATING)],(PACKAGE_A,)),
            ("ios-issue",[ios(1)],(APPLE_A,"1.0",SUB_A)),
            ("ios-approval",[ios(1,APPROVED)],(APPLE_A,"1.0",SUB_A)),
            ("mixed-coexisting-notices",[notice(1),notice(2,RATING,PACKAGE_B),ios(3),ios(4,APPROVED)],(PACKAGE_A,PACKAGE_B,APPLE_A,SUB_A)),
        ]
        for label,records,required in valid_cases:
            f.write_bytes(enc(doc(records)))
            before=fingerprint(f)
            first=run(binary,["summarize",f],0)
            second=run(binary,["summarize",f],0)
            assert (first.returncode,first.stdout,first.stderr)==(second.returncode,second.stdout,second.stderr),label
            assert before==fingerprint(f),"human mode changed input"
            output=first.stdout.decode("utf-8")
            assert all(token in output for token in required), (label,required,output)
            assert "notice" in output.casefold(), output
            # Human rendering must remain clearly scoped to notices, not claim live account/public data.
            print("PASS human", label)
            print(output.strip())
            checks+=1
        records=valid_cases[-1][1]
        f.write_bytes(enc(doc(records)))
        before=fingerprint(f)
        a=run(binary,["summarize",f,"--json"],0)
        assert before==fingerprint(f)
        assert_output_shape(json.loads(a.stdout))
        f.write_bytes(enc(doc(list(reversed(records)))))
        before=fingerprint(f)
        b=run(binary,["summarize",f,"--json"],0)
        assert before==fingerprint(f)
        assert a.stdout==b.stdout,("permutation output differed",a.stdout,b.stdout)
        print("PASS JSON permutation invariant")
        checks+=1
        for args in (
            ["summarize",p/"missing.json","--json"],
            ["summarize",p,"--json"],
            ["summarize",f,"--bad-option"],
            ["summarize",f,"--json","--json"],
            ["summarize"],["wrong-command",f],[],
        ):
            run(binary,args,2)
            checks+=1
        print("PASS",checks,"human/CLI checks")


if __name__=="__main__":
    main()

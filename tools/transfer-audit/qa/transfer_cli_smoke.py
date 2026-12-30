#!/usr/bin/env python3
"""Separate manual-facing CLI smoke checks; no external service calls."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from transfer_acceptance import CHECKS, stage, doc, encoded, fingerprint

def run(binary, arguments, expected):
    call = [str(binary), *map(str, arguments)]
    r = subprocess.run(call, capture_output=True, timeout=10)
    assert r.returncode == expected, (arguments, expected, r.returncode, r.stdout[:400], r.stderr[:400])
    return r

def main():
    binary = Path(sys.argv[1]).resolve(strict=True)
    checks = 0
    with tempfile.TemporaryDirectory(prefix="transfer-cli-") as t:
        p = Path(t)
        for state, events, rc in [
            ("requested",stage(1),1), ("accepted",stage(2),1),
            ("completed",stage(3),1), ("verified",stage(3,CHECKS),0)
        ]:
            f = p / "합성 기록 with spaces.json"
            f.write_bytes(encoded(doc(events)))
            before = fingerprint(f)
            r = run(binary, ["check", f], rc)
            output = r.stdout.decode("utf-8")
            assert state in output.casefold(), (state, output)
            assert "com.example.fixturegame" in output, output
            assert before == fingerprint(f), "human mode changed file"
            print("PASS human output", state)
            print(output.strip())
            checks += 1
        run(binary, ["check",p / "does-not-exist.json", "--json"],2)
        checks += 1
        run(binary, ["check",p,"--json"],2)
        checks += 1
        run(binary, ["check",f,"--not-a-real-option"],2)
        checks += 1
        run(binary, ["check"],2)
        checks += 1
        run(binary, ["not-a-command",f],2)
        checks += 1
        print(f"PASS {checks} human/CLI smoke checks")
if __name__ == "__main__":
    main()

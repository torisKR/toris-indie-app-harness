#!/usr/bin/env python3
"""Independent black-box boundary, privacy, and seeded-model checks, synthetic only.

Usage: python3 probe_fee.py /path/to/play-fee-audit [--seed-cases 500] [--label TAG]
No shell use, no real report access. Uses a temporary private path.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import random
import stat
import subprocess
import tempfile
from collections import defaultdict
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Optional

FIELDS = [
    "Package ID", "Buyer Country", "Product Type", "Group ID",
    "First USD 1M Eligible", "Transaction Type", "Fee Description",
    "Merchant Currency", "Amount (Merchant Currency)",
]
BASE = ["a.b", "KR", "One-time product", "00123", "Yes", "Google fee", "APPS_GAMES_PROGRAM", "KRW", "-1.25"]
PRODUCTS = ("Subscription", "One-time product", "Paid app")
TRANSACTIONS = ("Charge", "Google fee", "Tax", "Charge refund", "Google fee refund",
                "Charge rebill", "Tax rebill", "Google fee rebill", "Adjustment")
KNOWN_FEES = ("SUBSCRIPTIONS", "NEW_INSTALL", "EXTERNAL_WEB_LINK", "APPS_GAMES_PROGRAM",
              "APPS_GAMES_PROGRAM_NEW_INSTALL", "MEDIA_PARTNERSHIPS")
FEE_TX = {"Google fee", "Google fee refund", "Google fee rebill"}
LIMITS = {key:"not_evaluated" for key in ("fee_rate", "eligibility", "install_cohort", "payout", "tax", "currency_conversion")}
SENTINEL = "ZZZ_SYNTHETIC_PRIVATE_CANARY_9FN4Z"
SECRET_FIELDS = ("Description", "Buyer Postcode", "Product Title")
MAX_BYTES = 1024 * 1024


def serialize(rows, headers=FIELDS, line_ending="\n", bom=False, quoting=csv.QUOTE_MINIMAL):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator=line_ending, quoting=quoting)
    writer.writerow(headers)
    writer.writerows(rows)
    return (b"\xef\xbb\xbf" if bom else b"") + out.getvalue().encode("utf-8")


def model(rows):
    """Independent expectation based on logical record tuples before CSV serialization."""
    count = 0
    review_count = 0
    blanks = 0
    grouped = defaultdict(lambda: [0, Decimal(0), False])
    with localcontext() as ctx:
        ctx.prec = 80
        for package, country, product, group, eligible, txn, fee, currency, amount in rows:
            key = (package, country, product, group or None,
                   {"Yes":"yes", "No":"no", "":"unknown"}[eligible],
                   txn, fee or None, currency)
            review = product not in PRODUCTS or txn not in TRANSACTIONS or (
                fee != "" and fee not in KNOWN_FEES) or (group == "" and eligible != "")
            count += 1
            review_count += int(review)
            blanks += int(txn in FEE_TX and fee == "")
            grouped[key][0] += 1
            grouped[key][1] += Decimal(amount)
            grouped[key][2] = review
        # Python represents None differently to Rust Option; explicitly order null before text.
        def order(item):
            key = item[0]
            return tuple((v is not None, v or "") for v in key)
        output = []
        for k, (n, exact, review) in sorted(grouped.items(), key=order):
            if exact == 0:
                exact = Decimal(0)
            output.append(dict(
                package=k[0], buyer_country=k[1], product_type=k[2], group_id=k[3],
                first_usd_1m_eligible=k[4], transaction_type=k[5], fee_description=k[6],
                merchant_currency=k[7], row_count=n,
                amount=format(exact, ".6f"), review_required=review,
            ))
        return 1 if review_count else 0, dict(
            schema_version=1, row_count=count, review_row_count=review_count,
            blank_fee_description_rows=blanks, groups=output, limitations=LIMITS,
        )


class Suite:
    def __init__(self, binary, root):
        self.binary = str(binary)
        self.root = root
        self.stats = defaultdict(lambda:[0,0])
        self.failures = []
        self.cases = 0
        self.run_count = 0
        self.path = root / "input.csv"

    def execute(self, path=None, args=None):
        argv = args if args is not None else ["summarize", str(path or self.path), "--json"]
        self.run_count += 1
        return subprocess.run([self.binary, *argv], capture_output=True, timeout=5, check=False)

    def record(self, label, category, fn):
        self.cases += 1
        try:
            fn()
            self.stats[category][0] += 1
        except (AssertionError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            self.stats[category][1] += 1
            self.failures.append((category, label, str(exc)[:400]))

    def snapshot(self):
        s = self.path.stat()
        return (hashlib.sha256(self.path.read_bytes()).hexdigest(), s.st_size, s.st_mtime_ns, stat.S_IMODE(s.st_mode))

    def valid(self, label, data, rows, category="valid", deterministic=False, human=False):
        expect_rc, expected = model(rows)
        def test():
            self.path.write_bytes(data)
            before = self.snapshot()
            r = self.execute()
            assert r.returncode == expect_rc, f"rc={r.returncode}; expected={expect_rc}; stderr={r.stderr[:180]!r}"
            assert not r.stderr, f"unexpected diagnostic {r.stderr[:200]!r}"
            assert r.stdout.endswith(b"\n"), "missing JSON newline"
            actual = json.loads(r.stdout)
            assert actual == expected, f"JSON mismatch: expected {repr(expected)[:200]} got {repr(actual)[:200]}"
            assert SENTINEL.encode() not in r.stdout, "private ignored-column value echoed"
            if deterministic:
                r2 = self.execute()
                assert (r2.returncode, r2.stdout, r2.stderr) == (r.returncode, r.stdout, r.stderr), "nondeterministic repeat"
            if human:
                h = self.execute(args=["summarize", str(self.path)])
                assert h.returncode == expect_rc, f"human exit {h.returncode} vs {expect_rc}"
                assert SENTINEL.encode() not in h.stdout + h.stderr, "ignored values in human output"
                assert h.stdout.strip(), "empty human report"
            assert before == self.snapshot(), "input changed"
        self.record(label, category, test)

    def invalid(self, label, data, category="invalid", extra_hidden=(), human=False, diagnostic=None):
        def test():
            self.path.write_bytes(data)
            before = self.snapshot()
            variants = (["summarize", str(self.path), "--json"], ["summarize", str(self.path)]) if human else (["summarize", str(self.path), "--json"],)
            for argv in variants:
                r = self.execute(args=argv)
                assert r.returncode == 2, f"rc={r.returncode}, expected 2; stdout={r.stdout[:130]!r}"
                assert r.stdout == b"", f"partial stdout {r.stdout[:150]!r}"
                assert r.stderr.strip(), "no error diagnostic"
                if diagnostic is not None:
                    assert diagnostic in r.stderr, f"expected diagnostic guidance {diagnostic!r}"
                for secret in (SENTINEL.encode(), *extra_hidden):
                    assert secret not in r.stdout + r.stderr, "input data leaked in error"
            assert before == self.snapshot(), "input changed after error"
        self.record(label, category, test)

    def path_invalid(self, label, path):
        def test():
            r = self.execute(path=path)
            assert r.returncode == 2, f"rc={r.returncode}, expected 2"
            assert not r.stdout and r.stderr.strip(), "partial stdout or missing diagnostic"
            assert SENTINEL.encode() not in r.stdout + r.stderr, "path diagnostic leaked canary"
        self.record(label, "filesystem", test)


def mutate(index, values):
    for value in values:
        row = BASE.copy()
        row[index] = value
        yield value, row


def static_cases(s):
    canonical_header = (",".join(FIELDS) + "\n").encode()
    # Basic, all known and reviewed categories, signed accounting and sorting.
    s.valid("baseline", serialize([BASE]), [BASE], deterministic=True, human=True)
    s.valid("header-only", serialize([]), [], deterministic=True, human=True)
    s.valid("header-only-no-terminator", serialize([])[:-1], [])
    s.valid("UTF8-BOM", serialize([BASE], bom=True), [BASE])
    s.valid("CRLF", serialize([BASE], line_ending="\r\n"), [BASE])
    s.valid("no-final-newline", serialize([BASE])[:-1], [BASE])
    s.valid("all-fields-quoted", serialize([BASE], quoting=csv.QUOTE_ALL), [BASE])
    s.valid("mixed-LF-CRLF", canonical_header.replace(b"\n", b"\r\n") + serialize([BASE]).split(b"\n",1)[1], [BASE])
    rows = []
    for i, fee in enumerate((*KNOWN_FEES, "", "FUTURE_SERVICE_FEE")):
        row = BASE.copy(); row[6] = fee; row[8] = str(i); rows.append(row)
    s.valid("known-labels-blank-and-unknown", serialize(rows), rows, deterministic=True, human=True)
    rows = []
    for i, typ in enumerate((*TRANSACTIONS, "User charge", "Google fee partial refund", "New Txn")):
        row = BASE.copy(); row[5] = typ; row[6] = ""; row[8] = f"-{i}.125"; rows.append(row)
    s.valid("transaction-types-and-blank-count", serialize(rows), rows, deterministic=True)
    rows = []
    for group in ("", "000", "0001", "99999999999999999999999999999999"):
        for eligible in ("", "Yes", "No"):
            row = BASE.copy(); row[3] = group; row[4] = eligible; rows.append(row)
    s.valid("exact-group-id-eligibility-lattice", serialize(rows), rows, deterministic=True)
    rows = []
    for fld, vals in [(0, ("a.B_2", "x.y", "a."+"b"*253)), (1, ("AA", "ZZ")), (2, (*PRODUCTS,"Other Type", "_")), (5, ("-","0", "A"*64)), (6, ("0","_"*64, "Z"*64)), (7, ("AAA","ZZZ"))]:
        for val,row in mutate(fld, vals): rows.append(row)
    s.valid("syntactic-bounds-not-country-iso", serialize(rows), rows)
    rows = []
    for val in ("999999999999999999.999999", "-999999999999999999.999999", "000000000000000000.000001", "-0", "-00.000000", "0.000001", "-0.000001", "0", "000000000000000001.999999", "1.2", "1.234567"):
        row=BASE.copy(); row[8] = val; rows.append(row)
    s.valid("exact-decimal-boundaries", serialize(rows), rows, deterministic=True)
    positive = BASE.copy(); positive[8]="999999999999999999.999999"
    negative = BASE.copy(); negative[8]="-999999999999999999.999999"
    s.valid("aggregate-outside-i64-i128-exact-positive", serialize([positive]*10000), [positive]*10000, "limits")
    s.valid("aggregate-outside-i64-i128-exact-negative", serialize([negative]*10000), [negative]*10000, "limits")
    s.valid("negative-zero-canonical", serialize([negative, positive, negative, positive]), [negative, positive,negative,positive])
    s.valid("no-dedup-identical-rows", serialize([BASE]*7), [BASE]*7, deterministic=True)
    rows = []
    for i,row in enumerate([BASE.copy() for _ in range(10)]):
        if i and i <= 8:
            p = i-1; row[p] = ["c.app","US","Subscription","02","No","Adjustment","NEW_INSTALL","USD"][p]
        else:
            row[8] = "0.5"
        rows.append(row)
    s.valid("all-dimension-separation", serialize(rows), rows, deterministic=True)
    review = BASE.copy(); review[2]="X"; review[3]=""; review[4]="No"; review[5]="Future"; review[6]="NOVEL"
    s.valid("multiple-reasons-count-row-once", serialize([review]*3), [review]*3)
    # CSV ignored field quoting, UTF-8 bytes and reordered columns. Field values are synthetic canaries.
    headers = [SECRET_FIELDS[0], *reversed(FIELDS), SECRET_FIELDS[1], SECRET_FIELDS[2]]
    vals = [SENTINEL+', fake "buyer"\nignored\r\n한국', *reversed(BASE), SENTINEL, "blank-but-private"]
    s.valid("quoted-extra-fields-and-reordered-headers", serialize([vals],headers,line_ending="\r\n",bom=True), [BASE], deterministic=True,human=True)
    # csv.writer minimal quoting uses lineterminator to determine quote characters; force quotes for LF/CRLF.
    s.valid("multiline-ignored-LF", serialize([BASE+["a\nb"]],FIELDS+["Description"],quoting=csv.QUOTE_ALL), [BASE])
    s.valid("multiline-ignored-CRLF", serialize([BASE+["a\r\nb"]],FIELDS+["Description"],line_ending="\r\n"), [BASE])
    s.valid("last-extra-empty", serialize([BASE+[""]],FIELDS+["Description"]), [BASE])
    s.valid("extra-header-quoted-comma", serialize([BASE+[""]],FIELDS+["Extra, Name"]), [BASE])
    # Boundary cases: exact 10000 rows; 10001 must fail, even repeated rows.
    minimal = ["a.b","AA","Paid app","","","Charge","","AAA","1"]
    s.valid("rows-exact-10000", serialize([minimal]*10000), [minimal]*10000, "limits")
    s.invalid("rows-10001", serialize([minimal]*10001), "limits")
    s.valid("columns-exact-128", serialize([BASE+[""]*119],FIELDS+[f"Extra{i}" for i in range(119)]), [BASE], "limits")
    s.invalid("columns-129", serialize([BASE+[""]*120],FIELDS+[f"Extra{i}" for i in range(120)]), "limits")
    s.valid("field-4096-ascii", serialize([BASE+["x"*4096]],FIELDS+["Description"]), [BASE], "limits")
    s.invalid("field-4097-ascii", serialize([BASE+["x"*4097]],FIELDS+["Description"]), "limits")
    s.valid("field-4096-UTF8-bytes", serialize([BASE+["가"*1365+"x"]],FIELDS+["Description"]), [BASE], "limits")
    s.invalid("field-4097-UTF8-bytes", serialize([BASE+["가"*1365+"xy"]],FIELDS+["Description"]), "limits")
    s.valid("field-4096-CRLF-decoded", serialize([BASE+["a"*4094+"\r\n"]],FIELDS+["Description"],quoting=csv.QUOTE_ALL,line_ending="\r\n"), [BASE], "limits")
    s.invalid("field-4097-CRLF-decoded", serialize([BASE+["a"*4095+"\r\n"]],FIELDS+["Description"],quoting=csv.QUOTE_ALL,line_ending="\r\n"), "limits")
    s.valid("decoded-quote-4096-raw-8194", serialize([BASE+['"'*4096]],FIELDS+["Description"]), [BASE], "limits")
    s.invalid("decoded-quote-4097", serialize([BASE+['"'*4097]],FIELDS+["Description"]), "limits")
    s.valid("header-field-4096", serialize([BASE+["x"]],FIELDS+["a"*4096]), [BASE], "limits")
    s.invalid("header-field-4097", serialize([BASE+["x"]],FIELDS+["a"*4097]), "limits")
    # exact 1 MiB and +1 using legal ignored cells (<4096 each).
    head = serialize([], FIELDS+["Description"])
    row_prefix = serialize([minimal+[""]], FIELDS+["Description"]).split(b"\n",1)[1]
    assert row_prefix.endswith(b",\n")
    blank = row_prefix[:-1]
    fullrow = blank+b"x"*4096+b"\n"
    copies, rem = divmod(MAX_BYTES - len(head) - len(row_prefix), len(fullrow))
    assert rem <= 4096
    exact = head + fullrow * copies + blank + b"x"*rem+b"\n"
    assert len(exact) == MAX_BYTES
    s.valid("file-exact-1MiB", exact, [minimal]*(copies+1), "limits")
    s.invalid("file-1MiB-plus-1", exact[:-1]+b"x\n", "limits")
    s.invalid("file-1MiB-excluding-BOM-extra", b"\xef\xbb\xbf"+exact, "limits")
    s.valid("file-exact-1MiB-including-BOM", b"\xef\xbb\xbf"+exact[:-4]+b"\n", [minimal]*(copies+1), "limits")
    # encoding/control
    s.invalid("utf16le", serialize([BASE]).decode().encode("utf-16"), "encoding", human=True, diagnostic=b"UTF-8")
    s.invalid("utf16be-BOM", b"\xfe\xff"+serialize([BASE]).decode().encode("utf-16-be"), "encoding", diagnostic=b"UTF-8")
    for enc in ("utf-16-le","utf-16-be"):
        s.invalid(enc+"-without-BOM", serialize([BASE]).decode().encode(enc), "encoding", diagnostic=b"UTF-8")
    s.invalid("invalid-UTF8", canonical_header + b"\xff", "encoding")
    s.invalid("invalid-UTF8-ignored", serialize([BASE+["canary"]],FIELDS+["Description"]).replace(b"canary",b"\xc0\x80"), "encoding")
    for v in ("\x00","\x01","\x08","\x09","\x0b","\x0c","\x1b","\x1f","\x7f","\x80","\x85","\x9b"):
        s.invalid(f"control-0x{ord(v):02x}-ignored", serialize([BASE+[SENTINEL+v]],FIELDS+["Description"],quoting=csv.QUOTE_ALL), "encoding", human=True)
    s.invalid("double-BOM", b"\xef\xbb\xbf"*2 + serialize([BASE]), "encoding")
    s.invalid("NUL-in-header", serialize([BASE+[""]],FIELDS+["x\x00"]), "encoding")
    # strict parsing state machine
    good = serialize([BASE+["x"]], FIELDS+["Description"])
    head, record = good.split(b"\n",1)
    prefix = record[:-2]
    assert prefix.endswith(b",")
    bad_ignored = {
        "quote-in-middle": b'ab"c',
        "unterminated-quote": b'"abc',
        "postquote-space": b'"abc" ',
        "postquote-tab": b'"abc"\t',
        "postquote-letter": b'"abc"c',
        "triple-quote-incomplete": b'"""',
        "embedded-bare-CR": b'"a\rb"',
        "bare-CR-between-fields": b'a\rb',
        "extra-quote": b'""abc"',
        "quote-start-after-space": b' "abc"',
    }
    for k,v in bad_ignored.items():
        s.invalid(k, head+b"\n"+prefix+v+b"\n", "csv")
    s.invalid("bare-CR-at-end", serialize([BASE])[:-1]+b"\r", "csv")
    s.invalid("bare-CR-record-separator", canonical_header.replace(b"\n",b"\r")+serialize([BASE]).split(b"\n",1)[1], "csv")
    s.invalid("blank-record-before-row", canonical_header+b"\n"+serialize([BASE]).split(b"\n",1)[1], "csv")
    s.invalid("blank-record-final", serialize([BASE])+b"\n", "csv")
    s.invalid("blank-record-first", b"\n"+serialize([BASE]), "csv")
    s.invalid("blank-record-only", b"\n", "csv")
    s.invalid("empty-file", b"", "csv")
    s.invalid("too-few-fields", serialize([BASE[:-1]]), "csv")
    s.invalid("too-many-fields", serialize([BASE+["x"]]), "csv")
    s.invalid("missing-last-value-empty", serialize([BASE[:-1]+[""]]), "csv")
    s.invalid("header-missing-field", serialize([BASE[:-1]],FIELDS[:-1]), "header")
    for i in range(len(FIELDS)):
        header = FIELDS.copy(); header[i] = header[i].lower()
        s.invalid(f"required-header-case-{i}", serialize([BASE],header), "header")
    s.invalid("duplicate-required-header", serialize([BASE+[""]],FIELDS+["Package ID"]), "header")
    s.invalid("duplicate-ignored-header", serialize([BASE+["a","b"]],FIELDS+[SENTINEL,SENTINEL]), "header")
    s.invalid("empty-header", serialize([BASE+["x"]],FIELDS+[""]), "header")
    s.invalid("quoted-duplicate-header", serialize([BASE+["x"]],FIELDS+["Package ID"],quoting=csv.QUOTE_ALL), "header")
    s.invalid("trailing-space-required-header", serialize([BASE],FIELDS[:-1]+[FIELDS[-1]+" "]), "header")
    # Validation grammar and bound checks; known valid first row ensures no partial output if second row fails.
    bad = {
        0: ["", "a", ".a.b", "a.b.", "a..b", "1a.b", "a.2", "a._b", "a-b.c", "a.b/c", "a.b ", "a.한", "a."+"b"*254, "a."+SENTINEL+"/bad"],
        1: ["", "kr", "K", "KRR", "1R", "ＫＲ", " KR", "KR ", SENTINEL],
        2: [""," "+PRODUCTS[0],PRODUCTS[0]+" ","A  B","A.B","A/B","A, B","가","A"*65, SENTINEL+"!"],
        3: ["-1", "+1", "1.0", "a", "1 2", "1"*33, " 1", "１２", SENTINEL],
        4: ["yes","YES","no"," true","False","Unknown"," Yes","Yes ","y",SENTINEL],
        5: ["", " "+TRANSACTIONS[1],TRANSACTIONS[1]+" ","Google  fee","A.B","A/B","A, B","한국","A"*65,SENTINEL+"!"],
        6: ["a", "NEW INSTALL", "NEW-INSTALL", "NEW_INSTALL "," NEW_INSTALL","NEW,INSTALL","신규", "X"*65, SENTINEL+"!"],
        7: ["", "krw", "KR", "KRWW", "1RW", " KRW", "KRW ", "ＵＳＤ", SENTINEL],
        8: ["", "-", "+1", "+0", ".1", "1.", "--1","1e2", "1E2","1,000","1_000"," 1","1 ","NaN","Infinity","-Infinity","1.0000000", "0"*19,"9999999999999999999", "9"*100, "1.2.3","1\n2","１",SENTINEL],
    }
    for col, values in bad.items():
        for i, (val,row) in enumerate(mutate(col,values)):
            s.invalid(f"value-col{col}-{i}",serialize([BASE,row]),"fields",human=(i==0))
    # Path arguments and input immutability, special files. Avoid touching any actual user files.
    existing=s.root/"valid.csv"; existing.write_bytes(serialize([BASE]))
    s.path_invalid("missing",s.root/(SENTINEL+"-missing.csv"))
    d=s.root/"folder";d.mkdir();s.path_invalid("directory",d)
    if hasattr(os,"symlink"):
        sy=s.root/"direct-symlink"
        try:
            sy.symlink_to(existing)
        except (OSError,NotImplementedError):
            print("SKIP direct symlink unsupported by host")
        else:
            s.path_invalid("direct-symlink",sy)
            dangling=s.root/"dangling"
            dangling.symlink_to(s.root/"missing-target")
            s.path_invalid("dangling-symlink",dangling)
    if hasattr(os,"mkfifo"):
        fifo=s.root/"fifo"
        os.mkfifo(fifo)
        s.path_invalid("named-pipe-must-not-hang",fifo)
    s.record("valid-file-immutable-mode", "filesystem", lambda: check_mode(s,existing))
    def cli(args):
        r=s.execute(args=args); assert r.returncode == 2 and not r.stdout and r.stderr.strip(), f"CLI invalid returned {r.returncode}"
        assert SENTINEL.encode() not in r.stdout + r.stderr, "CLI error leaked canary"
    for args in (["summarize"],["summarize",str(existing),"--other"],["summarize",str(existing),"--json","--json"],["validate",str(existing)],["summarize",str(existing),str(existing)],["summarize",str(existing),"--json",SENTINEL]):
        s.record("CLI-invalid-"+str(args[0])+"-"+str(len(args)), "cli", lambda args=args: cli(args))


def check_mode(s,path):
    path.chmod(0o444)
    try:
        before=(path.read_bytes(),path.stat().st_mode,path.stat().st_mtime_ns)
        r=s.execute(path=path)
        assert r.returncode==0, f"read-only valid file rc={r.returncode}"
        after=(path.read_bytes(),path.stat().st_mode,path.stat().st_mtime_ns)
        assert before==after, "read-only input changed"
    finally:
        path.chmod(0o600)


def random_rows(rng):
    candidates = []
    for j in range(rng.randint(1,60)):
        if candidates and rng.random()<0.22:
            candidates.append(rng.choice(candidates).copy())
            continue
        package=rng.choice(["a.b","com.example.synth","com.example.Game_01","x.y.z"])
        country=rng.choice(["KR","US","JP","DE","ZZ"])
        product=rng.choice([*PRODUCTS,"Future product","Z_1"])
        group=rng.choice(["","01","1","123","99999999999999999999999999999999"])
        eligible=rng.choice(["Yes","No",""])
        txn=rng.choice([*TRANSACTIONS,"Other txn","Tax refund","-"])
        fee=rng.choice(["",*KNOWN_FEES,"NEW_UNDOCUMENTED","A"*64])
        cur=rng.choice(["KRW","USD","JPY","ZZZ"])
        digits=rng.randint(1,18)
        whole=str(rng.randint(0,10**digits-1)).zfill(digits)
        precision=rng.randint(0,6)
        decimal=("."+str(rng.randint(0,10**precision-1)).zfill(precision)) if precision else ""
        amount=rng.choice(["","-"])+whole+decimal
        if rng.random()<0.1: amount=rng.choice(["-0","-0.000000","0","0.000001","-0.000001"])
        candidates.append([package,country,product,group,eligible,txn,fee,cur,amount])
    return candidates


def random_csv(rng,rows):
    extra=rng.randint(0,4)
    cols=list(FIELDS)+[f"Extra {j}" for j in range(extra)]
    perm=list(range(len(cols)));rng.shuffle(perm)
    logical=[]
    for row in rows:
        ext=[rng.choice(["",SENTINEL,SENTINEL+'"quoted"', "한국,synthetic", "a\r\nb", "a\nb", "x"*50]) for _ in range(extra)]
        whole=[*row,*ext]; logical.append([whole[i] for i in perm])
    return serialize(logical,[cols[i] for i in perm],line_ending=rng.choice(["\n","\r\n"]),bom=rng.choice([True,False]),quoting=csv.QUOTE_ALL)


def seeded_cases(s,count):
    rng=random.Random(20261229)
    for j in range(count):
        rows=random_rows(rng)
        if j%5==0:
            # independent row-order invariance has exact known oracle; compare both encodings to it.
            data=random_csv(rng,rows)
            s.valid(f"seeded-{j}-original",data,rows,"seeded",deterministic=(j%25==0))
            shuffled=rows.copy();rng.shuffle(shuffled)
            s.valid(f"seeded-{j}-permute",random_csv(rng,shuffled),rows,"seeded")
        else:
            s.valid(f"seeded-{j}",random_csv(rng,rows),rows,"seeded")


def main():
    p=argparse.ArgumentParser();p.add_argument("binary",type=Path);p.add_argument("--seed-cases",type=int,default=500);p.add_argument("--label",default="candidate")
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="fee-audit-synthetic-") as t:
        suite=Suite(args.binary.resolve(),Path(t))
        static_cases(suite)
        seeded_cases(suite,args.seed_cases)
        report={"label":args.label,"binary_sha256":hashlib.sha256(args.binary.read_bytes()).hexdigest(),
                "cases":suite.cases,"cli_invocations":suite.run_count,"counts":dict(suite.stats),
                "failures":len(suite.failures),"first_failures":suite.failures[:50]}
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 1 if suite.failures else 0

if __name__=="__main__":
    raise SystemExit(main())

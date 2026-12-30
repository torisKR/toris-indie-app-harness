#!/usr/bin/env python3
"""Independent, local-only black-box Play earnings Fee Description audit checks.

No authenticated reports, real IDs, external network or third-party packages.
The oracle consumes fixture *values*, never the CLI's parsed values/output.
"""
import argparse
import csv
from decimal import Decimal, localcontext
import hashlib
import io
import json
import random
from pathlib import Path
import subprocess
import tempfile

HEADERS = (
    "Package ID", "Buyer Country", "Product Type", "Group ID",
    "First USD 1M Eligible", "Transaction Type", "Fee Description",
    "Merchant Currency", "Amount (Merchant Currency)",
)
PRODUCTS = ("Subscription", "One-time product", "Paid app")
TYPES = (
    "Charge", "Google fee", "Tax", "Charge refund", "Google fee refund",
    "Charge rebill", "Tax rebill", "Google fee rebill", "Adjustment",
)
FEE_TYPES = ("Google fee", "Google fee refund", "Google fee rebill")
LABELS = (
    "SUBSCRIPTIONS", "NEW_INSTALL", "EXTERNAL_WEB_LINK",
    "APPS_GAMES_PROGRAM", "APPS_GAMES_PROGRAM_NEW_INSTALL", "MEDIA_PARTNERSHIPS",
)
LIMITS = dict.fromkeys(
    ("fee_rate", "eligibility", "install_cohort", "payout", "tax", "currency_conversion"),
    "not_evaluated",
)
SENTINEL = "SYNTHETIC_PRIVATE_ORDER_781204_NOT_FOR_OUTPUT"
CASES = []


def row(**kwargs):
    """Simple artificial fixture vocabulary, explicitly mapped to report fields."""
    fields = dict(package="com.example.indie", country="KR", product="One-time product",
                  group="00111", eligibility="Yes", transaction="Google fee",
                  label="APPS_GAMES_PROGRAM", currency="KRW", amount="-150")
    fields.update(kwargs)
    return dict(zip(HEADERS, fields.values()))


def csv_bytes(rows, headers=HEADERS, *, eol="\r\n", bom=False, final=True, quote=csv.QUOTE_MINIMAL):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator=eol, quoting=quote)
    writer.writerow(headers)
    for item in rows:
        writer.writerow([item.get(h, "") for h in headers])
    data = out.getvalue()
    if not final:
        assert data.endswith(eol)
        data = data[:-len(eol)]
    return (b"\xef\xbb\xbf" if bom else b"") + data.encode("utf-8")


def expected(rows):
    """Reference decimal + dimensional bucketing model, independent of serialization."""
    groups = {}
    reviews = blank_fees = 0
    with localcontext() as ctx:
        ctx.prec = 60
        for item in rows:
            p, c, pr, g, el, t, l, cc, am = [item[h] for h in HEADERS]
            key = (p, c, pr, g or None, {"Yes": "yes", "No": "no", "": "unknown"}[el],
                   t, l or None, cc)
            review = pr not in PRODUCTS or t not in TYPES or bool(l and l not in LABELS) or bool(not g and el)
            reviews += review
            blank_fees += not l and t in FEE_TYPES
            old_count, old_amount, _ = groups.get(key, (0, Decimal(0), review))
            groups[key] = (old_count + 1, old_amount + Decimal(am), review)
        result = []
        for key in sorted(groups, key=lambda k: tuple("" if v is None else v for v in k)):
            count, amount, review = groups[key]
            # Decimal negative zero is exactly equivalent; contract canonicalizes -0.
            if not amount:
                amount = abs(amount)
            result.append(dict(zip(
                ("package", "buyer_country", "product_type", "group_id",
                 "first_usd_1m_eligible", "transaction_type", "fee_description",
                 "merchant_currency"), key)) | dict(
                    row_count=count, amount=f"{amount:.6f}", review_required=bool(review)))
    return (1 if reviews else 0), dict(schema_version=1, row_count=len(rows),
                                       review_row_count=reviews,
                                       blank_fee_description_rows=blank_fees,
                                       groups=result, limitations=LIMITS)


def valid(name, rows, data=None, **kwargs):
    code, exp = expected(rows)
    CASES.append((name, csv_bytes(rows, **kwargs) if data is None else data, code, exp, False))


def invalid(name, data, *, convert=False):
    CASES.append((name, data, 2, None, convert))


# Atomic valid cases plus complete all-dimension, exact-decimal, and drift scenarios.
valid("header-only", [])
valid("single-known-fee", [row()])
valid("single-bom", [row()], bom=True)
valid("header-only-bom-no-final-newline", [], bom=True, final=False)
valid("lf-no-final-newline", [row()], eol="\n", final=False)
valid("all-fields-quoted", [row()], quote=csv.QUOTE_ALL)
valid("header-order-reversed", [row()], headers=HEADERS[::-1])
valid("rotated-header-order", [row()], headers=HEADERS[4:] + HEADERS[:4])
extras = row() | {
    "Ignored description": f"{SENTINEL}, extra \"double quoted\" text\r\n한글\nUnicode 🧪",
    "Unused column": "other",
}
valid("ignored-columns-with-unicode-comma-quote-newlines", [extras],
      headers=("Unused column",) + HEADERS[:-1] + ("Ignored description", HEADERS[-1]), bom=True)
valid("ignored-header-with-escaped-quote", [row() | {"x,\"custom\"": SENTINEL}],
      headers=HEADERS + ('x,"custom"',))
valid("currency-syntax-not-code-lookup", [row(country="ZZ", currency="ZZZ")])
valid("group-id-32-digits", [row(group="0" * 31 + "1")])
valid("group-id-leading-zero-distinct", [row(group="001"), row(group="1")])
valid("ascii-package-underscores-and-upper-case", [row(package="Demo.App_1")])
max_pkg = "a." + "b" * 253
assert len(max_pkg) == 255
valid("package-exactly-255", [row(package=max_pkg)])
for p in PRODUCTS:
    valid("known-product-" + p.replace(" ", "-"), [row(product=p)])
for t in TYPES:
    valid("known-transaction-" + t.replace(" ", "-"), [row(transaction=t)])
for label in LABELS:
    valid("known-label-" + label, [row(label=label)])
for t in FEE_TYPES:
    valid("blank-fee-description-" + t.replace(" ", "-"), [row(transaction=t, label="")])
valid("blank-label-not-fee-row", [row(transaction="Charge", label=""),
                                  row(transaction="Adjustment", label="")])
valid("unknown-label-not-silently-zero", [row(label="FUTURE_CATEGORY", amount="-31.125")])
valid("unknown-transaction-preserved", [row(transaction="Future transaction", amount="-12.3")])
valid("unknown-product-preserved", [row(product="Future_Product", amount="49.05")])
valid("unknown-product-and-transaction-and-fee-count-once", [
    row(product="Future_Product", transaction="Future-Type", label="FUTURE_CATEGORY")
])
valid("label-boundary-64", [row(label="A" * 64)])
valid("transaction-boundary-64", [row(transaction="A" * 64)])
valid("product-boundary-64", [row(product="B" * 64)])
valid("country-not-product-mapping", [row(country="KR"), row(country="US")])
valid("eligibility-no-with-group", [row(eligibility="No")])
valid("blank-eligibility-with-known-group", [row(eligibility="")])
valid("blank-group-plus-unknown-eligibility", [row(group="", eligibility="")])
valid("blank-group-plus-explicit-yes-review", [row(group="", eligibility="Yes")])
valid("blank-group-plus-explicit-no-review", [row(group="", eligibility="No")])
valid("unknowns-and-blank-group-one-review-row", [
    row(group="", eligibility="Yes", label="FUTURE_CATEGORY", product="Future")
])
valid("identical-rows-not-deduplicated", [row(), row(), row()])
valid("signed-exact-fractions", [row(amount="0.1"), row(amount="0.2"), row(amount="-0.3"),
                                 row(amount="0.000001")])
valid("negative-zero-canonical", [row(amount="-0"), row(amount="-0.000000")])
valid("signed-negative-result", [row(amount="-0.000001"), row(amount="0.000000")])
valid("leading-zero-decimal", [row(amount="000000000000000001.001000")])
valid("i64-overflow-not-float", [
    row(amount="999999999999999999.999999"),
    row(amount="999999999999999999.999999"),
    row(amount="-999999999999999998.999998"),
])
valid("large-negative-fraction", [row(amount="-999999999999999999.999999")])
valid("all-dimensions-group-split", [
    row(amount="-11"),
    row(package="org.example.indie", amount="-12"),
    row(country="US", amount="-13"),
    row(product="Subscription", amount="-14"),
    row(group="00222", amount="-15"),
    row(eligibility="No", amount="-16"),
    row(transaction="Google fee refund", amount="17"),
    row(label="APPS_GAMES_PROGRAM_NEW_INSTALL", amount="-18"),
    row(currency="USD", amount="-0.19"),
    row(group="", eligibility="", amount="-20"),
    row(eligibility="", amount="-21"),
    row(label="", amount="-22"),
    row(amount="5.125"),
])
valid("every-documented-transaction-separate-signed-buckets", [
    row(transaction=t, amount=str(i * (-1 if i % 2 else 1)), label="" if t != "Google fee" else "NEW_INSTALL")
    for i, t in enumerate(TYPES, 1)
])
valid("sort-null-before-strings-and-eligibility-lexically", [
    row(group="10", eligibility="Yes"), row(group="", eligibility=""), row(group="2", eligibility="No"),
    row(group="2", eligibility="Yes"), row(group="2", eligibility=""), row(group="2", eligibility="No", label=""),
    row(group="2", eligibility="No", label="SUBSCRIPTIONS"), row(group="2", eligibility="No", label="AAA_DRIFT"),
])
valid("review-rows-count-not-group-count", [
    row(label="FUTURE"), row(label="FUTURE", amount="0.01"), row(label="FUTURE", amount="0.02"),
    row(label="", transaction="Google fee rebill"), row(group="", eligibility="No")
])
# Document and resource boundaries.
valid("128-columns", [row()], headers=HEADERS + tuple(f"Ignored{i}" for i in range(119)))
valid("max-decoded-field-4096-bytes", [row() | {"Ignored": "한" * 1365 + "x"}],
      headers=HEADERS + ("Ignored",))
valid("max-decoded-field-4096-quotes", [row() | {"Ignored": '"' * 4096}],
      headers=HEADERS + ("Ignored",))
# 10k rows expressly use tiny syntactically valid data to remain within independent byte/file limits.
tiny = row(package="a.b", country="KR", product="Paid app", group="", eligibility="", transaction="Tax",
           label="", currency="KRW", amount="1")
many_rows = [tiny] * 10_000
assert len(csv_bytes(many_rows)) < 1024 * 1024
valid("max-data-rows", many_rows)
invalid("data-row-limit-plus-one", csv_bytes(many_rows + [tiny]))
# Construct exact 1MiB without violating other limits.
def exact_bytes(size):
    headers = HEADERS + ("Ignored",)
    base = csv_bytes([], headers=headers)
    empty_row_size = len(csv_bytes([tiny], headers=headers)) - len(base)
    payload = [tiny | {"Ignored": "z" * 4096}] * ((size - len(base)) // (empty_row_size + 4096))
    left = size - len(csv_bytes(payload, headers=headers))
    if left < empty_row_size:
        payload.pop()
        left = size - len(csv_bytes(payload, headers=headers))
        # Two more rows share the remainder; each ignored value remains <=4096.
        spare = left - 2 * empty_row_size
        assert 0 <= spare <= 8192
        payload += [tiny | {"Ignored": "z" * min(spare, 4096)},
                    tiny | {"Ignored": "z" * max(0, spare - 4096)}]
    else:
        payload += [tiny | {"Ignored": "z" * (left - empty_row_size)}]
    data = csv_bytes(payload, headers=headers)
    assert len(data) == size
    return payload, data

boundary_rows, boundary_bytes = exact_bytes(1024 * 1024)
valid("exact-file-byte-limit", boundary_rows, boundary_bytes)
invalid("file-byte-limit-plus-one", exact_bytes(1024 * 1024 + 1)[1])

# Independent deterministic population tests: varied dimension cardinality and exact decimals.
rng = random.Random(20261229)
for i in range(64):
    records = []
    for n in range(rng.randrange(1, 40)):
        item = row(
            package=rng.choice(("com.example.indie", "org.example.play", "net.sample.game")),
            country=rng.choice(("KR", "US", "JP", "ZZ")),
            product=rng.choice(PRODUCTS + ("Future Product",)),
            group=rng.choice(("", "1", "01", "003")),
            eligibility=rng.choice(("Yes", "No", "")),
            transaction=rng.choice(TYPES + ("Future Fee",)),
            label=rng.choice(LABELS + ("", "FUTURE_LABEL")),
            currency=rng.choice(("KRW", "USD", "JPY")),
            amount=f"{rng.choice(('', '-'))}{rng.randrange(10**18)}.{rng.randrange(10**6):06d}",
        )
        records.append(item)
        if n % 9 == 0:
            records.append(item.copy())
    header = list(HEADERS)
    rng.shuffle(header)
    valid(f"seeded-mix-{i:02}", records, headers=header,
          bom=bool(i % 2), eol="\n" if i % 3 else "\r\n", final=bool(i % 5),
          quote=csv.QUOTE_ALL if i % 4 == 0 else csv.QUOTE_MINIMAL)

# Invalid fields in a valid-looking first data row followed by a malformed second row.
for h in HEADERS:
    invalid("missing-header-" + h, csv_bytes([row()], headers=tuple(x for x in HEADERS if x != h)))
    wrong = tuple(h.lower() if x == h else x for x in HEADERS)
    invalid("case-sensitive-header-" + h, csv_bytes([row()], headers=wrong))
    invalid("duplicate-required-header-" + h, csv_bytes([row()], headers=HEADERS + (h,)))
invalid("duplicate-ignored-header", csv_bytes([row()], headers=HEADERS + ("Extra", "Extra")))
invalid("empty-header", csv_bytes([row()], headers=HEADERS + ("",)))
invalid("129-columns", csv_bytes([row()], headers=HEADERS + tuple(f"X{i}" for i in range(120))))
invalid("row-fewer-columns", csv_bytes([row()]) + b"x,y\r\n")
invalid("row-extra-column", csv_bytes([row()], final=False) + b",extra\n")
invalid("blank-record", csv_bytes([row()]) + b"\n" + csv_bytes([row()]).split(b"\r\n", 1)[1])
invalid("blank-record-final", csv_bytes([row()]) + b"\r\n")
invalid("missing-field-not-same-as-empty", csv_bytes([row()], final=False).rsplit(b",", 1)[0])
invalid("quote-inside-unquoted", csv_bytes([row()]).replace(b"com.example.indie", b'com.ex"ample.indie'))
invalid("after-closing-quote-unexpected-char", csv_bytes([row()]).replace(b"com.example.indie", b'"com.example.indie"x'))
invalid("after-closing-quote-space", csv_bytes([row()]).replace(b"com.example.indie", b'"com.example.indie" '))
invalid("unclosed-quote", csv_bytes([row()], final=False).replace(b"-150", b'"-150'))
invalid("bare-cr-separator", csv_bytes([row()]).replace(b"\r\n", b"\r"))
invalid("bare-cr-inside-ignored-quote",
        csv_bytes([row()], headers=HEADERS + ("Extra",), final=False) + b'"a\rb"')
invalid("field-size-over-4096-bytes", csv_bytes([row() | {"Ignored": "한" * 1365 + "xx"}], headers=HEADERS + ("Ignored",)))
invalid("field-size-over-4096-escaped-quotes", csv_bytes([row() | {"Ignored": '"' * 4097}], headers=HEADERS + ("Ignored",)))
invalid("invalid-utf8", csv_bytes([row()]) + b"\xff\n")
invalid("utf16-le", csv_bytes([row()]).decode("utf-8").encode("utf-16"), convert=True)
invalid("utf16-be", b"\xfe\xff" + csv_bytes([row()]).decode("utf-8").encode("utf-16be"), convert=True)
for ctrl in (b"\x00", b"\x01", b"\x09", b"\x0b", b"\x1f", b"\x7f"):
    data = csv_bytes([row() | {"Ignored": SENTINEL}], headers=HEADERS + ("Ignored",))
    invalid("control-byte-in-ignored-" + ctrl.hex(), data.replace(SENTINEL.encode(), SENTINEL.encode() + ctrl))
for key, bad_values in {
    "package": ("", "one", "com..app", ".com.app", "com.app.", "1com.app", "com.1app",
                "com._app", "com.a-b", "com.한글", " com.app", "com.app ", "a." + "b" * 254,
                SENTINEL),
    "country": ("", "kr", "K", "KRR", "1R", "한글", " KR", "KR "),
    "product": ("", "Bad  Product", " Future", "Future ", "Future/Product", "한글", "a" * 65),
    "group": ("+1", "-1", "1.0", "1_2", "0" * 33, "１", " 001", "001 "),
    "eligibility": ("YES", "yes", "no", "unknown", "True", " Yes", "No ", "1"),
    "transaction": ("", "Charge  refund", " Charge", "Charge ", "Charge,refund", "한글", "a" * 65),
    "label": ("unknown", "KNOWN-LABEL", "KNOWN LABEL", "KNOWN,LABEL", " KNOWN", "KNOWN ", "한글", "A" * 65),
    "currency": ("", "krw", "KR", "KRWW", "K1W", " KRW", "KRW ", "한글화"),
    "amount": ("", "+1", "1e3", "(123)", "-.1", ".1", "1.", "1.1234567", "1,234", " 1", "1 ",
               "NaN", "Inf", "--1", "1_000", "１", "9999999999999999999", "0" * 19, "-"),
}.items():
    for i, value in enumerate(bad_values):
        invalid(f"invalid-{key}-{i:02}", csv_bytes([row(), row(**{key: value})]))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def execute(binary, args, *, timeout=20):
    return subprocess.run([str(binary)] + list(map(str, args)), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout, check=False)


def check_json(proc, code, exp, convert):
    assert proc.returncode == code, f"exit {proc.returncode}, expected {code}"
    assert SENTINEL.encode() not in proc.stdout + proc.stderr, "echoed ignored/invalid data"
    if code == 2:
        assert proc.stdout == b"", "partial stdout on invalid input"
        assert proc.stderr, "missing sanitized diagnostic"
        if convert:
            assert b"utf-8" in proc.stderr.lower(), "missing convert-to-UTF-8 guidance"
    else:
        assert proc.stdout.endswith(b"\n"), "JSON output must end with newline"
        actual = json.loads(proc.stdout)
        assert actual == exp, f"JSON mismatch: expected={str(exp)[:1200]} actual={str(actual)[:1200]}"
        # Python bool == 1; explicitly verify JSON primitive types to prevent schema false greens.
        assert type(actual["schema_version"]) is int
        assert type(actual["row_count"]) is int
        assert type(actual["review_row_count"]) is int
        assert type(actual["blank_fee_description_rows"]) is int
        for g in actual["groups"]:
            assert type(g["row_count"]) is int and type(g["review_required"]) is bool
            assert type(g["amount"]) is str


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("binary", type=Path)
    ap.add_argument("--report", type=Path, help="optional JSON results file")
    ap.add_argument("--json-cases-only", action="store_true", help="omit filesystem and human-format smoke checks")
    args = ap.parse_args()
    binary = args.binary.resolve(strict=True)
    outcomes = []

    def run(name, code, fn):
        try:
            fn()
            outcomes.append({"name": name, "expected_exit": code, "passed": True})
            print("PASS", name)
        except Exception as exc:  # keep the entire suite running to show every independent failure
            outcomes.append({"name": name, "expected_exit": code, "passed": False,
                             "reason": type(exc).__name__ + ": " + str(exc)})
            print("FAIL", name, type(exc).__name__ + ":", str(exc)[:1500])

    with tempfile.TemporaryDirectory(prefix="fee-qa-") as tmp:
        root = Path(tmp)
        path = root / "synthetic earnings 한글.csv"
        for name, payload, code, exp, convert in CASES:
            def check(payload=payload, code=code, exp=exp, convert=convert):
                path.write_bytes(payload)
                before = (path.stat().st_size, path.stat().st_mtime_ns, sha256(payload))
                proc = execute(binary, ["summarize", path, "--json"])
                check_json(proc, code, exp, convert)
                after = (path.stat().st_size, path.stat().st_mtime_ns, sha256(path.read_bytes()))
                assert before == after, "input changed"
            run(name, code, check)
        if not args.json_cases_only:
            input_data = [extras, row(label="FUTURE_CATEGORY", amount="-0.125")]
            path.write_bytes(csv_bytes(input_data, headers=HEADERS + ("Ignored description", "Unused column")))
            expected_code, exp = expected(input_data)
            def repeat():
                one = execute(binary, ["summarize", path, "--json"])
                two = execute(binary, ["summarize", path, "--json"])
                check_json(one, expected_code, exp, False)
                check_json(two, expected_code, exp, False)
                assert one.stdout == two.stdout and one.stderr == two.stderr, "not deterministic"
            run("repeat-stdout-stderr-exit-deterministic", expected_code, repeat)
            def human():
                p = execute(binary, ["summarize", path])
                assert p.returncode == expected_code and p.stdout
                h = p.stdout.decode("utf-8")
                assert "FUTURE_CATEGORY" in h and "-0.125000" in h
                assert SENTINEL not in h and SENTINEL.encode() not in p.stderr
            run("human-review-output", expected_code, human)
            def human_ok():
                candidate = root / "nonreview.csv"
                candidate.write_bytes(csv_bytes([row(amount="-12.3456")]))
                p = execute(binary, ["summarize", candidate])
                assert p.returncode == 0 and p.stdout
                output = p.stdout.decode("utf-8")
                assert "APPS_GAMES_PROGRAM" in output and "-12.345600" in output
            run("human-clean-output", 0, human_ok)
            def invalid_cli(args_):
                check_json(execute(binary, args_), 2, None, False)
            for idx, args_ in enumerate(([], ["summarize"], ["bad-command", path, "--json"],
                                         ["summarize", path, "--unknown"], ["summarize", path, "--json", "extra"],
                                         ["summarize", path, "--json", "--json"],
                                         ["summarize", root / "missing.csv", "--json"],
                                         ["summarize", root, "--json"])):
                run(f"invalid-cli-{idx}", 2, lambda a=args_: invalid_cli(a))
            try:
                link = root / "direct-symlink.csv"
                link.symlink_to(path)
            except (OSError, NotImplementedError):
                print("SKIP symlink unsupported by local OS/permission")
            else:
                run("direct-symlink", 2, lambda: invalid_cli(["summarize", link, "--json"]))

    counts = {str(code): {
        "passed": sum(x["expected_exit"] == code and x["passed"] for x in outcomes),
        "total": sum(x["expected_exit"] == code for x in outcomes),
    } for code in (0, 1, 2)}
    report = {"binary_sha256": sha256(binary.read_bytes()), "passed": sum(x["passed"] for x in outcomes),
              "total": len(outcomes), "by_expected_exit": counts,
              "failures": [x for x in outcomes if not x["passed"]]}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.report:
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

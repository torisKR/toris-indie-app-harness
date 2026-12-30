"""Only the bundled fictitious USD/KRW settlement. Arithmetic, not tax advice."""
import json
import re
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


def amount(data, key, signed=False):
    raw = data.get(key)
    if not isinstance(raw, str) or not re.fullmatch(r"-?\d{1,13}(?:\.\d{1,6})?", raw):
        raise ValueError(f"{key}: missing amount or invalid decimal string")
    try:
        result = Decimal(raw)
    except InvalidOperation as ex:
        raise ValueError(f"{key}: invalid decimal") from ex
    if not result.is_finite() or abs(result) > Decimal("1000000000000") or result.as_tuple().exponent < -6 or (result < 0 and not signed):
        raise ValueError(f"{key}: unsupported magnitude, precision or sign")
    return result


def reconcile(data):
    if not isinstance(data, dict) or data.get("synthetic") is not True:
        raise ValueError("Only data marked synthetic=true is supported")
    if data.get("report_currency") != "USD" or data.get("bank_currency") != "KRW":
        raise ValueError("Unsupported report or bank currency; demo is USD/KRW only")
    bases = {
        "gross_basis": "tax_included",
        "refund_basis": "same_as_gross",
        "customer_tax_basis": "net_platform_deduction",
        "fee_basis": "tax_excluded",
    }
    for key, expected in bases.items():
        if data.get(key) != expected:
            raise ValueError(f"{key}: fixture must explicitly use {expected}")
    gross = amount(data, "gross_customer_charge")
    refunds = amount(data, "refunds_including_any_customer_tax")
    tax = amount(data, "customer_tax_deducted_by_platform_net_of_refunds")
    fee = amount(data, "platform_fee")
    fee_tax = amount(data, "fee_tax_charged")
    withholding = amount(data, "income_withholding")
    adjustments = amount(data, "signed_settlement_adjustment", signed=True)
    reported_due = amount(data, "reported_settlement_due")
    fx = amount(data, "bank_fx_krw_per_usd")
    if fx <= 0:
        raise ValueError("bank_fx_krw_per_usd: must be positive")
    bank_fee = amount(data, "bank_fee_krw")
    bank_credit = amount(data, "actual_bank_credit_krw")
    expense = amount(data, "separate_expense_krw")
    due = gross - refunds - tax - fee - fee_tax - withholding + adjustments
    residual_due = reported_due - due
    # This fictitious report's FX is rounded to KRW, not a statutory FX convention.
    # Expected cash uses the reported settlement, not an invented tax basis.
    expected_credit = (reported_due * fx).quantize(Decimal("1"), rounding=ROUND_HALF_UP) - bank_fee
    residual_bank = bank_credit - expected_credit
    matched = residual_due == 0 and residual_bank == 0
    fmt = lambda n: format(n, "f")
    return {"status": "matched" if matched else "unmatched", "settlement_due_usd": fmt(due),
            "settlement_residual_usd": fmt(residual_due), "expected_bank_credit_krw": fmt(expected_credit),
            "bank_residual_krw": fmt(residual_bank), "separate_expense_krw": fmt(expense)}


def main(argv):
    if len(argv) != 2:
        print("Usage: python3 scripts/reconcile_fixture.py fixtures/synthetic-settlement.json", file=sys.stderr)
        return 2
    try:
        p = Path(argv[1])
        if p.stat().st_size > 65536:
            raise ValueError("fixture exceeds 64 KiB")
        data = json.loads(p.read_text(encoding="utf-8"))
        result = reconcile(data)
    except (OSError, UnicodeError, ValueError, InvalidOperation) as ex:
        print(f"Fixture incomplete or invalid: {ex}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "matched" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

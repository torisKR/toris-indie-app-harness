"""Structural checks and synthetic arithmetic only; not legal validation or agent evaluation."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT.parents[1] / "skills"
NAMES = ("kr-indie-business-compliance", "indie-finance-docs")
FIXTURE = ROOT / "fixtures/synthetic-settlement.json"

class DraftTests(unittest.TestCase):
    def test_skill_frontmatter_and_local_links(self):
        for name in NAMES:
            with self.subTest(name=name):
                path = SKILLS / name / "SKILL.md"
                self.assertTrue(path.is_file(), f"Missing draft {name}")
                text = path.read_text(encoding="utf-8")
                frontmatter = re.match(r"\A---\nname: ([a-z0-9-]+)\ndescription: (.+)\n---\n", text)
                self.assertIsNotNone(frontmatter)
                self.assertEqual(frontmatter.group(1), name)
                self.assertTrue(frontmatter.group(2).startswith("Use when"))
                self.assertLessEqual(len(frontmatter.group(2)), 1024)
                self.assertLess(len(text.encode()), 20000)
                for local in re.findall(r"\]\(([^)]+)\)", text):
                    if not local.startswith(("https://", "#")):
                        target = (path.parent / local.split("#")[0]).resolve()
                        self.assertTrue(target.is_relative_to(path.parent.resolve()))
                        self.assertTrue(target.exists(), str(target))
                references = path.parent / "references" / "official-sources.md"
                ref_text = references.read_text(encoding="utf-8")
                self.assertIn("2026-12-29 KST", ref_text)
                self.assertIn("https://", ref_text)

    def test_fully_reconciled_example(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(result.stdout)
        self.assertEqual(actual["status"], "matched")
        self.assertEqual(actual["settlement_due_usd"], "70.00")
        self.assertEqual(actual["expected_bank_credit_krw"], "90000")
        self.assertEqual(actual["bank_residual_krw"], "0")
        self.assertEqual(actual["separate_expense_krw"], "5000")
        self.assertNotIn("tax_due", actual)

    def test_difference_is_reported_not_plugged(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["actual_bank_credit_krw"] = "89950"
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        actual = json.loads(result.stdout)
        self.assertEqual(actual["bank_residual_krw"], "-50")
        self.assertEqual(actual["status"], "unmatched")

    def test_missing_fee_tax_is_unknown_not_zero(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["fee_tax_charged"] = None
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 2)
        self.assertIn("fee_tax_charged", result.stderr)

    def test_nonsynthetic_data_refused(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["synthetic"] = False
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 2)
        self.assertIn("synthetic", result.stderr)

    def test_unsupported_currency_refused(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["report_currency"] = "EUR"
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 2)
        self.assertIn("currency", result.stderr)

    def test_unknown_tax_basis_refused(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["gross_basis"] = "unknown"
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 2)
        self.assertIn("gross_basis", result.stderr)

    def test_fee_tax_inclusive_refused_to_avoid_double_deduction(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["fee_basis"] = "tax_included"
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 2)
        self.assertIn("fee_basis", result.stderr)

    def test_settlement_residual_retained_when_bank_matches_report(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["reported_settlement_due"] = "71.00"
        data["actual_bank_credit_krw"] = "91300"
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 1)
        actual = json.loads(result.stdout)
        self.assertEqual(actual["settlement_residual_usd"], "1.00")
        self.assertEqual(actual["bank_residual_krw"], "0")

    def test_extreme_exponent_rejected_cleanly(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["gross_customer_charge"] = "1E+99999999"
        result = self.run_reconcile(data)
        self.assertEqual(result.returncode, 2)
        self.assertIn("gross_customer_charge", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def run_reconcile(self, data):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "example.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return subprocess.run([sys.executable, str(ROOT / "scripts/reconcile_fixture.py"), str(path)], text=True, capture_output=True)

if __name__ == "__main__":
    unittest.main()

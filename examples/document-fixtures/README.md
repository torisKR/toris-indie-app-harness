# Document fixture examples (SYNTHETIC)

Seven editable Korean synthetic sample documents. All examples use invented business records.

| File | Intended use |
| --- | --- |
| `01_견적서_합성예시.xlsx` | Editable quote; 12 formulas. Yellow inputs drive unit cost, discount, example VAT and deposit. |
| `02_월별손익_정산대사_합성예시.xlsx` | Three-month model and independent cash/receivable reconciliation; 42 formulas. |
| `03_모바일게임_제작제안서_합성예시.docx` | One-page fictional production proposal, two native tables. |
| `04_사업계획_3슬라이드_합성예시.pptx` | Three editable slides with speaker notes. |
| `05_사업운영_요약_합성예시.pdf` | One-page operating summary. |
| `06_production-contract_game.example.json` | Fictional game's acceptance contract, asset expectations, 10 synthetic reward examples. |
| `07_production-contract_app.example.json` | Fictional app's acceptance contract, no ad integration. |

All transactions, project names, values and identifiers are synthetic. This is not a quote to a real customer, a tax/accounting filing, or evidence of actual revenue, actual asset rights, real ads, SDK behavior, a built app, native device tests or store readiness. Missing evidence remains INCOMPLETE.

## Verify

Open the workbooks with Excel or LibreOffice. Edit the yellow input cells. Zero values are displayed explicitly; blank dependent cells indicate missing inputs. Do not use these example amounts for taxes or actual operations.

```bash
python verify_documents.py .
```

The optional verification script uses `openpyxl` (read-only), `python-docx`, `python-pptx`, and `pypdf`. It checks the four Office package CRCs, cached spreadsheet values against independently specified arithmetic (33 checks), counts formulas, validates native document and slide structure and checks the expected synthetic contract classifications. The checked-in files are usable without the generators.

The quote totals KRW 6,040,100 with fictional 5% discount and 10% VAT; deposit KRW 2,416,040; balance KRW 3,624,060. The three-month model's fictional net revenue is KRW 5,840,000, fee KRW 658,500, settlement KRW 5,181,500, operating profit KRW 2,516,500 (43.1%) and ending receivable KRW 21,500. Both cash and receivable reconciliation differences are zero for each month. Settlement, revenue and bank cash receipts are intentionally distinct.

The contract includes 6 expected synthetic passes, 3 expected failures and 1 expected incomplete case; this result is a fixture classification, not a production QA pass. Actual assets/hashes/device evidence are absent by design.

## Optional authoring source

`generate_documents.py` uses `python-docx` and `reportlab` to generate the proposal, PDF and sample contracts. Workbook and presentation examples are provided as editable files, without a generator dependency. The distributed DOCX omits the template thumbnail.

```bash
python generate_documents.py /path/to/output
```

Binary package timestamps may differ between builds. Current fixture SHA-256 values are in `validation.json`.

## Visual QA

In local Linux verification, both spreadsheet views were rendered and inspected; the one-page DOCX and three-page PPTX were rendered through LibreOffice Writer/Impress and visually reviewed; the PDF was rendered through Poppler and reviewed. The PPTX package and layout geometry checks reported zero findings or warnings. No native Microsoft Office execution or other OS is claimed.

Verification also includes independently recalculated LibreOffice copies with all 33 expected values and all 54 formula strings identical to the final workbooks; their only known difference from the final authoring export is the earlier zero display format. In-memory input change, missing-cell, explicit zero and restore checks passed for the quote quantity and the separate bank receipt. The bank receipt change did not change the operating profit. No live external calls were made.

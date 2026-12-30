# Independent acceptance audit

This is a Python 3.9+ standard-library-only offline CLI test suite. Every fixture is fictional and generated in a temporary directory. It verifies the documented v1 earnings CSV subset and JSON contract, not real Play reports, account eligibility, fee correctness, tax, payout, currency conversion or store outcomes.

Run from this folder:

```sh
python3 fee_acceptance.py /path/to/play-fee-audit
```

Optionally add `--report path.json` for machine-readable evidence. Exit 0 means all expected case results matched; exit 1 means at least one expectation failed. The binary under test itself must exit 0, 1 or 2 as specified for each scenario. Direct symlink smoke is skipped only when creating one is unavailable on the local filesystem.

The fixture suite covers exact CSV column names and reordering, BOM and UTF-16 guidance, quoting/newlines and unknown columns, positive and negative signed-decimal sums, no row deduplication, all documented labels/types, reviewed unknown labels and missing eligibility, country/currency/package/group separation, null sort, exact bounds and malformed data, deterministic JSON, input integrity and CLI/human smoke. The independent Decimal model consumes fixture values directly, never the CLI's CSV parser or output.

The pre-implementation preserved stub was verified to fail all 134 valid/review cases plus UTF-16 conversion guidance (148/284 pass, all passes expected invalid-input cases). A later final implementation run must provide the actual GREEN evidence; the RED run is not a claim of completed functionality.

## Verified results

- Preserved stub: 148/284 cases matched (expected RED; all 58 exit-0 and all 76 exit-1 scenarios failed, plus both UTF-16 guidance checks).
- Final optimized author binary: 284/284 passed (58 exit 0, 76 exit 1, 150 exit 2).
- A separate exact source snapshot compiled offline with Rust/Cargo 1.101.0 (format, clippy warnings-as-errors, all 33 Rust integration tests, locked release build). The independent optimized binary matched the author's binary SHA-256, `4d564d0d141a74a0c026440c41d691e0de2815599fe59fb983e3bf98700d7c8e`, and again passed 284/284.
- Actual tests ran on Linux; no claim of native macOS/Windows, live financial export, or hosted CI verification.

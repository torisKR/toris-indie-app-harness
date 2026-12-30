# Independent security and adversarial audit

## Reproduce

From the crate directory, build the locked release and run the Python
standard-library-only synthetic probe:

```sh
cargo build --release --locked
python3 qa/probe_fee.py target/release/play-fee-audit --seed-cases 500
```

No real earnings CSV, account, or external network is used by the probe.
It creates and checks synthetic inputs in a temporary directory and exits
nonzero on a failed expectation.

## Verified results

Linux, Rust/Cargo 1.101.0. An independent exact source snapshot completed
format check, locked offline Clippy (all targets, warnings denied), 33/33
Rust integration tests, and locked offline release build. The original
author and independent optimized binary hashes matched. The final
adversarial suite passed independently against both release binaries
(813/813 cases, 868 CLI invocations each), and was replayed on the restored
byte-identical release with the same results, including all filesystem cases.

- Source SHA-256: `1ceb41329b5bd4a0823c58feda715d34c9f0faa3c65325ffde58494cd0f5082d`
- Probe SHA-256: `3ca20b2d1e4053e883c28b3178051cd5d941e2827c3fb2af9e30e7b3d94ccc11`
- Tested release binary SHA-256: `4d564d0d141a74a0c026440c41d691e0de2815599fe59fb983e3bf98700d7c8e`

| Category | Cases |
| --- | ---: |
| Valid, grouping, signs, reviewed vs missing, determinism | 22 |
| Byte/row/column/decoded field bounds | 20 |
| UTF-8/UTF-16 and controls | 20 |
| CSV quote grammar, bare CR, blank records and row widths | 20 |
| Header validation | 15 |
| Field grammar/bounds, no partial output | 104 |
| Stable file/directory/symlink/FIFO/read-only checks | 6 |
| Malformed CLI arguments | 6 |
| Seeded independent Decimal aggregate/order oracle | 600 |
| **Total** | **813** |

The 600 seeded cases include 500 deterministic scenario sets and 100
permutations with independently computed Python Decimal totals. The
pre-implementation stub separately failed 46 valid-input checks and four
conversion-guidance checks as expected. A passing invalid case against a
stub is not parser coverage. The final failures count was zero; these
counts are observations, not counts of unique defects.

## Security scope

The reviewed implementation bounds raw reads and CSV dimensions, validates
strict UTF-8/quotes/headers before indexing, accumulates signed decimals
with checked integer arithmetic, and constructs output only after full
validation. No reproducible contract violation was found. The probes
verify generic error categories without arbitrary input echo, no partial
stdout on malformed inputs, and regular input bytes, size, mode and mtime
unchanged. Read access may legitimately alter atime. Valid aggregate values
such as Group ID and unknown labels remain potentially sensitive; do not
publish real output without redaction.

This is not a filesystem sandbox or an atomic TOCTOU guarantee: support
assumes stable local files controlled by the caller. Direct symlinks and
nonregular paths are rejected; racing swaps or symlinked ancestor
isolation were not tested. Broken stdout/pipe behavior was not modeled as
a malformed-input partial-output guarantee. Windows and macOS, actual
Play reports, rate/eligibility correctness, tax, payout, conversion, hosted
CI and dependency-vulnerability databases remain unverified.

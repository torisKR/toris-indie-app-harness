# Independent acceptance tests

When this QA directory is included in the crate root and the release has been built, run from the crate root:

```sh
python3 qa/reward_acceptance.py target/release/reward-guard
```

Or pass the path to any locally compiled candidate, plus `--report <file.json>` to save the individual results. The script uses only Python's standard library and writes generated synthetic test traces in a temporary directory. Direct symlink and FIFO checks run only on hosts which support those operations.

It checks exact structured JSON, including integer/boolean distinction, rejected duplicate output keys, stable error exit codes, and input bytes/mtime invariance. It covers callback observation ordering, replay identity (including JSON key reordering/escape spellings), distinct credit operations, multiple attempts, missing/failing terminal state, field/amount/identifier boundaries, CLI arguments, read-only fixtures, and no sensitive diagnostic echo. Seeded examples are deterministic and synthetic. Maximum supported byte and raw-event count cases are included.

The validator and suite do **not** demonstrate actual SDK callback behavior, receipt authenticity, production balances or revenue, nor platform-wide security. A clean Linux test result is not a macOS/Windows/hosted CI result.

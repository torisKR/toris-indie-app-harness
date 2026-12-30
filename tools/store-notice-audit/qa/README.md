# Independent normalized-notice QA

All records, app IDs, submission IDs, and mailbox-like IDs in the scripts are synthetic. This is an offline acceptance check against the CLI contract; it does not authenticate mail, inspect a store account, determine transfer ownership, confirm iOS publication, establish an installed version, or diagnose a review issue.

After building the crate with its locked dependencies, run from this directory:

```sh
python3 notice_acceptance.py ../target/release/store-notice-audit
python3 notice_cli_smoke.py ../target/release/store-notice-audit
```

The JSON acceptance suite checks exact aggregate counts, exact row keys, integer counts, lexical ordering, five explicit unverified limits, and no report on invalid input. It replays every synthetic case twice and compares exit status, raw output and input SHA256/size/mtime. The human-mode checks include mixed evidence, Korean/space path names, fixed exit 2 for invalid calls, and JSON output invariance against reversed input order. `--report /tmp/notice-qa.json` is optional. The configured 1MiB and 10,000 raw-notice caps are checked before deduplication. No real record, content, personal or account identifier should enter test fixtures.

# Independent reward-guard v1 contract and adversarial review

**Scope:** Strict bounded local JSON fixture parser, state semantics, CLI exits and read-only/invalid-input output contract. Synthetic inputs only. No live SDK/ad provider, actual player/account, real balance, revenue, receipt or release validation.

## Fresh Linux checks (2026-12-29)

- Independent source copy built with Rust 1.101.0, Cargo locked offline; `cargo fmt --check`, `cargo clippy --all-targets --offline --locked -- -D warnings`, `cargo test --offline --locked` (32/32), and optimized `cargo build --release --offline --locked` passed.
- Original stub (unimplemented executable): 240 deterministic cases, 186 expected invalid successes and 54 expected RED failures; 242 invocations.
- Candidate and separately rebuilt release: **740/740** each (240 fixed adversarial + 500 seeded batch-prefix model cases, seed 20261229; 752 CLI invocations each). Exit distribution: 166 exit 0, 342 exit 1, 232 exit 2. Candidate and fresh executable SHA-256 matched. Both test reports byte-identical.
- Independent source review found no unresolved contract discrepancy in these tested cases.

Fixed cases include correct and incorrect callback orders, duplicate earn vs distinct application grants, interleaving, exact event replay and global conflicts, start/finalize/terminal errors, amount mismatches, object-vs-positional array attacks, type confusion, duplicate/missing/unknown keys and escaped duplicates, externally tagged kinds, UTF-8 and malformed JSON, bounded 1 MiB and 10,000 raw events including replays, 10,000 distinct attempts, POSIX direct symlink, directory, FIFO and character-device inputs, deterministic output, and input content/size/mtime non-mutation. The probes assert exact structured reports for valid inputs; invalid inputs must be exit 2 with no stdout and not echo the synthetic privacy sentinel.

Seeded cases use an independent batch/prefix model that derives violations from positions, first start and first finalization, rather than duplicating the streaming transition implementation. They mix valid complete/incomplete traces, arbitrary valid-schema events, interleaved attempts, exact replays and conflicting IDs.

## Reproduce from the reward-guard crate root

```sh
cargo build --release --offline --locked
python3 qa/security_probe.py target/release/reward-guard --report /tmp/reward-guard-security.json --seed-cases 500
```

Use an already cached dependency set for the offline build. The script requires Python 3 standard library only; the tested file-type cases are POSIX/Linux. The report consists solely of synthetic case names, expected and actual exit codes and assertions.

| Artifact | SHA-256 |
|---|---|
| `src/main.rs` | `0539d41a572e5564f42d63cb5fa4182ef91db8d47d98ba67b3a99f0e9fca6267` |
| `tests/cli.rs` | `160025b8bdbce6775d2e5f60615d2df5a74e0dc3eaec30ccb801ba169eb65857` |
| `Cargo.lock` | `12cd66e6001ce0c2d19ba1b1745418e86422daee44cf58e899a0ce1f2412cf2e` |
| `qa/security_probe.py` | `3a4f8361b5f14530bfa819788beaeef1ce5f8afab844129a586900304b2b1021` |
| Author and independent Linux release | `17278240e2dffb627856cc246dbd4d1481d76bb7580156d5370510865088751f` |
| Each JSON probe report | `53348baa79a889d2469661eee76b6b54d7f52ed27a2776e8b6763d2352e6948b` |

## Limits

This is a finite model/probe and source review, not exhaustive security proof or a dependency CVE scan. Read-only stable local files and direct special-file rejection do not constitute a sandbox or defend against malicious concurrent path/file mutation or all indirect symlinks. Invalid input is validated before output; a valid report encountering an output-stream failure may be partially written. Actual SDK callback completeness/order and real grant side effects are not evaluated; an exact replay ID means only that identical normalized records were observed, not that real credit occurred exactly once. Native macOS/Windows and hosted CI were not run in this review. No provider SDK signature, receipt authenticity, real account/app data, credit mutations, or remote repository changes were attempted.

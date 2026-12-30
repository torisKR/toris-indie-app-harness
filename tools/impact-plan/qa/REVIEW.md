# Independent adversarial review — impact-plan v1

Review date: 2026-12-30 KST. Scope: synthetic local Linux, Rust 1.101.0, Python 3.12.16. No real repositories, live CI, stores, credentials, external writes or publication. This is a bounded source/behavior review, not a general security certification.

## Verdict

The frozen optimized prototype matched the conservative declared-path contract on all independent checks. No unresolved false selective, false-empty, malformed-input success, raw-path diagnostic leak, or input modification was reproduced. One in-contract performance amplification was reproduced, then fixed and independently replayed. This does not establish that caller declarations or Git completeness assertions are truthful.

Frozen artifacts:
- `src/main.rs` SHA-256 `9a713a8681a3d161d2bbd3c474cbba2547c1b1cb550e38a24a80e96731697eb7`
- `tests/cli.rs` SHA-256 `b4f4d82c9f917c539a34892def5e070ec8f1180b37e47c6c36392b0f95a74ba8`
- `Cargo.lock` SHA-256 `b91c31ebc708f676c66147884f97ed813b223e8ae1c193dd2dcf743f8f884f67`
- optimized release SHA-256 `d35e59460279a1d9fb5f1757990cb161a1ba666d52143ef95530d9a0db7ae87c`
- independent `adversarial.py` SHA-256 `d4219915d2a91f26a8b2c98b58d7a9b0748559b32a76fab62e461d0b3428e88d`

A separate clean source copy, built from the locked cached dependencies, passed format, clippy (`-D warnings`), 38/38 Rust tests (1 unit + 37 CLI), and optimized release build. The independently compiled binary had the same SHA-256 as the frozen release. Initial baseline likewise reproduced exactly in a separate clean build (initial release SHA-256 `596cbc4811a56ef69d6f4e188b0a944f7ac3cfda06764118407543da30528fc9`).

## Black-box verification

The independent Python oracle compares case-folded slash-segment tuples in both ancestor directions; it does not import or reuse the Rust implementation. Fixed synthetic cases, seeded cases (seed 240930), file-surface checks, and stress cases independently enforce exact JSON types/schema/selected IDs/reason codes, status, no successful JSON on errors, unchanged file bytes/mtime/identity, and repeated output determinism. Error canaries check non-disclosure; source review also confirms generic static diagnostics.

| Category | Frozen author release | Separate fresh release |
|---|---:|---:|
| Fixed valid (root/watch/global/unknown, complete/incomplete, copy/rename, Unicode, prefix, cache regressions) | 47/47 | 47/47 |
| Fixed invalid (strict objects, duplicate fields / positional arrays, IDs, paths, NUL, scores, UTF-8/control) | 196/196 | 196/196 |
| Exact/over boundaries (1 MiB, 4 MiB, count, paths/depth/byte lengths) | 27/27 | 27/27 |
| POSIX file-surface and text diagnostics (direct links, broken links, FIFO, directory, device, missing) | 13/13 | 13/13 |
| Seeded valid | 360/360 | 360/360 |
| Seeded invalid | 160/160 | 160/160 |
| Stress (four bounded worst-shape fixtures) | 4/4 | 4/4 |
| **Total checks** | **807/807** | **807/807** |
| Subprocess calls (including determinism replays) | 836 | 836 |

Counts are tests, not distinct vulnerabilities or app/build results; some overlap Rust unit/CLI and other independent QA.

## Reproduced and corrected CPU amplification

Initial release logic could repeatedly clone/union the same app ID set for every matching ancestor, even when only one app remained excluded and the all-selected shortcut never triggered. The input was valid and within all declared limits:

- 1,000 apps with 64-character IDs. 999 apps each watch the same 9 nested paths; one app is outside all of them.
- 10,000 R100 records with 20,000 distinct old/new paths under the deepest shared prefix.
- Config 292,859 bytes, SHA-256 `f6c6018a9e7ea4b9d70a421fe4015cb9f8af513d1aaf6533e9514013a6d3825b`.
- Changes 827,780 bytes, SHA-256 `fbd7723570b20630d8488bc80e0f0f6346900efddedf883633954b4917fdb606`.
- Correct expected result: exactly 999 selected apps, no fallback reasons; outside app not selected.

Initial release produced correct result but took 52.048 seconds in a suite run. A separate baseline binary repeat took 106.545 seconds under concurrent load. The fixed release caches the normalized, canonical declaration key after its immutable ID set is unioned; every declaration's ID set is at most unioned once per plan. All paths remain parsed and global/unknown reasons still scanned. This limits repeated ID unions to total declared associations (at most 10,000), rather than repeating ~180 million app-ID insertions on this fixture.

On the frozen optimized release, the same full stress check took 0.978 seconds in a concurrent suite run and 0.520 seconds in the direct byte-comparison run. The independently rebuilt release took 0.293 seconds in its suite. The direct baseline/fixed outputs were **byte-for-byte identical**, 67,095 bytes, SHA-256 `89ca1909bcf687dbfc2f2f604f908db16b9fddca6d67401fd8fc8e7f8fbe060d`. These are observed wall-clock timings with varying background load, not a controlled performance guarantee or a universal speedup ratio.

Additional targeted regression cases ensure an already-visited shared declaration does not suppress a later exact or nested watch; global and unknown reasons after prior selection are both retained. The corrected source's instrumentation test asserts exactly 9 ID-set unions for an overlapping-watch fixture. The separate fresh build independently passed that unit test. Four final stress shapes:

| Fixture | Author release observed | Fresh release observed |
|---|---:|---:|
| 10,000 declarations + 10,000 records | 2.497 s | 0.146 s |
| 10,000 rename records / 20,000 unknown path fields | 0.167 s | 0.108 s |
| Almost-all selected with repeating overlapping watches | 0.978 s | 0.293 s |
| 110-segment common prefix, 4,000 distinct paths, 3,583,780 diff bytes | 0.274 s | 0.374 s |

## Source review & residual boundary

- Strict map-only deserialization wraps both config and app records; derived field handling rejects unknown, duplicate, missing and wrong-typed keys. Portable declarations and diff paths have different documented acceptance rules. ASCII fold, slash-component matching, explicit ancestor checks and lexicographic descendant range checks guard against partial prefixes, case aliases, root nesting and rename/copy omission.
- Both input files must be directly regular. Symlinks, direct Windows reparse points (source logic only), oversized metadata entries and oversized actual reads reject before producing a plan. A stable trusted checkout is still required: this is not race-proof file opening, a parent-path symlink sandbox, a hard-link/Unicode canonicalization verifier or a privilege boundary. Native Windows and macOS remain unverified.
- Parsing fully validates every record, even after incomplete/global/unknown fallback. No shell, Git, network, build or deploy operation is performed by the executable. Output contains declared app IDs and reasons, never raw input path values on parse errors. The caller must check exit status; an output I/O failure may leave partial bytes already written.
- A reviewed trusted app inventory must include shared dependencies, build files, lockfiles, config and CI changes in appropriate watches/globals. A changed/untrusted head config can omit real apps or dependencies; the tool cannot prove the dependency graph or diff completeness, and `--complete` is a caller assertion. Do not treat a raw API file list, shallow or truncated diff, failed capture or unsupported status as a complete empty result. Full trusted-inventory validation or CI failure is safer on uncertainty. No actual build, signed artifact, store readiness or approval is certified.

## Repeat

With the frozen source and cached locked dependencies:

```sh
cargo fmt --all -- --check
cargo clippy --offline --locked --all-targets -- -D warnings
cargo test --offline --locked --all-targets
cargo build --offline --locked --release
python3 qa/adversarial.py target/release/impact-plan
```

Use the actual location of `adversarial.py` if kept outside the crate. The script is standard-library Python with POSIX-only filesystem checks; the full independent replay here was Linux only. `--no-stress` skips the four long-shape stress cases; by default all are included. No online service, existing repository, credentials or production inputs are required.

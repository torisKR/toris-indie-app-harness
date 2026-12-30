# Independent acceptance method (impact-plan v1)

This suite was authored against the behavior specification before inspecting the first implementation output. It exercises the executable rather than importing Rust internals. Valid cases use a Python oracle that compares path segment tuples using ASCII-only case folding and symmetric ancestor relations. Cases with simultaneous maximum declarations and fields have an analytical expected selection. Invalid cases assert exit 2, no successful stdout, and no tainted input in diagnostics.

Every normal fixture is run twice; exact exit/stdout/stderr determinism, JSON shape/types and expected values, and unchanged source-file SHA-256, size and mtime are checked. Temporary synthetic inputs and Git trees are created only under the acceptance script's own directory and removed when done. Git test repositories have no remotes and no commits; the tests obtain local tree OIDs via `git add` and `git write-tree`. They exercise genuine NUL-separated name-status diffs including a copied file, rename, deletion, Unicode/space names, 351 and 3,001 file lists (with a relevant app last), a changed mode-160000 gitlink ancestor, and a file type change. The external `git` command is used by the QA suite only; the audited executable does not invoke Git.

Example command from the crate directory after a locked release build (adjust bin extension/platform as needed):

```sh
python3 qa/acceptance.py target/release/impact-plan --report qa/run.json
```

The full synthetic suite includes 600 reproducible randomized valid plans (seed 350919). The precedence and caching regressions explicitly cover late parent/descendant owner discovery and global/unknown reasons after all app IDs have been selected. There is no real app, real release, account, remote CI or store integration in this QA. Actual execution is Linux only; native macOS/Windows and broader filesystem race behavior were not validated. The suite needs Python 3 and Git, and the file-type/symlink checks depend on local filesystem capabilities; CI publication should run its Linux leg until native behavior has been independently validated.

Pre-optimization: debug 853/853, then expanded release and independently rebuilt release 859/859 each. The first expanded replay was corrected after the acceptance fixture accidentally included 10,001 declarations due to a shallow Python copy. The product correctly rejected that invalid fixture. The corrected fixture asserts exactly 10,000 root/watch/global entries, 10,000 raw rename records and 20,000 distinct path fields. No production change was required for that fixture error.

## Frozen optimized release acceptance

- Final release SHA-256: `d35e59460279a1d9fb5f1757990cb161a1ba666d52143ef95530d9a0db7ae87c`.
- Final harness SHA-256: `19fd946385f792a34d9cebd7ccc91059e8cfa82f403670339bb4491294a8810b`.
- Final release replay: **864/864 passed**, zero failures (54 fixed, 166 negative, 24 boundaries, 13 CLI/file, 7 actual Git and 600 seeded), 1,726 executable invocations. Elapsed 61.476 seconds under concurrent test/build load; not a benchmark.
- Performance refinement coverage: repeated matched declarations, overlapping parent and child watches, and late discovery of unseen app owners. No correctness regression found.
- Independent fresh-copy source hashes: Cargo.toml `3731422844fde8a7e66756372344464315d1b227e004e91d7d0abd3f2fb50b03`, Cargo.lock `b91c31ebc708f676c66147884f97ed813b223e8ae1c193dd2dcf743f8f884f67`, src/main.rs `9a713a8681a3d161d2bbd3c474cbba2547c1b1cb550e38a24a80e96731697eb7`, tests/cli.rs `b4f4d82c9f917c539a34892def5e070ec8f1180b37e47c6c36392b0f95a74ba8`.
- Independently rebuilt in a fresh isolated source directory on Linux with Rust and Cargo 1.101.0: format, locked/offline Clippy with warnings denied, 38/38 Rust tests, locked/offline release build all passed. Release binary SHA-256 was exactly equal to the author's frozen optimized build.
- The independently rebuilt binary also passed **864/864** on the full external suite (same breakdown, 1,726 invocations, 26.908 seconds without the same high concurrent load), with no input mutation or deterministic replay discrepancy. Neither wall time establishes a performance guarantee.

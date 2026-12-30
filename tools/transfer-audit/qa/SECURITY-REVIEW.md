# Independent local security and contract review

The initial review reproduced six malformed-schema false successes: positional
arrays could stand in for the root object, every event object, or a single
event object; externally tagged enum maps such as
`{"requested":null}` could stand in for the string-valued kind on all events,
the initial request, or a final evidence item. Each otherwise complete ledger
incorrectly exited 0. The fix uses object-only deserialization and a
string-only kind deserializer, preserving duplicate/missing/unknown-key
rejection. The six regression inputs now exit 2 with no partial stdout.

## Reproduce

From the transfer-audit crate directory, use Python 3 on a POSIX system
(the fixed-case suite tests symlinks and FIFOs). Dependencies must already be
cached to build offline.

```sh
cargo build --offline --locked --release
python3 qa/probe.py target/release/play-transfer-audit /tmp/probes.json
python3 qa/property_probe.py target/release/play-transfer-audit /tmp/property-probes.json
```

The inputs are entirely synthetic. The probes create temporary files, invoke
the CLI, check exit codes and reports, and emit the requested result JSON.
The seeded suite (seed 20261229) tests 100 valid interleaved ledgers, 100
global-ID conflicts and 100 transitions/evidence attempts on absent pairs.

## Recovery rerun

The scripts were recreated from the historical review's tool writes; the
original script hashes and raw logs are unavailable, so original-byte identity
is not asserted. A fresh offline recovery build of the corrected source was
tested on Linux on 2026-12-29:

| Test suite | Pass | Exit counts (0 / 1 / 2) |
|---|---:|---:|
| Fixed adversarial probes | 170/170 | 7 / 22 / 141 |
| Seeded state/group probes | 300/300 | 6 / 94 / 200 |

All six previously reproduced malformed-schema cases returned exit 2.
The run used source `src/main.rs` SHA-256
`770916e81cf35fb754166b81aa84423f8487b82a04d0ed8abd603feb3d095b51`
(the previously reviewed source digest) and recovery executable SHA-256
`65de8075a250721968a181b4f8bf14c7e7337ff52b5188682e2ccfbb22e0a6a2`.
Raw rerun output was checked locally and is not included here.

## Scope and limitations

Tests cover ordered lifecycle transitions, all seven individual missing-check
cases, global-ID idempotency/conflicts, cross-batch/package isolation, strict
JSON structure/types/duplicate keys, malformed UTF-8 and control characters,
identifier lengths, 1 MiB and 10,000-event boundaries, direct symlink/FIFO
rejection, deterministic output, suppressed raw invalid input/path diagnostics,
and unchanged hash, size and mtime of stable regular-file inputs. This is
bounded regression/model testing, not exhaustive fuzzing or formal verification.

The tool is an offline audit of **manual attestations**, not a validator of
authentic ownership or Google policy compliance. No store, account, billing,
ad, order, payment or external API was accessed. An altered ledger cannot
establish real-world evidence. Parent path components may resolve symlinks:
the CLI assumes a stable caller-selected local file, not a hostile concurrent
filesystem, and is not a sandbox. Windows reparse behavior and native macOS
and Windows execution were not tested by this review. No dependency
vulnerability-database scan or hosted CI pass is claimed.

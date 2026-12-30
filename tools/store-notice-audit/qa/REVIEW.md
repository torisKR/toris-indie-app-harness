# Independent synthetic security review

Scope: the offline, read-only store-notice-audit CLI and synthetic normalized records only.

- Source SHA-256: `00fcc3143c22e75103b0618b161fcd0e750a90bc199cfd244df40773ef795337`.
- Original review: author debug/release and independently rebuilt Linux release each passed the same **260/260 adversarial** and **500/500 seeded model** cases; independent Rust 1.101.0 fmt, clippy, 37 integration tests, and release build passed.
- Recovery replay: both standalone scripts were restored byte-for-byte, checked against their original SHA-256 values, then rerun against the recovered Linux binary SHA-256 `44d0a023a55e3400727d19831ef2c3246ba3f3fdcfa4a9b669ae68edecc485fa` with the same source hash. Security: **260/260** (24 valid exit 0, 236 invalid exit 2); seeded model: **500/500** (200 valid exit 0, 300 invalid exit 2). No defect requiring a code change was observed.

Coverage includes strict object/string/null fields and duplicate-key aliases; cross-app/version submission conflicts, same-thread distinct notices, duplicate message IDs, deterministic sorted output and explicit not-evaluated limits; ASCII and byte/event bounds; generic errors, input SHA/size/mtime preservation, direct symlinks and ordinary nonregular files including Linux FIFO. Seeded tests use a fixed random seed, synthetic ground-truth groups, permutations, exact replays and conflict mutations. Counts may overlap and are not distinct vulnerabilities.

Run from the crate directory on Linux after building:

```sh
python3 qa/probe.py target/release/store-notice-audit /tmp/notice-probe.json
python3 qa/property_probe.py target/release/store-notice-audit /tmp/notice-model.json
```

Script SHA-256 values:

- `probe.py`: `bb6c1a586ed7cc68b23023e1f8497a3cef4c20e53ebebc00b2add72ff4d02ab5`
- `property_probe.py`: `ec750d9637a440cea8c3689310c57bba9f892d4471d0cc3d80bf45ab4d93ddba`

No real mail, private identifiers, store/account state, network calls, deployment, macOS/Windows execution, or hosted CI were used in this security review. Stable local paths are assumed; this is not a filesystem sandbox, TOCTOU defense, message authenticity check, or proof of live ownership, installed version, rollout, iOS public release, or review reason.

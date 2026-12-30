# Independent security review: ci-head-audit v0.1

Scope: synthetic offline inputs and source for the new Rust CLI. No live GitHub access, branch-protection evaluation, review authorization, remote mutations, or native macOS/Windows testing.

## Source design
- Strict map-only wrapper at all struct boundaries; deny_unknown_fields + derived duplicate-field/missing-field checks, explicit nullable conclusion, strings for status/conclusion with exact enum validation, strict unsigned integers and version/SHA/name bounds.
- Every observed check is validated and every run ID globally deduplicated before filtering wrong-head or unrelated evidence. Matching uses exact name and app ID, then exact head SHA. One successful completed run can satisfy a requirement; two matching runs always become ambiguous, independent of their order/IDs. Non-completed/neutral/skipped/etc. are not success; snapshot_complete=false always blocks.
- Input is bounded to 4 MiB plus one-byte detection, with pre-open and handle metadata checks. Unix O_NOFOLLOW/O_NONBLOCK defend direct symlink and metadata/open FIFO substitution races; exact regular-file handle is inspected. Windows uses OPEN_REPARSE_POINT and rejects reparse metadata, but no Windows execution evidence. Parent path/same regular file replacements remain a trusted-path assumption, not a sandbox. Prefer fixtures created in a stable trusted directory.
- Static error messages avoid dumping arbitrary observed values or escape sequences. Human names are Rust-debug escaped; exact names reject Cc, leading/trailing Unicode whitespace, and documented formatting/line controls. Exact equality still does not address all Unicode lookalikes. JSON contains only required check names/app IDs, exact head, verdicts and completeness flag.
- 4 MiB decode bound and 10,000 run/256 required record limits constrain memory; BTreeMap required identities + BTreeSet run IDs avoid repeated full scans.
- No unsafe Rust in this source. Unix-only libc flag constants are used through standard Rust OpenOptions; dependencies are locked. This is not a dependency audit or exhaustive vulnerability proof.

## Non-negotiable trust boundary
The local snapshot's required list may be incomplete, its claimed head or app IDs forged, and its completeness boolean false in reality. An attacker controlling the input can synthesize pass evidence. This is *expected* for the explicitly offline normalizer, not authorization. Acquire required checks from trusted reviewed policy and exact head from authenticated PR state; collect all relevant current runs with pagination/filter scope reconciled; never cherry-pick a succeeded retry or silently omit missing pages. Revalidate PR head, base/ruleset requirements, all applicable status checks/jobs, and independent review in the actual hosted CI/merge gate. Local pass alone never establishes remote CI success, provenance, or review.

## Independent executed evidence (Linux)
Built from the candidate with separate target directory: Rust 1.101.0, cargo build --offline --locked --release, exact pre/post source hashes unchanged. The first dependency-prewarm attempt overlapped the implementation adding libc: it failed unresolved crate; a fresh exact locked build succeeded. That was a concurrent development state, not a defect in the final crate.

- Source SHA256: fd4096b879c8e873939f8ba207a62f230efe437bc9c793b09d1c7d38eb0eb5ad
- Test SHA256: 1921b2efe255f010ee6b36e4671408ab6d1228cbeeb5c138e59882e8b9d2d697
- Cargo.lock SHA256: d872d322964ac4a2c51134eb799643e123636dbb8dd781e696a09935dade3e11
- Release binary SHA256: b39747603e7f09b6a20015e88a59b1a9641bb7a1222eb89abde3ae14d2b4d3af

Run the independently authored Python suite: `python3 qa/adversarial_ci.py path/to/ci-head-audit --report /tmp/ci-security.json`. No network or external account use.

1,288/1,288 assertions passed, 1,288 CLI invocations, 28.963 s wall elapsed:
- 18 identity/ambiguity and 14 status/conclusion checks
- 11 name acceptance/exact identity and 266 display-control cases, including all approved supplemental tag-code points
- 236 malformed and 16 duplicate-key cases
- 10 limits (4 MiB exact and over-cap, max counts, max u64, long-name multi-record ambiguity)
- 7 CLI/usage and 6 filesystem checks
- 64 synthetic parent-directory symlink swaps between regular file and FIFO: 20 legitimate passes, 44 rejected with exit 2, no hang or invalid pass
- 320 seeded valid expected-oracle cases and 320 seeded malformed mutations

Unix socket creation denied by execution sandbox (informational skip; not counted). File-growth cap verified by code inspection and exact/+1 byte inputs, not reproducible concurrent append timing. No native Windows/macOS proof. Finite stress tests do not establish universal resource guarantees. Independent suite source/report retained separately. No reproducible defects observed in tested build. Safe to proceed with local candidate packaging subject to root review; not permission to merge or claim hosted CI.

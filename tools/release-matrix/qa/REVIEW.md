# Independent AAB identity-subset security review

## Reproduce the tests

From the release-matrix crate:

    cargo build --release --offline --locked
    python3 qa/adversarial_aab.py target/release/release-matrix --report /tmp/aab-security.json --official examples/official-aab-fixtures/base/original.aab
    cargo test --release --offline --locked --all-targets

Omit --official for synthetic-only tests. The optional argument selects this repository's exact, hash-checked original AAPT2/bundletool base fixture and its two companion major-code and version-name-reference examples, not arbitrary production bundles. The script writes only synthetic temporary files, invokes no Android tooling, and accesses no store, network, signing or credentials.

## Independent executed evidence

Built complete candidate in a separate target directory using Rust 1.101.0 Linux, cargo build --release --offline --locked. Source hash sets were identical before and after compilation and after test replay. Final optimized release SHA-256: 2e5d0d1025539f92c64cf0dbe3af8fb8fb70b48419fb6539bfa6dd668df1ddee, identical to author. Source/lock SHA-256:

| File | SHA-256 |
| --- | --- |
| src/aab.rs | d9eb441cb3b4fc10b2a045e264c17770209968f75af54b61d8f09af567b72d47 |
| src/archive.rs | e97312c77d1ca50ca2642fc68f9d1ca3764c8fd628565f91a84f1ed01381d35b |
| src/plan.rs | 4a1c0742021efab46d22c4b03bf648eeb2b7f1a7f6a00ea286a7e687914c1311 |
| src/main.rs | eb0bc86b664c3ebf64b55c70491277413284946e57067eeba28f355c63ebc0f4 |
| Cargo.lock | ea78e91aead0c1528b28c97b1b261b2b1e3f43590cf76a04155625e92013c24b |
| tests/aab.rs | 7fb8462f3779640a860ab73ab227b3e320b39c2386fbea39641e92bf796723d3 |
| tests/cli.rs | 6fb17ce5c524339ec6c6b49842cfc16b3199a00629a167c6ca60ac7b8fd6710e |

**1,218/1,218 independent CLI cases passed** (seed 179009799; zero failures/advisory-only cases; 8.011 s wall time in one local run). Compared exit code/outcome and exact observed identity/hash where appropriate, no observed identity/hash on incomplete slots, no deceptive Unicode in invalid plan/metadata outputs, no temporary path/private sentinel in diagnostics, input artifact unchanged.

- 96 identity/namespace/resource-ID/raw-vs-compiled/primitive/role cases.
- 41 malformed protobuf/tree cases, including canonical varint bounds, duplicate singular and oneof fields.
- 74 ZIP structure/alias/descriptor/range/header/CRC/exact-DEFLATE cases.
- 6 resource bounds (depth, 22,000 child events, expanded metadata size/ratio, compressed size).
- 532 invisible display-control cases: all 133 additional disallowed codepoints in raw-only, compiled-only, raw+compiled, and matching plan values.
- 220 seeded valid or safely mismatching cases and 220 seeded invalid cases.
- 24 additional valid or safely mismatching controls, including 255-byte package names, 128-byte UTF-8 version names, Korean names, feature-module isolation, signed/unsigned descriptors and exactly 4 MiB compressed marker/manifest streams. These large streams use independently generated zero-output nonfinal blocks followed by a real final stream; Python zlib confirms complete stream and exact output.
- 5 genuine-tool fixture checks: original AAPT2/bundletool base package/version/build/hash match, same fixture with wrong expected build, corrupted signed descriptor, major-code fixture incomplete, version-name-reference fixture incomplete. All three are tiny unsigned original examples, not installable or production releases. The last two pass bundletool validation but are intentionally outside the supported identity subset.

Final report FINAL_SECURITY.json SHA-256 ba6241c27e9adfda512282102acab926c2286ce6c38faf945031aed81fbbca36. Independent complete Rust release suite passed: 28 AAB + 38 existing release/IPA cases, 66 total. No hosted CI/PR, macOS/Windows native execution, real app SDK, installability or store operations verified.

## Reproduced failures and fixes

Directly reproduced on earlier release binary SHA-256 52d46da230470770b97211c2aa68990b00710f78d1874fed945990d89ac4c59d. Converted advisory observations to mandatory fail-closed tests after agreeing supported scope; final replay reran every case.

- Five ZIP cases previously matched with contradictory DOS directory bits (marker/manifest with both unspecified and Unix regular file mode, and another regular member), plus three DOS volume-label-bit cases. Final AAB ZIP checks reject contradictory type bits.
- Four selected/marker DEFLATE cases previously matched with garbage bytes or a second complete stream inside the declared compressed range despite correct decoded bytes/CRC. Two complete streams with compressed size above 4 MiB also falsely matched; independently generated nonfinal empty blocks followed by genuine final stream, zlib verifying exact same output. Final AAB selected/marker decoder caps compressed input at 4 MiB and expanded output at 2 MiB, requires raw DEFLATE StreamEnd, exact input/output counts and CRC. Exactly 4 MiB succeeds, 4 MiB + 1 incomplete. Two missing-final-block probes already failed before the change and still fail.
- U+202E versionName previously returned mismatch with deceptive observed string in raw/compiled/both forms; identically deceptive plan produced match. New AAB plan/observed guards reject all 133 tested supplementary invisible controls in all four locations without echoing them; ordinary Korean accepted.
- Valid 255-byte package names previously returned incomplete in all three literal forms because version string cap was inadvertently shared; corrected distinct package bound, exact positive controls and rejection at 256 B. This was conservative false negative, not false-positive release.
- During source review identified isFeatureSplit resource-ID alias conflict. Author reproduced earlier false match under another QName with ID 0x0101055b, added RED/GREEN regression. Final independent alias probe incomplete.

Independent old-binary replay therefore observed **15 former match cases** (8 DOS type contradictions + 4 trailing stream + 2 compressed limit + 1 matching deceptive plan), plus 3 deceptive mismatches and 3 false-incomplete package controls, now corrected. These are correlated test variants, not 15 distinct vulnerabilities. Feature-split alias regression was separately reproduced by author on preceding intermediate binary, not included in those 15.

## Review boundaries

The AAB path validates bounded classic ZIP central/local structure, unambiguous descriptors, one exact base manifest and top-level marker. It reads/decompresses and checks CRC of those two selected entries, not all other members. BundleConfig.pb is a presence/layout/bytes/CRC marker, not semantically validated. The tool cannot fully validate resources, all bundle or module semantics, APK output, signatures/signing identity, installability, SDK/store behavior or provenance. Supported identity fields follow exact namespace/local name/framework ID and conservative raw/compiled value agreement. Unsupported encoding, unresolved references, split manifests, nonzero major code and unknown/ambiguous identity metadata fail closed. Unicode restriction improves report safety, not a general confusable detector. Classic ZIP only; no ZIP64 or alternate paths. Explicit data-descriptor support confined to AAB, preserving IPA behavior (38 existing tests). Raw flate2 reuses previously locked zlib-rs backend; not exhaustive vulnerability or licensing review.

The exact artifact's before/after SHA pertains to stable trusted distribution inputs, not a filesystem sandbox or resistance to privileged concurrent substitution. A local match does not authorize signing, shipment, submission, merge or store release. No reproducible failure remained within the stated supported subset in final fixture tests.

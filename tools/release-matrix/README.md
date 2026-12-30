# Release Matrix

**Catch a mismatched mobile release candidate before your upload step.**

Release Matrix compares a declared batch of artifacts to the packaged app identity, marketing version and build number. It reads the packaged IPA's main Info.plist or a supported Android AAB base-module protobuf manifest rather than source configuration or filenames. It computes SHA-256 and deterministic, machine-readable results. Any optional independently recorded `expected_sha256` must also match after successful stable inspection. No upload, credentials, external service, or runtime network is needed.

This is an offline metadata verification tool. Identity inspection supports a bounded IPA and Android App Bundle (AAB) subset; valid archives may still use unsupported features and return exit 2. A matching declared digest cannot override unsupported identity inspection. A match is a local observation, not a full package validation, provenance proof or release authorization.

**한국어:** IPA 및 제한된 AAB 메타데이터에서 실제 앱 ID·버전·빌드 번호를 읽고 계획과 비교하며 선택적으로 신뢰하는 최종 빌드의 `expected_sha256`도 검사합니다. 설치·서명·배포 여부를 검증하지 않으며 미지원 입력은 추측하지 않습니다. [Android 가이드 (KO/EN)](docs/AAB-IDENTITY.md)에서 합성 예제와 제약을 확인하세요.

## Try it on entirely synthetic inputs

Start with the [bilingual quickstart](../../docs/QUICKSTART.md#run). Run the separate examples below from `tools/release-matrix`. Prerequisites: rustup and toolchain 1.101.0; Python 3 for generating fixtures. Cargo initially downloads locked public dependencies. The verifier has no network feature.

```sh
python3 examples/generate_demo.py --out demo-ok
cargo +1.101.0 run --locked -- verify --plan demo-ok/release-plan.toml --dist demo-ok/dist --format json

python3 examples/generate_demo.py --out demo-bad --bad-build
cargo +1.101.0 run --locked -- verify --plan demo-bad/release-plan.toml --dist demo-bad/dist
```

The generator creates new directories and refuses to overwrite them. The fixtures contain only original synthetic plist metadata; these are **not installable IPA apps**. The first command should verify two slots (XML + binary plist); the second should report BUILD_MISMATCH and exit 1. Inspect the exit status in the terminal.

### Android / mixed fixtures

```sh
python3 examples/generate_aab_demo.py --out aab-ok --scenario match
cargo +1.101.0 run --locked -- verify --plan aab-ok/release-plan.toml --dist aab-ok/dist --format json

cargo +1.101.0 build --locked --release
python3 examples/verify_aab_examples.py ./target/release/release-matrix
```

The generator makes original, deliberately non-installable metadata fixtures. Choose a new output directory and try `--scenario mismatch` (wrong build, exit 1), `--scenario incomplete` (text XML, exit 2), `--scenario mixed` (AAB plus IPA, exit 0 if both match), or `--scenario streamed` (Deflate with classic data descriptor, exit 0). These are synthetic protobuf examples, not SDK-built packages. See the [bilingual AAB identity guide](docs/AAB-IDENTITY.md) for exact scope and limitations.

## Your plan

```toml
schema_version = 1

[[slot]]
id = "forest-ios-production"
platform = "ios"
artifact = "forest.ipa"
app_id = "com.example.forest"
version = "1.4.0"
build = "27"
destination = "1234567890"

[[slot]]
id = "forest-android-production"
platform = "android"
artifact = "forest.aab"
app_id = "com.example.forest"
version = "1.4.0"
build = "130"
destination = "com.example.forest"
# Optional: replace the illustrative digest with the trusted final build digest.
expected_sha256 = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
```

`artifact` is a portable relative path within the specified dist directory. Slot IDs, paths (including case-insensitive equivalents), platform/app IDs, and platform/destination IDs must be unique. `destination` for iOS is a **declared numeric App Store Connect ID, not verified remote association**. For Android, `build` is a canonical positive decimal versionCode string and `destination` must equal the declared application ID; this is not a verified remote destination. IDs are examples, not real credentials.

For either platform, optional `expected_sha256` is exactly 64 lowercase ASCII hexadecimal characters. Record it after intended signing and before handoff in a trusted build step, not from a received candidate. Omit it for identity-only checks; older binaries reject the new field. See [the copyable own-artifact walkthrough](../../docs/QUICKSTART.md#your-artifact).

```sh
release-matrix verify --plan "release-plan.toml" --dist "./dist" --format json
```

- 0: complete, exact local identity and any declared digest match for every slot
- 1: known mismatch (missing, extra, identity/version/build, a different successfully inspected digest, duplicate verified content)
- 2: invalid, unsupported, unsafe, unreadable, or incomplete input; incomplete evidence takes precedence over known mismatches in other slots

A JSON result includes the exact plan SHA-256, artifact size and SHA-256 where stable inspection succeeded, expected/observed identity, slot status, and findings. `expected_sha256` is included only where declared. A digest mismatch is `ARTIFACT_SHA256_MISMATCH`; incomplete metadata inspection has no verified observed identity or artifact hash, even with a declared pin. Output is sorted and deterministic; it does not disclose absolute paths or raw parser errors. Declared/observed identifiers, versions, and relative artifact paths are included in JSON, so review before sharing.

## Security boundaries and limitations

- Read-only input handling, no archive extraction. Classic single-disk ZIP only, Stored/Deflate, UTF-8 member names. The central-directory namespace rejects ASCII-case aliases (including implicit directories), duplicate names and file/ancestor conflicts. For IPA, exactly one top-level Payload/*.app namespace is permitted, including directory entries without a plist. For the selected IPA Info.plist only the UTF-8 filename flag and (for Deflate) compression-option flags are allowed. The AAB subset permits those flags plus bit 3 for a validated classic data descriptor, checks all indexed local headers, and requires contiguous members with no gaps before the central directory. AAB descriptors must have zero local CRC/sizes and exactly agree with the central CRC/sizes and member boundary; contradictory DOS directory/volume flags and unsupported ZIP64/Unicode-name/encryption extras are blocked. The two selected AAB members also require complete raw compressed-stream consumption, exact size and CRC, with no trailing or concatenated streams. **IPA Info.plist data descriptors remain unsupported.** Keep the original signed artifact; do not re-zip it to force a match. ZIP64/multidisk and unsupported selected metadata must not pass.
- Bounded plan (1 MiB, 256 slots), dist inventory (20,000 entries, depth 16, 32 GiB total / 2 GiB per package), ZIP central directory (64 MiB, 50,000 entries), member name (1,024 bytes), extracted metadata (2 MiB, maximum ratio 200:1; AAB selected compressed input separately capped at 4 MiB), bounded metadata syntax (plist depth 32 / 20,000 events; protobuf XML depth 32 / 20,000 fields).
- Actual main-app `Payload/<name>.app/Info.plist` must be uniquely identified. The parser supports UTF-8 XML with one closed <plist version="1.0"> envelope, one dictionary child and EOF, and bplist00. Bare dictionaries and truncated wrappers are rejected. Nested extension plists and unrelated metadata are not treated as identity.
- AAB: selects the exact `base/manifest/AndroidManifest.xml` member and requires a regular root `BundleConfig.pb` marker; marker size and CRC are checked, but its content is not interpreted. Reads the supported protobuf XML subset of package, versionName and positive compiled decimal versionCode (at most 2,100,000,000). Exact namespace and framework resource IDs, unambiguous fields, and matching raw/compiled representations matter. Package and versionName have distinct 255/128 UTF-8-byte bounds; AAB expected and observed versionName reject explicit invisible/display controls. No resource reference resolution, nonzero versionCodeMajor, feature-split inference, plain-text XML or APK/AXML fallback. See the [AAB guide](docs/AAB-IDENTITY.md). This is not a full Android bundle validator.
- Hashes are streamed from the same open file before and after inspection; observed modifications cause failure. A declared digest is compared only after stable inspection succeeds. Recheck the exact bytes immediately before handoff. Run on a trusted, stable CI workspace; no guarantee against adversarial filesystem races.
- No signing or provisioning-profile verification, store-policy checks, installability, upload or review approval. This is not cryptographically signed provenance, a complete XML DTD/ZIP validator, a full Unicode filesystem canonicalization engine, or a malware scan. Only the selected IPA plist or the AAB base manifest and BundleConfig.pb marker are fully read and CRC-checked; other member contents are not validated.
- **Not implemented:** complete AAB validation and unsupported ZIP/protobuf variants; APK support; receipt recheck; verification of actual store destination; runtime/device validation.
- Public source and PRs are available. [PR #2 hosted CI](https://github.com/torisKR/toris-indie-app-harness/actions/runs/52711655289) passed synthetic fixture and quick-demo smoke tests on Linux/macOS/Windows at its exact head, before the plan-pin feature. Independent AAB acceptance/adversarial probes ran on Linux only. These are not real-device tests or verification of later commits.

## Development

```sh
cargo +1.101.0 fmt --all -- --check
cargo +1.101.0 clippy --locked --all-targets -- -D warnings
cargo +1.101.0 test --locked --all-targets
cargo +1.101.0 build --locked --release
```

The hand-built examples use original synthetic metadata, including binary plist, protobuf wire data and ZIP encoding. Separately, the three bundled original metadata-only AAB fixtures were compiled with official AAPT2 and assembled/validated with bundletool: one supported literal match and two intentionally unsupported identity variants. They are unsigned and not production apps; see [tool reproduction](docs/AAB-EVIDENCE.md). For issue background, see [Expo wrong repack build](https://github.com/expo/eas-cli/issues/4458), [Expo wrong submit package](https://github.com/expo/eas-cli/issues/3563), and [Fastlane mixed schemes](https://github.com/fastlane/fastlane/issues/17593). The project cannot detect a vendor's internal routing bug when the vendor receives correct inputs.

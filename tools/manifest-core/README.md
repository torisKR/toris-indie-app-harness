# Indie Harness — private manifest planner prototype

Validates a versioned per-app manifest and its declared paths in a monorepo. It emits a deterministic plan; it never runs a stack/SDK command, creates a project, installs dependencies, signs, or deploys an app. This is a manifest-and-paths-only check, not a build or release gate.

## Quick start (local)

Use an installed Rust/Cargo toolchain. The prototype was tested with Rust/Cargo 1.101.0 on Linux. With the pinned dependencies already cached:

```sh
cargo build --locked --offline
cargo run --locked --offline -- plan --root examples/demo --manifest manifest.json
cargo test --locked --offline
```

The sample app folders are deliberately synthetic; they only illustrate path declarations and do not claim to be functioning apps.

A successful plan is one JSON line containing `schema_version: 1`, `mode: "plan"`, `scope: "manifest-and-paths-only"`, `executed: false`, and apps/platforms sorted by name. No timestamp or absolute host path is emitted. Exit code 0 means manifest/path checks passed; exit 2 means arguments, parsed schema, paths, platform declarations, or output could not be validated. Invalid plans emit no successful JSON (output I/O errors, e.g. a broken pipe, may leave bytes already written).

## Manifest v1

```json
{
  "schema_version": 1,
  "apps": [
    {"id": "demo", "root": "apps/demo", "stack": "expo", "platforms": ["android", "ios"]}
  ]
}
```

Create the declared directory before running the planner. IDs are unique lowercase ASCII slugs of 1–64 characters, beginning with a letter and not ending in a hyphen. App roots are existing, disjoint, portable relative directory paths with exact spelling. Each root segment uses ASCII letters, digits, period, underscore, or hyphen; separators are forward slashes. No dot/dot-dot segments, empty segments, trailing dot, drive prefix, backslashes or Windows reserved base names. Roots also use ASCII case-insensitive overlap checks to avoid cross-host aliases.

`--root` points to an existing physical directory; on Unix use its canonical path if absolute. A relative `--manifest` is interpreted relative to that root; an absolute manifest must remain inside it. Both spellings apply the same portable segment, exact spelling, depth and directory scan limits to the path inside the root. Symbolic links/reparse points are rejected on resolved path components. The directory spelling audit is limited to 4,096 entries per visited directory and 65,536 entries total, cached by path; oversize directories fail closed rather than under-counting. JSON size is limited to 1 MiB, app count 1,000, path size 4,096 bytes and depth 128.

Supported **declarations**, not observed SDK capabilities:

| Stack | Accepted platform strings |
|---|---|
| expo | android, ios, web |
| react-native | android, ios, macos, web, windows |
| flutter | android, ios, linux, macos, web, windows |
| godot | android, ios, linux, macos, web, windows |

## Boundaries

- No SDK detection, actual target/engine compatibility check, package install, build, test execution, cloud call, signing, submission or deployment.
- No arbitrary manifest commands or unknown/duplicate fields. JSON parser diagnostics omit arbitrary field names/values.
- Path inspection is not an OS sandbox or a guarantee against concurrent filesystem mutation. The planner reads directory metadata and one manifest; it does not recursively certify app contents or scan all dependencies. Run against a trusted stable checkout. Bind mounts and hard-link identities are not certified.
- Windows reparse point handling exists in conditional source but has not been run natively. macOS and Windows end-to-end checks remain unverified.
- A valid plan is not evidence of an application's functionality, successful build, publisher identity, device compatibility or store readiness.

## 한국어 요약

앱별 ID, 상대 경로, 프레임워크, 선언 플랫폼을 JSON으로 등록하고 `plan`으로 검증하는 **읽기 전용** 초안입니다. SDK 확인이나 빌드·실행·배포는 하지 않습니다. 성공은 manifest와 경로가 유효하다는 뜻에 한정되며 스토어 출시 가능 여부가 아닙니다. 앱 경로가 충돌하거나 허용 범위를 벗어나거나 입력이 불완전하면 종료 코드 2로 실패합니다. Linux에서만 실제 테스트했습니다.

# Android AAB identity checks / Android App Bundle 식별 정보 검사

**Local identity preflight, not Android bundle validation. / 로컬 식별 정보 확인 도구이며 Android 번들 유효성 검사기가 아닙니다.**

Release Matrix reads the **packaged artifact itself**, not the Android project's source `AndroidManifest.xml`, Gradle configuration, filename or a sidecar. The AAB extension is a conservative subset parser for the base module's compiled manifest. A valid bundle may be outside that subset; an unsupported artifact returns exit 2 rather than a guessed match. Optional `expected_sha256` is compared only after stable inspection succeeds.

---

## 한국어

### 1. 어떤 문제를 해결하나요?

하나의 모노레포에서 비슷한 이름의 Android/iOS 앱을 동시에 빌드하면, 다른 앱의 AAB나 이전 빌드가 제출 단계로 전달될 수 있습니다. Release Matrix는 계획에 기록한 앱 ID, 표시 버전, 빌드 번호를 **실제 패키지에서 읽은 값**과 비교합니다. 신뢰하는 최종 빌드에서 독립적으로 기록한 해시를 선택적으로 `expected_sha256`에 고정할 수 있습니다. 동일한 파일을 읽기 전후에 SHA-256으로 검사하고, 기대값과 관측값, 검증된 파일 SHA-256을 JSON으로 남깁니다.

아래 Python 예제는 **직접 만든 합성 데이터**입니다. AAPT2, Gradle, Android Studio, bundletool 빌드의 산출물이 아니며 설치 가능성이나 Google Play 제출 가능성을 보여주지 않습니다. 이 예제와 별도로, 원본 최소 테스트 manifest를 공식 AAPT2·Android SDK·bundletool로 변환하고 검증한 [도구 재현 기록](AAB-EVIDENCE.md)을 확인할 수 있습니다. 실제 서비스 앱이나 서명·설치 시험은 아닙니다.

### 2. 합성 예제 체험

`tools/release-matrix` 디렉터리에서 실행합니다. rustup에 설치된 Rust 1.101.0 툴체인과 Python 3가 필요합니다. Cargo 최초 빌드 시 잠금 파일에 명시된 공개 의존성 설치가 필요할 수 있지만, 만들어진 실행 파일은 인터넷이나 계정을 사용하지 않습니다.

```sh
python3 examples/generate_aab_demo.py --out aab-ok --scenario match
cargo +1.101.0 run --locked -- verify --plan aab-ok/release-plan.toml --dist aab-ok/dist --format json
```

예상 결과: `outcome: "match"`, Android 슬롯의 `observed` 값은 다음과 같습니다.

```json
{
  "app_id": "com.example.forest",
  "version": "1.4.0",
  "build": "130"
}
```

| 시나리오 | 명령의 옵션 | 예상 결과 |
| --- | --- | --- |
| 정확한 AAB 값 | `--scenario match` | 종료 0, match |
| 이전 versionCode 129 | `--scenario mismatch` | 종료 1, BUILD_MISMATCH |
| 실제 protobuf 대신 일반 XML | `--scenario incomplete` | 종료 2, incomplete |
| AAB + 바이너리 plist IPA | `--scenario mixed` | 종료 0, 두 슬롯 match |
| 스트리밍 ZIP/Deflate + data descriptor | `--scenario streamed` | 종료 0, 제한된 descriptor 및 raw-only versionName 검증 |

```sh
python3 examples/generate_aab_demo.py --out aab-old --scenario mismatch
cargo +1.101.0 run --locked -- verify --plan aab-old/release-plan.toml --dist aab-old/dist --format json
```

`--format text`로 실행하면 다음과 같이 표시됩니다.

```text
Mobile Release Matrix 0.1.0
Mismatch forest-android
BUILD_MISMATCH: Packaged build does not match this slot.
Mismatch (identity preflight only; no store submission).
```

이 경우에는 **종료 1이 정상적인 검출 결과**입니다. 종료 코드가 0이 아니면 CI에서 제출을 중지하도록 구성하세요. 예제가 생성하는 폴더는 새 경로여야 하며 기존 데이터에 덮어쓰지 않습니다.

```sh
cargo +1.101.0 build --locked --release
python3 examples/verify_aab_examples.py ./target/release/release-matrix
```

이 검증 스크립트는 5종을 독립 임시 폴더에 생성하고 실제 CLI의 종료 코드, JSON 필드 및 SHA-256, 반복 실행 결과와 입력 변경 여부를 확인합니다. Windows에서는 환경에 따라 `python3` 대신 `py -3`, 실행 파일에 `.exe`를 붙여 사용할 수 있습니다. 별도의 [PR #2 자동 데모](https://github.com/torisKR/toris-indie-app-harness/actions/runs/52711655289)는 해시 계획 필드 추가 전 Linux/macOS/Windows에서 성공했습니다. 독립 AAB 검사·adversarial 테스트는 Linux에서 실행했습니다.

### 3. 내 프로젝트에 적용하기

신뢰할 수 있는 빌드 환경에서 **최종 제출 후보 AAB**를 별도 출력 디렉터리에 보관합니다. `release-plan.toml`에는 승인된 기대값을 입력합니다.

```toml
schema_version = 1

[[slot]]
id = "forest-android-production"
platform = "android"
artifact = "android/forest.aab"
app_id = "com.example.forest"
version = "1.4.0"
build = "130"
destination = "com.example.forest"
# Optional: replace with trusted final build digest
expected_sha256 = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
```

- `artifact`: 지정한 `dist` 하위 상대 경로, 소문자 `.aab` 확장자.
- `app_id`: Android 최종 manifest의 package/application ID에 대한 기대값. Gradle의 소스 네임스페이스가 application ID와 다를 수 있으므로 소스 코드명으로 추측하지 않습니다.
- `version`: 정확한 `android:versionName` 문자열.
- `build`: 양의 정수 `android:versionCode`를 앞자리 0이나 부호 없이 문자열로 기록합니다.
- `destination`: Android에서는 `app_id`와 같아야 하는 **로컬 선언값**입니다. 실제 Play Console 계정·앱 연결은 확인하지 않습니다.
- `expected_sha256`: 선택 사항. 신뢰하는 최종 빌드에서 별도로 기록한 실제 해시로 예시를 바꾸세요. 이전 버전 CLI는 새 필드를 지원하지 않습니다.

```sh
release-matrix verify --plan "release-plan.toml" --dist "./dist" --format json
```

iOS 계획과 섞어서 작성할 수 있습니다. 슬롯 ID, 파일 경로(ASCII 대소문자 변형 포함), 같은 플랫폼의 앱 ID 및 목적지 ID가 중복되지 않아야 합니다.

| 종료 코드 | 의미 / 후속 처리 |
| --- | --- |
| 0 | 모든 슬롯의 지원된 로컬 식별 정보와 선언 해시가 정확히 일치. 다음 단계에서 같은 파일 SHA-256을 다시 확인하세요. |
| 1 | 알고 있는 불일치: 버전·앱 ID·빌드·선언 해시가 다르거나 파일 누락·초과 등. 올바른 빌드를 골라 다시 검사하세요. |
| 2 | 안전하게 판별하지 못함: 지원하지 않는 인코딩, 모호한/잘못된 메타데이터, 읽기 실패 등의 경우. 해시가 일치해도 미지원 형식은 통과하지 않습니다. 실패를 무시하거나 기대값을 바꿔 통과시키지 마세요. |

`outcome: "match"`는 로컬 검증 조건을 만족했다는 뜻입니다. 버전이 불일치했지만 메타데이터를 정상적으로 읽은 파일은 JSON에 해당 값과 파일 해시가 표시될 수 있습니다. 관측값을 확정하지 못한 경우에는 `observed: null`이고 검증된 `artifact_sha256`도 없으므로 제출 판단에 사용하지 마세요.

### 4. 현재 읽을 수 있는 부분집합

- **AAB 구조**: 고전적인 단일 디스크 ZIP의 정확한 경로 `base/manifest/AndroidManifest.xml`. 파일명은 XML이지만 이 위치의 지원되는 데이터는 AAPT2 protobuf 형식입니다. 최상위의 정확한 일반 파일 `BundleConfig.pb`가 있어야 하며, 이 검사는 마커 멤버도 제한된 바이트 수와 CRC를 확인하지만 설정 내용의 전체 유효성을 검증하지 않습니다. 다른 모듈의 manifest로 대체하지 않습니다.
- **식별 필드**: namespace 없는 루트 `manifest`의 package와 Android namespace `http://schemas.android.com/apk/res/android`의 versionName, versionCode. Android framework 속성 ID는 versionName `0x0101021c`, versionCode `0x0101021b`입니다. package의 resource ID는 없거나 0이어야 하고, versionName/versionCode는 각각 위의 정확한 ID를 가져야 합니다. 값은 루트 위치·namespace·이름·ID를 함께 검증합니다.
- **값**: package와 versionName은 원시 리터럴 문자열 또는 해석된 문자열(compiled String)을 읽으며, 둘 다 존재하면 정확히 일치해야 합니다. versionCode는 양의 해석된 10진 정수이며 원시 문자열도 있으면 같은 정수를 정규 10진 표기로 나타내야 합니다. Google Play의 현행 versionCode 최대값 2,100,000,000을 초과하는 값은 지원 대상이 아닙니다. 원시 문자열만 있는 versionCode, 해석된 16진 정수, 리소스 참조(`@string/...` 등), 불명확한 타입·값은 통과시키지 않습니다.
- **모호성/제한**: 중복 식별 필드, 충돌하는 리소스 ID, 다중 protobuf oneof, 잘못된 와이어 인코딩, 잘못된 UTF-8 등은 안전한 실패입니다. 루트의 split/configForSplit/isFeatureSplit 속성은 값에 관계없이 이 부분집합에서 지원하지 않습니다. versionCodeMajor가 있으면 해석된 10진수 0이어야 하며 원시 표기 역시 있다면 0이어야 합니다. 긴 버전 번호는 지원하지 않습니다. protobuf XML 트리는 깊이 32, 전체 와이어 필드 20,000개로 제한하며, package ID의 ASCII 형태·길이 255바이트 및 버전 문자열의 128바이트·제어문자 제한을 검증합니다. AAB 기대값과 관측값 모두 방향 전환·보이지 않는 표시/줄 제어문자도 제외합니다. 일반 한글 등 보통 Unicode 문자는 유지하며 모든 시각적 유사성을 없애는 검사는 아닙니다.
- **ZIP/크기**: 기존 IPA와 동일한 제한적 ZIP 안전성 검사가 적용됩니다. 단일 디스크 ZIP, Stored/Deflate, UTF-8 이름, 최대 메타데이터 2 MiB 및 압축비 200:1, 디렉터리와 엔트리 제한을 사용합니다. AAB는 모든 멤버의 local/central 구조가 시작부터 끝까지 중간 공백 없이 연속되는 제한된 고전 ZIP을 지원합니다. data descriptor(일반 플래그 bit 3)가 설정된 멤버의 local 헤더 CRC 및 크기는 0이어야 합니다. 압축 데이터 바로 뒤에 있는 12바이트 descriptor 또는 선택적 ZIP 시그니처가 포함된 16바이트 descriptor의 CRC 및 압축 전후 크기가 central directory와 정확히 일치해야 합니다. descriptor 시그니처는 암호화 서명이 아닙니다. 중간 공백, ZIP64/Unicode 별칭 등 미지원 extra field, 모호한 배치와 불일치는 통과하지 못하며, IPA의 선택된 Info.plist에서 bit 3은 여전히 지원하지 않습니다. AAB에서는 base manifest와 BundleConfig.pb 마커만 압축을 풀어 CRC를 검증합니다. 각 압축 입력은 별도로 4 MiB 이하이며, Deflate 스트림 끝·전체 입력 소비·정확한 출력 크기·CRC가 일치해야 합니다. 후행 바이트나 이어 붙인 스트림, DOS 디렉터리/볼륨 속성 충돌은 실패입니다. 나머지 멤버는 파일 구조를 확인할 뿐 내용 전체를 읽거나 검증하지 않습니다. ZIP64, 잘못된 CRC/헤더, 중복·대소문자 경로 별칭, 파일/디렉터리 충돌도 통과하지 않습니다.
- **지원하지 않음**: APK/AXML, 일반 텍스트 XML manifest, 일반 protobuf 문서 전체, 모든 리소스 해석, 전체 Android 번들 유효성·서명·설치 검사. 정상적인 SDK 산출물도 지원되지 않는 유형일 수 있습니다.

**exit 2가 나왔다고 서명된 AAB를 재압축해서 강제로 통과시키지 마세요.** 원래 제출 후보를 보존하고 신뢰된 빌드 환경에서 공식 도구로 읽기 전용 검사를 수행하세요. 예를 들어 공식 배포본의 bundletool로 `validate --bundle=...` 및 `dump manifest --bundle=... --module=base`를 실행할 수 있습니다. 도구 버전에 따라 사용법은 해당 공식 문서를 확인하세요. 별도의 공식 검사 결과 역시 이 CLI의 exit 2를 exit 0으로 대체하지는 않습니다.

공식 도구 재현 기록의 별도 테스트 후보 3개는 모두 bundletool의 validate/dump를 통과했습니다. Release Matrix는 기본 리터럴 후보에 대해 package·versionName·versionCode를 일치로 판정했고, versionCodeMajor=1 또는 versionName 리소스 참조 후보는 둘 다 종료 2(`METADATA_UNSUPPORTED`)로 판정했습니다. 즉 공식 번들 검사 성공과 로컬 식별 정보 부분집합의 통과는 다른 주장입니다. [공식 도구 재현 기록](AAB-EVIDENCE.md)에서 입력과 버전을 확인할 수 있습니다.

### 5. SHA-256의 한계

파일 SHA-256은 로컬 파일의 정확한 바이트를 식별하기 위한 해시입니다. 필요한 서명이 끝난 신뢰하는 최종 빌드에서 전달 전에 기록한 SHA-256을 `expected_sha256`에 넣을 수 있습니다. 공백·접두사 없는 ASCII 소문자 16진수 64자이며, 생략 시 기존 식별 정보 검사입니다. 안정적인 관측값이 다르면 `ARTIFACT_SHA256_MISMATCH`(종료 1), 미지원 형식은 해시가 같아도 종료 2입니다. [내 산출물 검사 예제](../../../docs/QUICKSTART.md#your-artifact)를 참고하세요. Release Matrix는 동일한 열린 파일을 검사 전후로 해싱하고 차이를 검출합니다. **서명 검증, 패키지 진위, 출처·빌드 provenance 또는 실제 업로드 바이트가 동일하다는 원격 증명은 아닙니다.** 신뢰할 수 있는 안정적인 CI 디렉터리에서 실행하고, 업로드 직전에도 동일한 경로만 아니라 파일 SHA-256을 검증하세요. 사용자 데이터나 API 키를 계획·예제·공개 로그에 넣지 마세요.

---

## English

### 1. Purpose

A multichannel mobile build can accidentally hand the submit step a different app's bundle or a previous version. Release Matrix compares a reviewed release plan to identity metadata read directly inside the final artifact. It records the package/application ID, versionName, versionCode, and SHA-256 when bounded inspection succeeds. It does not use a filename, source Gradle settings, source manifest, or a sidecar as the evidence.

The Python examples here are **original synthetic metadata fixtures**, not Android SDK or bundletool builds. They are not installable or uploadable applications. Separately, the [source/tool reproduction record](AAB-EVIDENCE.md) documents an original minimal manifest compiled with official AAPT2 and assembled and validated with official bundletool; that is still neither a production app nor an install/signing test.

### 2. Run the synthetic walkthrough

From `tools/release-matrix` with Rust/Cargo and Python 3:

```sh
python3 examples/generate_aab_demo.py --out aab-ok --scenario match
cargo +1.101.0 run --locked -- verify --plan aab-ok/release-plan.toml --dist aab-ok/dist --format json
```

The fixture expects `com.example.forest`, versionName `1.4.0`, versionCode `130`. `match` returns 0. `mismatch` packages versionCode 129 and returns 1 with `BUILD_MISMATCH`; `incomplete` uses plain XML instead of protobuf and returns 2; `mixed` packages one synthetic Android manifest and one binary plist IPA and returns 0 for both; `streamed` packages a Deflate member with a classic data descriptor and raw-only versionName, then expects 0. Pick new directories each time; the generator refuses to overwrite existing output.

```sh
cargo +1.101.0 build --locked --release
python3 examples/verify_aab_examples.py ./target/release/release-matrix
```

The script runs the real executable against all five scenarios, checks exact identities, expected exit codes and JSON, plan/artifact SHA-256, repeated results, and unchanged fixture bytes. On Windows, `py -3` and a `.exe` binary path may be needed. The separate [PR #2 quick demo](https://github.com/torisKR/toris-indie-app-harness/actions/runs/52711655289) passed on hosted Linux/macOS/Windows before the plan-pin feature; independent AAB probes ran on Linux.

### 3. Your release plan

Use the TOML example above with `platform = "android"`, a portable relative lowercase `.aab` artifact path inside your dist directory, the expected application ID, versionName, positive canonical decimal versionCode (represented as a string), and a destination equal to the application ID. That destination is a declared local value, not proof of a real Google Play app/account association. iOS and Android slots may be mixed; their IDs, paths and per-platform identities/destinations must be unique.

```sh
release-matrix verify --plan "release-plan.toml" --dist "./dist" --format json
```

- Exit **0**: all supported local identity checks matched. Recheck the exact artifact hash before the next handoff.
- Exit **1**: a known mismatch such as wrong identity/version/build, missing or extra artifact.
- Exit **2**: unsupported, ambiguous, invalid, unsafe, unreadable or incomplete evidence. Block submission and investigate; never reinterpret this as pass or replace an expected value to force a match.

### 4. Deliberately supported subset

The verifier selects only the exact base member `base/manifest/AndroidManifest.xml` in the AAB. A root `BundleConfig.pb` file marker is required; its bounded bytes and CRC are checked, but its content is not interpreted and its presence does not establish full config/bundle validity. It reads the protobuf XML root manifest, its unnamespaced package attribute and Android namespace versionName/versionCode attributes. Namespaces and exact framework resource IDs matter (versionName `0x0101021c`, versionCode `0x0101021b`); package has no resource ID or ID 0. Unrelated module/child attributes are not evidence. For package and versionName, a raw literal or compiled String is supported; the two representations must agree exactly when both are present. versionCode must be a positive compiled decimal integer, at most 2,100,000,000; any raw value must agree in canonical decimal. Resource references, raw-only or hexadecimal versionCode, unsupported compiled types, duplicate or conflicting identity fields, malformed wire data, and root split/configForSplit/isFeatureSplit attributes are blocked rather than inferred. If versionCodeMajor is present, it must be compiled decimal zero (with raw `0`, if present); no long version codes are inferred. The protobuf XML tree is bounded to depth 32 and 20,000 wire fields. The Android package ID uses the plan's ASCII identifier syntax and 255-byte limit; literal version strings use its 128-byte, no-control-character limit.

Archive inspection keeps the existing bounded classic ZIP restrictions. The selected metadata is at most 2 MiB and compression ratio at most 200:1. Only Stored/Deflate and UTF-8 member names are accepted. AAB member layout must be contiguous from offset zero to the central directory with all indexed local headers agreeing with central metadata. For AAB members with data-descriptor bit 3 set, local CRC/sizes must be zero; the bounded classic path checks the descriptor immediately after compressed bytes: 12 bytes or 16 bytes with the optional ZIP signature marker, with CRC and sizes agreeing with the central directory and unambiguous member boundary. The marker is not a cryptographic signature. A selected IPA Info.plist with bit 3 remains unsupported. ZIP64, unsupported Unicode-name or encryption extra fields, gaps, malformed headers/descriptors, duplicate/case-aliased names and path collisions do not pass. Only the AAB base manifest and BundleConfig.pb marker are decompressed and CRC-checked; other members' structural layout is checked but their content is not fully inspected. APK, binary AXML, plain-text XML and arbitrary protobuf are not substitutes for AAB base manifest evidence. Valid bundles using unsupported features can return 2.

Keep the original final bundle. **Do not re-zip a signed release to make the parser pass.** Diagnose a blocked candidate separately with a trusted official bundletool version, for example its read-only `validate --bundle=...` and `dump manifest --bundle=... --module=base` commands. This is a separate check, not a means to relabel an unsupported result.

Three separately generated minimal official-tool fixtures all passed bundletool validate/dump. Release Matrix matched the literal base fixture and returned exit 2 (`METADATA_UNSUPPORTED`) for the nonzero versionCodeMajor and resource-reference versionName variants. That is concrete evidence that the bounded identity contract is not the same as official bundle validation. See the [source/tool reproduction record](AAB-EVIDENCE.md).

### 5. Trust boundaries

SHA-256 identifies inspected bytes, not an author or signer. Pin the independently recorded final candidate digest (after signing if applicable) with optional `expected_sha256`, exactly 64 lowercase ASCII hexadecimal characters; legacy plans omit it. Stable digest mismatch is exit 1; unsupported metadata remains exit 2 even with a correct pin. See [the own-artifact example](../../../docs/QUICKSTART.md#your-artifact). The same open file is hashed before and after metadata inspection; run in a stable, trusted workspace and verify the artifact again just before upload. The CLI does not verify signatures, provenance attestations, bundle validity, delivery module behavior, installability, any Android SDK execution, Play policy, CI, review, submission, or actual store approval. A local match cannot establish any of those facts. Do not put credentials or private identifiers in shared fixtures or logs.

### Primary references

See also [the independent source/tool reproduction record](AAB-EVIDENCE.md). / [공식 도구 재현 기록](AAB-EVIDENCE.md)도 참고하세요.

- [Android App Bundle format](https://developer.android.com/guide/app-bundle/app-bundle-format) — base module and bundle structure.
- [AOSP AAPT2 Resources.proto](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto) — compiled XML fields.
- [AOSP framework attribute IDs](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/res/res/values/public-final.xml) — Android resource IDs.
- [Android app versioning](https://developer.android.com/studio/publish/versioning) — versionCode, versionName and Play limits.
- [Official bundletool repository](https://github.com/google/bundletool) and [Android bundletool guide](https://developer.android.com/tools/bundletool) — separate build/validation tooling.

The synthetic encoder uses a few documented protobuf wire-field numbers to generate original test inputs. It does not include a vendored Android schema, third-party bundle, executable, or proprietary assets.


### Exact AAB security subset / AAB 표시·압축 제한

For AAB only, both the plan versionName and observed literal versionName reject Unicode Cc characters and these additional format/line-control values: U+00AD, U+034F, U+061C, U+180E, U+200B–200F, U+2028–202E, U+2060–206F, U+FEFF, U+FFF9–FFFB, U+E0001, U+E0020–E007F. Ordinary Korean remains supported and the package uses a distinct 255-byte ASCII contract; the versionName limit remains 128 UTF-8 bytes. Exact identity does not address all visual lookalikes. AAB selected manifest and marker compressed input is independently limited to 4 MiB, decoded output to 2 MiB with the existing ratio cap. Deflate must reach stream end while consuming exactly the declared compressed length and producing exactly the declared size/CRC. Trailing and concatenated streams are rejected. All regular AAB members reject contradictory DOS directory and volume-label flags. Other members are structurally checked, not decompressed or certified. IPA handling is unchanged.

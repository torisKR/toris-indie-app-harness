# Quickstart · 한 명령 AAB 식별 정보 체험

**한국어 / English** · [Run](#run) · [Own artifact](#your-artifact) · [CI](#ci) · [Scope / 범위](#scope)

같은 패키지를 검토할 때 제출할 앱 ID를 잘못 선택하면 어떻게 될까요? 로컬에서 실제 AAB의 앱 ID, 표시 버전, 빌드 번호를 계획과 비교해 보세요. 하나의 대상은 통과하고, 다른 대상은 차단됩니다.

What happens if the same Android bundle is checked against the wrong intended app? This walkthrough compares the packaged identity and exact bytes to a reviewed plan. The matching plan passes; the wrong-app plan blocks. No developer account, token, signing, app install or upload.

- **Prerequisites / 준비물:** Git checkout, Python 3.10+, and Rust/Cargo via [rustup](https://rustup.rs/) with toolchain 1.101.0 (Linux installation verified). First-time toolchain installation and dependency compilation are separate from the demo; no fixed setup time is promised.
- **Fixture / 예제:** [original.aab](../tools/release-matrix/examples/official-aab-fixtures/base/original.aab) was generated from an original minimal [manifest](../tools/release-matrix/examples/official-aab-fixtures/base/AndroidManifest.xml) using official AAPT2 and bundletool. It is unsigned and metadata-only, not an installable app. [Reproduction evidence / 재현 기록](../tools/release-matrix/docs/AAB-EVIDENCE.md).

## Run

### One-command demo / 한 명령 체험

If you have not checked out the project yet, run these commands once. From the resulting repository root, check that Python 3.10+ and Rust 1.101.0 are installed. If the toolchain is missing, run the explicit `rustup` installation command below once; the demo does not install your toolchain for you. If native compilation fails due to a missing linker, see [Rust’s platform setup instructions](https://doc.rust-lang.org/book/ch01-01-installation.html) (e.g. GCC/Clang on Linux, Xcode Command Line Tools on macOS, or Visual Studio C++ tools on Windows).

저장소를 내려받지 않았다면 먼저 아래의 Git 명령을 실행하세요. Python 3.10+ 및 Rust 1.101.0이 필요합니다. Rust 툴체인이 없다면 별도로 한 번 설치하세요. 데모가 자동으로 툴체인을 설치하지 않습니다. 컴파일러·링커가 없다는 오류가 나면 위 공식 플랫폼별 설치 안내를 확인하세요.

```sh
git clone https://github.com/torisKR/toris-indie-app-harness.git
cd toris-indie-app-harness
rustup toolchain install 1.101.0 --profile minimal
```

From the repository root on Linux/macOS:

```sh
python3 tools/release-matrix/scripts/quick_demo.py
```

On Windows PowerShell (use `python` if that is your Python 3.10+ launch command):

```powershell
py -3 tools/release-matrix/scripts/quick_demo.py
```

The runner uses the locked Rust dependencies when building and temporary synthetic plans. Initial dependency fetching and compilation can take longer than repeat runs. The AAB identity inspection is local; it requires no Android SDK, signing keys, store login or upload. Once the exact fixture digest and both results have been checked, the runner itself exits 0. A deliberate wrong-app **CLI** exit 1 is the expected blocked case, not a failed demo. Unexpected build, fixture or verification outcomes make the runner exit nonzero.

처음 빌드할 때에는 잠금 파일에 지정된 공개 의존성을 받아 컴파일할 수 있어 반복 실행보다 오래 걸릴 수 있습니다. 데모는 임시 합성 계획을 사용하며 예제 AAB의 정확한 해시와 두 검사 결과를 확인합니다. AAB 식별 정보 검사는 로컬에서 진행되며 Android SDK·서명 키·스토어 로그인·업로드가 필요하지 않습니다. 예상한 CLI 종료값 0(일치)과 1(의도적 불일치)을 모두 검증한 경우에만 데모 자체가 0으로 종료합니다. 그 밖의 결과는 실패로 표시합니다.

| Case / 검사 | Expected CLI exit / 종료값 | Result / 결과 |
| --- | --- | --- |
| Reviewed matching target / 일치 대상 | 0 | Match |
| Deliberately incorrect target / 잘못된 대상 | 1 | `APP_ID_MISMATCH` |

### Install for repeated use / 반복 사용을 위한 설치

For your own verified checkout, install the CLI from the repository root after the explicit toolchain installation above. This is a [local Cargo path installation](https://doc.rust-lang.org/cargo/commands/cargo-install.html), not a registry release. Cargo normally installs it in its configured `bin` directory; add that directory to your PATH if needed.

별도 실행 파일로 사용하려면 위 툴체인을 설치한 뒤 검토한 저장소 루트에서 아래 명령을 실행하세요. 패키지 레지스트리에서 배포본을 받는 것이 아니라 로컬 소스에서 설치합니다. 필요하면 Cargo의 설치 `bin` 디렉터리를 PATH에 추가하세요.

```sh
rustup run 1.101.0 cargo install --path tools/release-matrix --locked
release-matrix --help
```

A repeat demo can use an explicitly selected, trusted binary from the same checked source instead of compiling. Replace `PATH_TO_BINARY` with its actual path (quote it; on Windows the file ends in `.exe`).

검토한 소스에서 설치하거나 빌드한 신뢰할 수 있는 실행 파일을 직접 지정하면 재컴파일 없이 반복할 수 있습니다. `PATH_TO_BINARY`를 실제 경로로 교체하세요.

```sh
python3 tools/release-matrix/scripts/quick_demo.py --binary "PATH_TO_BINARY"
```

```powershell
py -3 tools/release-matrix/scripts/quick_demo.py --binary "PATH_TO_BINARY.exe"
```

Do not pass a binary from an unknown source. The demo is still a synthetic fixture check, not third-party executable provenance proof.

### Manual run / 직접 계획 파일 작성

The original manual walkthrough below shows how to construct a reviewed plan yourself. It remains useful for learning the real artifact verification command.

아래 설명에서는 계획을 직접 작성하는 방식과 실제 산출물 검증 명령을 확인할 수 있습니다.

#### 1. Prepare / 준비

From the repository root, build once. Dependency fetching may need network; inspection itself is offline.

저장소 루트에서 최초 한 번 빌드하세요. 공개 의존성 설치 후에는 검증에 네트워크가 필요하지 않습니다.

```sh
rustup toolchain install 1.101.0 --profile minimal
cd tools/release-matrix
cargo +1.101.0 build --locked --release
```

#### 2. Compare one AAB against two targets / 같은 AAB의 두 대상 비교

Run from `tools/release-matrix` in Bash (Linux/macOS or Git Bash). Creates only new temporary plan files; the AAB is read-only. The wrong-app plan changes both the declared application ID and destination, **not the binary**.

Bash에서 아래 내용을 붙여넣으세요. 임시 폴더의 계획 두 개만 작성하며 예제 AAB는 수정하지 않습니다.

```sh
DEMO="$(mktemp -d)"
cat > "$DEMO/match.toml" <<'TOML'
schema_version = 1

[[slot]]
id = "android-demo"
platform = "android"
artifact = "original.aab"
app_id = "com.example.releasematrix"
version = "1.4.0"
build = "130"
destination = "com.example.releasematrix"
TOML
sed 's/com\.example\.releasematrix/com.example.wrongapp/g' \
  "$DEMO/match.toml" > "$DEMO/wrong-app.toml"

for name in match wrong-app; do
  code=0
  cargo +1.101.0 run --offline --locked --release -- verify \
    --plan "$DEMO/$name.toml" \
    --dist examples/official-aab-fixtures/base --format text || code=$?
  printf 'exit=%s\n' "$code"
done
```

Verified Linux CLI output (Cargo build messages omitted):

실제 Linux 실행 출력(Cargo 빌드 안내 제외):

```text
Mobile Release Matrix 0.1.0
Match android-demo
Match (identity preflight only; no store submission).
exit=0
Mobile Release Matrix 0.1.0
Mismatch android-demo
APP_ID_MISMATCH: Packaged app ID does not match this slot.
Mismatch (identity preflight only; no store submission).
exit=1
```

Both checks inspect exactly the same fixture, SHA-256 `06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797`. Repeat with `--format json` to see expected and observed identities, verified artifact hash and findings. A mismatched target does not change what was observed inside the file.

두 검사 모두 같은 파일의 SHA-256을 기록합니다. `--format json`으로 실행하면 기대값·관측값·파일 해시·진단을 확인할 수 있습니다. 대상 앱 ID를 바꿔도 AAB 내부에서 읽은 실제 앱 ID는 변하지 않습니다.

**PowerShell alternative / PowerShell 대안:** In a new temporary directory, save the TOML block above as UTF-8 without BOM `match.toml`. Make another file `wrong-app.toml` replacing both occurrences of `com.example.releasematrix` with `com.example.wrongapp`. From `tools/release-matrix`, execute `cargo +1.101.0 run --offline --locked --release -- verify --plan PATH_TO_PLAN --dist examples/official-aab-fixtures/base --format text` with each actual file path; read `$LASTEXITCODE` after each. Native Windows/macOS execution is separate from the observed Linux run.

### Exit contract / 종료 코드

| Exit | Meaning / 의미 | Action / 대응 |
| --- | --- | --- |
| **0** | All supported identity checks match / 일치 | Preserve the artifact and recheck its hash before handoff / 다음 전달 전 해시 재확인 |
| **1** | Known mismatch / 불일치 | Select the correct candidate, then check again / 올바른 산출물로 다시 검사 |
| **2** | Invalid, unsupported, unsafe or incomplete evidence / 판별 불가 | Block handoff; investigate with appropriate tooling / 전달 보류 및 공식 도구 조사 |

## CI

A no-upload example for Linux CI, **after** the manual build and plan-creation steps above, in the same shell (the one-command demo’s plans are temporary). Pin the exact fixture hash from its documented provenance; a changed or wrong file fails even before the local identity check. This is a demo, not a build or deployment workflow.

Linux CI에서는 위 직접 실행의 도구 빌드와 계획 준비 후 같은 셸에서 아래와 같이 파일의 독립적으로 확인된 해시를 고정하고 실제 식별 정보를 검사할 수 있습니다. 이 단계는 배포하지 않습니다.

```sh
set -e
printf '%s  %s\n' \
  '06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797' \
  'examples/official-aab-fixtures/base/original.aab' | sha256sum --check --status
cargo +1.101.0 run --offline --locked --release -- verify \
  --plan "$DEMO/match.toml" \
  --dist examples/official-aab-fixtures/base --format json
```

For a real build, record the expected candidate digest in its trusted build step and transfer the same artifact, not simply a similar filename. Recheck the digest and the effective destination again immediately before any separately authorized upload. Do not derive an expected identity from the candidate you're trying to check. Keep internal identifiers and real artifact reports out of public logs.

실제 빌드에서는 신뢰하는 생성 단계에서 해시를 기록하고 같은 파일을 전달하세요. 별도의 승인된 업로드 직전에 해시와 실제 대상도 확인해야 합니다. 검사하려는 AAB를 읽어 기대값을 자동 생성하면 잘못된 대상까지 통과할 수 있습니다. 내부 식별자·실제 배포 리포트를 공개 로그에 남기지 마세요.

## Your artifact

Place a copy of your final candidate in a dedicated, trusted output directory; point `--dist` there and set `artifact` to its relative filename in an independently reviewed plan. Set `app_id`, versionName (`version`), versionCode string (`build`), and local declared Android `destination` to the approved intended values. Use `release-matrix verify --plan PATH_TO_REVIEWED_PLAN --dist PATH_TO_DIST --format json` with an installed CLI, or the equivalent Cargo command from the manual walkthrough. Replace both placeholders, keep the plan local, and treat nonzero exit as a blocked handoff. Never point the synthetic demo at private artifacts. For iOS or multiple slots see the [release matrix guide](../tools/release-matrix/README.md); for technical constraints see the [AAB identity guide](../tools/release-matrix/docs/AAB-IDENTITY.md).

실제 출시 후보에 적용하려면 분리된 신뢰할 수 있는 출력 폴더에 최종 산출물을 두고, 계획의 `artifact`에 그 폴더 기준 상대경로를 기록합니다. 앱 ID, 표시 버전, 빌드 번호, 로컬 선언 대상은 배포하려는 승인된 값으로 독립적으로 검토하세요. 설치한 CLI에서 `release-matrix verify --plan PATH_TO_REVIEWED_PLAN --dist PATH_TO_DIST --format json`의 두 경로를 실제 경로로 바꿔 실행하거나 위 Cargo 명령을 사용하세요. 계획은 로컬에 보관하고 0이 아닌 종료값이면 전달을 중단하세요. 합성 데모에는 실제 산출물을 넣지 마세요. iOS·다중 앱 예제와 기술적 범위는 위 링크를 참고하세요.

## Scope

Release Matrix checks a bounded packaged identity subset and compares it to intent. It neither signs nor modifies or uploads artifacts. Unsupported legitimate encodings can exit 2; the test fixture is intentionally not a real app, and a local match is not evidence of bundle validity, store review/approval, remote routing, version history, parallel-upload safety, app runtime, verified provenance or actual deployment.

이 도구는 지원되는 범위의 패키지 식별 정보만 읽고 기대값과 비교합니다. 정상 번들이더라도 미지원 형식이면 종료 2가 될 수 있습니다. 실제 업로더의 대상이 별도로 주어지지 않았다면 원격 업로드 경로를 확인할 수 없고, 동시 업로드 충돌이나 스토어 상태도 검증하지 않습니다. 서명·설치·배포·심사 승인·전체 패키지 유효성의 증명이 아닙니다.

### When to use other tools / 다른 도구와의 역할

| Tool / 도구 | Use / 역할 |
| --- | --- |
| [Android bundletool](https://developer.android.com/tools/bundletool) | Official Android bundle construction, inspection and validation; use separately for supported format checks / 공식 번들 검사 도구 |
| [app-preflight](https://github.com/ubadeaslan/app-preflight) | Broader policy/config/binary preflight, including many checks distinct from packaged identity / 더 넓은 앱 사전 점검 |
| [EAS version management](https://docs.expo.dev/build-reference/app-versions/) and [Fastlane Android upload](https://docs.fastlane.tools/actions/upload_to_play_store/) | Build and submission workflows with version management; not replaced by this offline verifier / 빌드·스토어 제출 워크플로 |
| Release Matrix | Exact reviewed-plan versus supported packaged app ID, version and build, plus artifact digest; no upload / 로컬 기대값과 패키지 값 비교 |

**Why this came up / 문제 사례:** A public Android release-pipeline task, [memrynote/memry #4600](https://github.com/memrynote/memry/issues/4600), separates no-upload validation from signing and upload authorization and describes inspecting the AAB package ID, version code and artifact hash. That is a concrete release-check requirement, not evidence that this project uses Toris Indie App Harness. Release Matrix covers only its supported packaged identity and digest subset, not the issue’s other signature, native-library or uploader checks. [EAS Submit #3563](https://github.com/expo/eas-cli/issues/3563) describes a correct Android bundle routed using a different package name by the uploader. Our demonstration is analogous only to checking an explicitly declared wrong target. If EAS silently substitutes a different target after local verification, the correct plan and artifact will still pass here; this tool does not fix that server-side issue. [Fastlane #29878](https://github.com/fastlane/fastlane/issues/29878) describes an in-flight upload race addressed by [merged PR #29879](https://github.com/fastlane/fastlane/pull/29879); this is a separate problem not solved by an offline check.

[memrynote/memry #4600](https://github.com/memrynote/memry/issues/4600)은 업로드 없는 검증과 서명·제출 승인을 구분하고 AAB 내부 ID·빌드 번호·해시를 확인하는 작업 요구의 실제 공개 사례입니다. 다만 이 프로젝트의 우리 도구 사용이나 서명·네이티브 라이브러리·업로더 검사까지 입증하는 것은 아닙니다. 공개 이슈는 배포 대상·버전 확인의 필요성을 보여주는 사례이지, 이 도구가 해당 제품의 버그를 해결했거나 시장 수요·사용자를 입증한다는 뜻이 아닙니다. 특히 EAS가 이후 원격 대상 값을 바꾼다면 로컬 검사만으로는 감지할 수 없으며 Fastlane의 동시 업로드 문제도 범위 밖입니다.

### Feedback / 사용 의견

If you try this against your own artifact, useful reproducible feedback is the OS, command, supported/unsupported result, and a minimal synthetic reproducer where possible. Never include private app identifiers, signed binaries, account data or credentials. See [contributing](../CONTRIBUTING.md).

직접 실행한 환경·결과·실패 지점과 가능하다면 합성 재현 사례가 개선에 가장 도움이 됩니다. 실제 서명된 앱이나 키·계정·개인 데이터는 공유하지 마세요.

# Quickstart · AAB 식별 정보 2분 체험

**한국어 / English** · [Run](#run) · [Own artifact](#your-artifact) · [CI](#ci) · [Scope / 범위](#scope)

같은 패키지를 검토할 때 제출할 앱 ID를 잘못 선택하면 어떻게 될까요? 로컬에서 실제 AAB의 앱 ID, 표시 버전, 빌드 번호를 계획과 비교해 보세요. 하나의 대상은 통과하고, 다른 대상은 차단됩니다.

What happens if the same Android bundle is checked against the wrong intended app? This walkthrough compares the packaged identity and exact bytes to a reviewed plan. The matching plan passes; the wrong-app plan blocks. No developer account, token, signing, app install or upload.

- **Prerequisites / 준비물:** repository checkout, Rust/Cargo via rustup (tested with Rust 1.101.0 on Linux), Bash for the fast path. The initial toolchain and dependency installation may take longer than two minutes.
- **Fixture / 예제:** [original.aab](../tools/release-matrix/examples/official-aab-fixtures/base/original.aab) was generated from an original minimal [manifest](../tools/release-matrix/examples/official-aab-fixtures/base/AndroidManifest.xml) using official AAPT2 and bundletool. It is unsigned and metadata-only, not an installable app. [Reproduction evidence / 재현 기록](../tools/release-matrix/docs/AAB-EVIDENCE.md).

## Run

### 1. Prepare / 준비

From the repository root, build once. Dependency fetching may need network; inspection itself is offline.

저장소 루트에서 최초 한 번 빌드하세요. 공개 의존성 설치 후에는 검증에 네트워크가 필요하지 않습니다.

```sh
rustup toolchain install 1.101.0 --profile minimal
cd tools/release-matrix
cargo +1.101.0 build --locked --release
```

### 2. Compare one AAB against two targets / 같은 AAB의 두 대상 비교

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

A no-upload example for Linux CI, **after** building and creating the plans above, in the same shell. Pin the exact fixture hash from its documented provenance; a changed or wrong file fails even before the local identity check. This is a demo, not a build or deployment workflow.

Linux CI에서는 도구 빌드와 위 계획 준비 후 같은 셸에서 아래와 같이 파일의 독립적으로 확인된 해시를 고정하고 실제 식별 정보를 검사할 수 있습니다. 이 단계는 배포하지 않습니다.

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

Place a copy of your final candidate in a dedicated, trusted output directory; point `--dist` there and set `artifact` to its relative filename in an independently reviewed plan. Set `app_id`, versionName (`version`), versionCode string (`build`), and local declared Android `destination` to the approved intended values. Run the same verify command. For iOS or multiple slots see the [release matrix guide](../tools/release-matrix/README.md); for technical constraints see the [AAB identity guide](../tools/release-matrix/docs/AAB-IDENTITY.md).

실제 출시 후보에 적용하려면 분리된 신뢰할 수 있는 출력 폴더에 최종 산출물을 두고, 계획의 `artifact`에 그 폴더 기준 상대경로를 기록합니다. 앱 ID, 표시 버전, 빌드 번호, 로컬 선언 대상은 배포하려는 승인된 값으로 독립적으로 검토하세요. 같은 검증 명령을 실행합니다. iOS·다중 앱 예제와 기술적 범위는 위 링크를 참고하세요.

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

**Why this came up / 문제 사례:** [EAS Submit #3563](https://github.com/expo/eas-cli/issues/3563) describes a correct Android bundle routed using a different package name by the uploader. Our demonstration is analogous only to checking an explicitly declared wrong target. If EAS silently substitutes a different target after local verification, the correct plan and artifact will still pass here; this tool does not fix that server-side issue. [Fastlane #29878](https://github.com/fastlane/fastlane/issues/29878) describes an in-flight upload race addressed by [merged PR #29879](https://github.com/fastlane/fastlane/pull/29879); this is a separate problem not solved by an offline check.

공개 이슈는 배포 대상·버전 확인의 필요성을 보여주는 사례이지, 이 도구가 해당 제품의 버그를 해결했거나 시장 수요·사용자를 입증한다는 뜻이 아닙니다. 특히 EAS가 이후 원격 대상 값을 바꾼다면 로컬 검사만으로는 감지할 수 없으며 Fastlane의 동시 업로드 문제도 범위 밖입니다.

### Feedback / 사용 의견

If you try this against your own artifact, useful reproducible feedback is the OS, command, supported/unsupported result, and a minimal synthetic reproducer where possible. Never include private app identifiers, signed binaries, account data or credentials. See [contributing](../CONTRIBUTING.md).

직접 실행한 환경·결과·실패 지점과 가능하다면 합성 재현 사례가 개선에 가장 도움이 됩니다. 실제 서명된 앱이나 키·계정·개인 데이터는 공유하지 마세요.

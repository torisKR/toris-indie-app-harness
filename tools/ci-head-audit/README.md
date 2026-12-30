# CI Head Audit | 정확한 PR 커밋의 CI 체크 확인

**현재 PR에서 세 운영체제의 검사가 모두 통과했나요?** 이전 커밋에서 성공했던 체크, 이름만 같은 다른 앱의 체크, 일부 페이지만 수집한 체크 목록 때문에 실수로 병합하는 일을 방지하는 로컬 보조 도구입니다.

`ci-head-audit`는 검토된 필수 체크 목록과 수집된 체크 기록(JSON)을 비교합니다. GitHub에 접속하거나 체크를 실행하거나 PR을 병합하지 않습니다. 입력의 출처·완전성·진위, 규칙셋/브랜치 보호 설정, 독립 리뷰, 실제 실행 산출물은 별도로 확인해야 합니다. **종료 코드 0은 로컬 입력 조건의 통과이며, 실제 PR 병합 승인이나 보안 검증이 아닙니다.**

## 1. 1분 체험

아래 예제는 모두 **합성 데이터**입니다. 체크 이름, App ID, check run ID, SHA는 실제 GitHub 기록이 아니며, 실제 CI가 실행되지 않았습니다.

크레이트 루트에서 실행합니다. Rust와 공개 의존성을 준비한 환경에서 잠금 파일을 이용하여 빌드하세요.

```sh
cargo build --release --locked
./target/release/ci-head-audit check examples/01-all-pass.json --json
```

Windows: `target\release\ci-head-audit.exe check examples\01-all-pass.json --json` (명령 프롬프트 또는 PowerShell).

예상 결과:

```json
{
  "status": "pass",
  "head_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "checks": [
    {"name": "Rust fixture / Linux", "app_id": 4242, "verdict": "pass"},
    {"name": "Rust fixture / macOS", "app_id": 4242, "verdict": "pass"},
    {"name": "Rust fixture / Windows", "app_id": 4242, "verdict": "pass"}
  ],
  "snapshot_complete": true
}
```

실제로는 JSON 한 줄로 출력됩니다. `--json` 생략 시 사람용 요약이 출력됩니다. 결과의 `pass`는 입력에 기록된 성공을 뜻합니다. 이 예제 자체는 빌드·테스트 성공을 입증하지 않습니다.

비교를 위해 이전 커밋·다른 App ID인 체크를 사용한 예제를 실행해 보세요.

```sh
./target/release/ci-head-audit check examples/02-stale-and-wrong-app.json --json
```

Linux만 `pass`, macOS와 Windows는 `missing`이며 전체 결과는 `blocked`입니다. 이 명령은 정상적으로 차단하여 종료 코드 1을 반환합니다. 같은 예제를 `--json` 없이 실행하면 다음과 같이 보입니다.

```text
Local normalized check evidence only; no live CI or merge authorization.
Status: blocked | PR head: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | Snapshot completeness asserted: true
pass - app_id=4242 name="Rust fixture / Linux"
missing - app_id=4242 name="Rust fixture / macOS"
missing - app_id=4242 name="Rust fixture / Windows"
```

## 2. 내 프로젝트 입력 만들기

필수 체크를 단순한 이름 문자열이 아닌 **(정확한 체크 이름, 담당 GitHub App의 숫자 ID)** 쌍으로 정의합니다. 같은 이름의 체크가 다른 앱에서 성공했어도 일치하는 증거가 아닙니다.

```json
{
  "schema_version": 1,
  "head_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "snapshot_complete": false,
  "required": [
    { "name": "Rust fixture / Linux", "app_id": 4242 }
  ],
  "observed": [
    {
      "check_run_id": 101,
      "name": "Rust fixture / Linux",
      "app_id": 4242,
      "head_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "status": "in_progress",
      "conclusion": null
    }
  ]
}
```

이 예시는 아직 수집이 끝나지 않았으며 Linux 실행도 진행 중이라 전체가 차단됩니다. 입력은 원본 API 응답이 아닌 **이 도구의 스키마로 별도 정규화한 JSON**이어야 합니다.

| 항목 | 규칙 |
|---|---|
| `schema_version` | 숫자 1 |
| `head_sha` | 정확한 전체 PR head SHA, 소문자 16진수 40자리, 전부 0 불가 |
| `snapshot_complete` | JSON 불리언. 완전한 최신 기록을 수집·확인한 신뢰된 호출자만 `true`를 선언 |
| `required` | 필수 체크 정책의 1~256개 항목, 이름과 App ID의 쌍이 고유해야 함 |
| `observed` | 정규화한 체크 기록 0~10,000개. 각 check run ID 고유 |
| `name` | 비어 있지 않은 문자열, 최대 UTF-8 200바이트, 제어문자·앞뒤 공백·아래의 방향 제어/줄 구분 문자 불가. 대소문자를 구분 |
| `app_id`, `check_run_id` | 양의 64비트 부호 없는 정수. 숫자 문자열, 소수, 불리언 불가 |
| `status` | `queued`, `in_progress`, `completed`, `waiting`, `requested`, `pending` |
| `conclusion` | 키 필수. `completed`에는 아래 열거값, 그 외에는 명시적 `null` |

완료된 체크의 conclusion 값: `success`, `failure`, `neutral`, `cancelled`, `skipped`, `timed_out`, `action_required`, `stale`, `startup_failure`.

정규화하는 프로그램은 숫자 ID를 손실 없이 보존해야 합니다. JavaScript의 일반 `Number`로는 모든 u64 정수를 정확하게 나타낼 수 없으므로 안전한 정수 범위를 넘는 입력에 대해서는 임의 정밀도 정수 파서/JSON 처리기 등으로 원래 숫자를 보존하세요. 반올림하거나 문자열로 바꾸면 이 계약의 증거를 충족하지 못합니다. 이 가이드는 실제 API 정규화 어댑터를 제공하지 않습니다.

이름은 Rust의 `char::is_control`에 해당하는 문자와 앞뒤 공백(`trim()` 기준)을 허용하지 않습니다. 추가로 표시 혼동을 줄이기 위해 다음 문자들을 이름 어디에도 허용하지 않습니다: U+00AD, U+034F, U+061C, U+180E, U+200B–U+200F, U+2028–U+202E, U+2060–U+206F, U+FEFF, U+FFF9–U+FFFB, U+E0001, U+E0020–U+E007F. 한글 등 일반 유니코드와 이름 내부 공백은 정확히 일치하면 사용할 수 있지만, 이것은 비슷하게 보이는 모든 문자나 이름 위장을 검출한다는 뜻이 아닙니다.

입력은 최대 4 MiB의 UTF-8 일반 파일입니다. 직접 심볼릭 링크는 허용하지 않으며, 안정적인 신뢰된 경로에서 사용해야 합니다(동시 파일 교체 및 모든 경로 별칭을 차단하는 파일시스템 샌드박스는 아님). 객체 대신 배열, 누락/중복/알 수 없는 키, 형식이 다른 ID·SHA·상태, 존재하지 않는 열거값은 오류로 처리됩니다. 임의의 API 상태를 `success`로 바꾸거나 유효하지 않은 기록을 버리지 마세요. 지원하지 않는 원본과 정규화 실패는 별도 검토 또는 차단이 필요합니다.

## 3. 체크 판정과 종료 코드

각 필수 체크에 대해 이름, App ID, 본문의 head SHA가 **모두 정확히 일치하는** observed 기록을 찾습니다.

| 판정 | 의미 및 다음 조치 |
|---|---|
| `pass` | 정확히 한 기록이며 `completed` + `success`. 실제 실행·리뷰·머지 조건은 별도 확인 |
| `missing` | 일치 기록 없음. 정확한 현재 SHA, App ID, 체크 이름, 페이지 수집 여부를 확인 |
| `ambiguous` | 일치 기록이 둘 이상. 성공 기록만 골라내지 말고 신뢰된 원본에서 재실행/중복의 관계를 확인 |
| `not_success` | 정확히 한 기록이 있지만 진행 중이거나 성공 외 상태. 성공할 때까지 대기 또는 실패 원인 해결 |

다른 SHA·App ID·이름의 기록은 해당 필수 체크에 대한 증거로 사용되지 않습니다. 동일한 check run ID가 여러 번 나타나면 입력 자체가 유효하지 않아 종료 코드 2입니다. 서로 다른 check run ID가 하나의 필수 체크와 일치하면 재실행 여부를 추측하지 않고 `ambiguous`입니다. 숫자 ID가 크다는 이유만으로 그것을 최신 실행이라고 판단하지 않습니다.

전체 통과 조건은 **모든 필수 체크 `pass`이며 `snapshot_complete: true`** 입니다. 체크가 전부 `pass`여도 스냅샷이 불완전하면 `blocked`입니다. 이 도구의 보수적 정책에서는 `skipped`나 `neutral`도 성공으로 인정하지 않습니다. 호스팅 서비스의 브랜치 보호 정책을 그대로 재현한 도구가 아닙니다.

| 종료 코드 | 결과 | 처리 방법 |
|---|---|---|
| 0 | 로컬 입력 전부 통과 | 다음 별도 검증 단계로 이동. 바로 병합 금지 |
| 1 | 유효한 입력이지만 차단 | JSON/요약을 확인해 사유 해결 |
| 2 | 형식·사용법·파일 읽기 오류 | 자료 수집/정규화/호출부터 수정, 성공으로 변환 금지 |

기타 비정상 종료나 비어 있는 출력, 잘못된 JSON 역시 실패로 취급하세요. `|| true` 등으로 실패를 감추지 마세요.

## 4. 예제 및 재현

| 파일 | 상황 | 예상 전체 결과 / 종료 코드 |
|---|---|---|
| 01-all-pass.json | 세 OS의 합성 체크 성공 | pass / 0 |
| 02-stale-and-wrong-app.json | 이전 SHA 및 다른 App ID만 성공 | missing 포함, blocked / 1 |
| 03-ambiguous-rerun.json | 같은 체크에 서로 다른 두 run ID | ambiguous 포함, blocked / 1 |
| 04-incomplete-snapshot.json | 모든 체크는 성공, 수집 완전성 미확인 | blocked / 1 |
| 05-in-progress.json | 진행 중 및 대기 중 | not_success 포함, blocked / 1 |
| 06-non-success.json | 실패, neutral, skipped | not_success, blocked / 1 |
| 07-empty-observed.json | 관측 기록 없음 | missing, blocked / 1 |
| 08-extra-unrelated.json | 필수 성공 체크 + 무관한 실행 | pass / 0 |
| 09-case-sensitive-name.json | 체크 이름 대소문자 불일치 | missing 포함, blocked / 1 |
| 10-duplicate-run-id.json | 동일한 run ID 중복 | 입력 오류 / 2 |
| 11-missing-conclusion.json | conclusion 키 누락 | 입력 오류 / 2 |
| 12-duplicate-key.json | root의 snapshot_complete 중복 | 입력 오류 / 2 |
| 13-same-name-different-apps.json | 같은 이름, 서로 다른 App ID가 각각 필수 | 두 쌍 통과, pass / 0 |
| 14-cancelled-check.json | 취소된 Windows 검사 | not_success 포함, blocked / 1 |
| 15-korean-name.json | 정확히 일치하는 평범한 한글 체크 이름 | pass / 0 |
| 16-bidi-control.json | 방향 전환 제어 문자가 섞인 이름 | 입력 오류 / 2 |

```sh
python3 examples/verify_examples.py ./target/release/ci-head-audit
```

검증 스크립트는 미리 정의한 합성 기대값과 종료 코드·JSON 구조를 비교하고 반복 실행 결과 및 입력 파일의 변경 여부도 확인합니다. 실제 호스팅 CI나 실제 체크 실행을 확인하는 스크립트가 아닙니다.

## 5. 실제 PR 검증에 이용하기 전 확인할 것

이 도구는 **읽기 전용 내부 감사 보조 수단**입니다. 실제 CI 시스템에 연결하거나 자동화할 때에는 다음 증거를 별도로 확보해야 합니다.

1. 권한 있는 신뢰된 호출자가 대상 저장소와 PR 번호, 정확한 현재 head SHA를 확인합니다. 브랜치 이름, 축약 SHA, 이전 응답에서 저장한 SHA를 사용하지 않습니다. PR head와 플랫폼이 합성한 merge commit은 서로 다를 수 있습니다. 이 도구는 PR head 기준 입력 계약으로 정의하며 merge commit 검증을 대신하지 않습니다. CI 워크플로에서 정확한 PR head를 checkout해도 제공자에 표시되는 체크 연결 SHA는 합성 merge SHA일 수 있습니다. 별도의 제공자 연결 확인 및 현재 base와의 통합 검증이 필요합니다.
2. 보호된 base의 검토 완료 정책과 현재 브랜치 보호/규칙셋에서 필수 체크의 정확한 이름·허용 App ID 및 별도 심사 조건을 확인합니다. PR의 변경된 파일이나 댓글에 들어 있는 정책을 신뢰하지 않습니다. App ID의 정당성을 입력 JSON만으로 검증할 수는 없습니다.
3. 인증된 호스팅 서비스 원본에서 **이 정책에 해당하는 전체 최신 체크 목록**을 가져옵니다. 모든 페이지/관련 실행을 확인하고 누락, 제한, 인증 실패, 타임아웃, 조회 중 변경이 없었는지 확인합니다. 기록을 임의로 필터링하거나 성공만 골라내지 않습니다. 이 도구는 목록 수집이나 어떤 실행이 현재 유효한지 판단하는 API 어댑터를 제공하지 않습니다. 모호하거나 정보가 부족하면 `snapshot_complete: false` 또는 확인 실패로 남겨 둡니다.
4. 정규화한 기록에 원본에서 확인한 이름, App ID, SHA, ID, 상태, 결론을 보존합니다. 이 도구의 입력에 repository ID, PR 번호, 수집 시각, 실행의 현재성 또는 서명이 없으므로 이러한 연결과 진위는 호출자 증거로 따로 관리합니다. 실제 원본을 대조할 수 없는 파일(예: PR 공격자가 작성한 artifact)은 사용할 수 없습니다.
5. 재실행 후 동일 체크 기록이 둘 이상이면 제공자의 원본에서 현재 실행과 대체 관계를 파악하여 신뢰된 담당자가 수집 정책의 일관성을 확인할 때까지 보류합니다. 도구를 통과시키기 위해 오래된 실패를 수동으로 제거하지 않습니다. 현재 유효한 단일 기록을 신뢰된 방법으로 확정할 수 없으면 차단합니다.
6. 통과 후에도 정확한 현재 head에 대한 독립 리뷰, 요구되는 실제 빌드/테스트/보안 산출물, 브랜치 보호·승인·merge queue 조건, 대상과 계정 권한을 다시 확인합니다. 병합 전 head가 바뀌었다면 새 증거로 전부 재검증합니다. 원자적인 SHA 제한 등 실제 호스팅 서비스가 제공하는 경합 방지 절차를 별도로 사용하세요.

공식 근거 및 수집/정규화 시 검토 사항은 [증거와 운영 경계](docs/evidence.md)를 참조하세요.

신뢰되지 않은 PR 코드나 PR이 직접 만든 스냅샷·정책·감사 바이너리를 권한 있는 검증 환경에서 실행하지 마세요. API 토큰이나 비공개 실제 체크 정보를 이 공개 예제 또는 저장소에 넣지 마세요. 이 예제는 CI 실행, 브랜치 보호, 필수 검사 성공, 병합 자체를 흉내 내거나 증명하지 않습니다.

---

## English | Quick start and operational guide

CI Head Audit compares a **trusted normalized local snapshot** of check runs with required check identities for a specific PR head SHA. A previously successful run on an older commit, a similarly named check from another GitHub App, or an ambiguous rerun must not count as current evidence.

```sh
cargo build --release --locked
./target/release/ci-head-audit check examples/01-all-pass.json --json
python3 examples/verify_examples.py ./target/release/ci-head-audit
```

On Windows, use `target\release\ci-head-audit.exe`. All included samples are synthetic and prove no live CI results.

The input is a strict UTF-8 JSON object (not a raw provider response), a regular UTF-8 file no larger than 4 MiB (direct symlinks are rejected; this is not a filesystem sandbox against concurrent replacement or all aliases):

- Exact keys: `schema_version: 1`, `head_sha` (40 lowercase hexadecimal characters, not all zero), `snapshot_complete` (boolean), `required`, and `observed`.
- Required: 1–256 distinct `{name, app_id}` pairs. Observed: 0–10,000 records each with `check_run_id, name, app_id, head_sha, status, conclusion`, globally unique check run IDs.
- IDs are positive unsigned 64-bit integers. A trusted collector and verifier must preserve exact numeric values; JavaScript `Number` cannot represent every u64 precisely, so use lossless arbitrary-precision integer parsing/JSON handling where needed. Do not round or replace an ID with a numeric string. No API normalizer is included. Names have 1–200 UTF-8 bytes, reject Rust `char::is_control` characters and leading/trailing whitespace (`trim()`), and compare case-sensitively. Names additionally reject U+00AD, U+034F, U+061C, U+180E, U+200B–U+200F, U+2028–U+202E, U+2060–U+206F, U+FEFF, U+FFF9–U+FFFB, U+E0001, U+E0020–U+E007F anywhere. Ordinary Korean names and internal spaces are supported. This is not a complete Unicode confusable or impersonation detector.
- Status must be `queued`, `in_progress`, `completed`, `waiting`, `requested`, or `pending`. For completed runs, conclusion must be `success`, `failure`, `neutral`, `cancelled`, `skipped`, `timed_out`, `action_required`, `stale`, or `startup_failure`; other statuses require an explicitly present `null` conclusion.
- Unknown, missing, or duplicate keys, invalid types, unsupported enums and duplicate run IDs are invalid input. Do not map unsupported provider values to success.

For each required pair, exact name/App ID/head SHA matching yields:

| Verdict | Interpretation |
|---|---|
| `pass` | Exactly one matching completed success |
| `missing` | No matching run; check SHA/app/name and retrieval completeness |
| `ambiguous` | Multiple matching runs; resolve their current validity from trusted source data without choosing the largest ID or cherry-picking a success |
| `not_success` | Exactly one match, but not completed success; wait for or resolve that run |

Output JSON preserves required check order and contains `status`, `head_sha`, `checks` (each with `name`, `app_id`, `verdict`), and `snapshot_complete`. Exit 0 means every local requirement passed and completeness was asserted. Exit 1 means structurally valid but blocked, including an incomplete snapshot. Exit 2 means invalid input, usage or I/O; never substitute an empty success result for failure. Treat any other abnormal termination or malformed output as a failure. This deliberately does not accept neutral or skipped as success.

Use a trusted collector to obtain the exact current PR head and reviewed required-check identities from protected policy, as well as all relevant paginated current records from an authenticated provider. Checking out the exact head in a workflow does not by itself change the provider’s check association SHA; the provider may associate the check with a synthetic merge commit. Verify this association and current-base integration separately. Verify repository/PR binding, timestamps and run validity separately; this format neither carries nor proves that provenance. Do not infer freshness from a numeric ID. If a rerun or incomplete/unstable snapshot cannot be resolved by trustworthy source evidence, keep the gate blocked. Do not simply discard previous failures to make this tool pass. A trusted caller alone can assert snapshot completeness; the CLI does not prove it. Never use PR-provided data, policy or binaries as the sole privileged gate.

Before a real merge, independently confirm all required actual builds and tests, exact-current-head review, applicable branch protection/rulesets and merge queue, authorization, and the head again. A changed head requires new evidence. Use the provider's concurrency safeguards separately. The tool neither contacts GitHub nor fetches checks, handles branch protection, authenticates evidence, verifies reviews, runs CI, or merges/deploys code. See [source and normalization guidance](docs/evidence.md) for evidence boundaries.

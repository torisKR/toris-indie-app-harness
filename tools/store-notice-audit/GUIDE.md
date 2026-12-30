# 스토어 알림 감사 / Store Notice Audit: Quick Start

`store-notice-audit`는 Google Play와 Apple 심사 알림을 직접 확인하고 **정규화한 로컬 JSON**을 읽어, 서로 다른 알림과 동일 제출에 대한 반복 알림을 구분하는 도구입니다. 원본 메일을 읽거나 스토어 계정에 연결하는 도구는 아닙니다.

This command summarizes a **locally prepared, normalized JSON ledger**. It does not read or authenticate email, connect to a store account, or verify a release.

## 1. 시작하기 / Getting started

소스가 있는 `tools/store-notice-audit` 디렉터리에서 실행합니다. Rust 1.101.0을 사용한 검증을 기준으로 하며, 잠금 파일을 사용해 의존성 버전을 고정합니다. 처음 빌드에 필요한 의존성이 설치되어 있지 않으면 신뢰할 수 있는 개발 환경에서 먼저 `cargo fetch --locked`를 실행하세요.

Run from the `tools/store-notice-audit` crate directory. Tests use Rust 1.101.0 with locked dependencies. If your trusted environment has not cached them yet, fetch them once with `cargo fetch --locked`.

```sh
cargo build --locked --offline
```

macOS / Linux:

```sh
./target/debug/store-notice-audit summarize examples/01-shared-thread.json --json
./target/debug/store-notice-audit summarize examples/02-ios-repeated-submission.json --json
./target/debug/store-notice-audit summarize examples/03-invalid-conflicting-id.json
echo $?
```

Windows PowerShell:

```powershell
.\target\debug\store-notice-audit.exe summarize examples/01-shared-thread.json --json
.\target\debug\store-notice-audit.exe summarize examples/02-ios-repeated-submission.json --json
.\target\debug\store-notice-audit.exe summarize examples/03-invalid-conflicting-id.json
$LASTEXITCODE
```

세 번째 예제는 의도적으로 잘못된 입력이므로 종료 코드 2를 반환해야 합니다. `--json`을 생략하면 사람이 읽는 요약을 표시합니다.

The third example intentionally fails with exit code 2. Omit `--json` for a human-readable summary.

| Exit | 의미 / Meaning | 다음 행동 / Next step |
| --- | --- | --- |
| 0 | 유효한 기록을 집계함. 심사 이슈가 있어도 0일 수 있음. / Valid ledger summarized, even if it contains review issues. | 실제 스토어 확인은 별도로 진행. / Verify store state separately. |
| 2 | 입력, 식별자 또는 스키마가 유효하지 않음. / Invalid input, identity, or schema. | 기록을 수정한 후 다시 실행. 부분 결과에 의존하지 않음. / Correct the ledger and rerun; do not use a partial report. |

## 2. 입력 형식 / Input format

```json
{
  "schema_version": 1,
  "notices": [
    {
      "id": "demo-msg-01",
      "thread_id": "demo-thread-01",
      "kind": "play_update_live",
      "app_id": "com.example.puzzle.demo",
      "version": null,
      "submission_id": null
    }
  ]
}
```

- 최상위 객체에는 `schema_version` 값 1과 비어 있지 않은 `notices` 배열을 사용합니다. / Use schema version 1 and a nonempty notices array.
- 각 알림은 아래 여섯 필드를 모두 포함해야 합니다. 누락된 필드를 `null`로 처리하지 않습니다. / Every notice must include all six fields, including explicit nulls.
- `id`는 기록 전체에서 고유한 메시지 식별자입니다. 동일 ID와 동일한 필드 값의 반복은 한 번만 집계합니다. 동일 ID에 다른 값이 있으면 오류입니다. 여러 사서함의 알림을 합칠 때는 일관된 로컬 식별체계로 중복 ID 충돌을 방지합니다. / The message ID is globally unique in a ledger. An exact decoded replay is a no-op; conflicting reuse is an error. Use a stable local namespace when combining mailboxes.
- `thread_id`는 대화 그룹입니다. 여러 알림이 한 대화에 들어 있어도 각각의 메시지를 집계합니다. / A thread groups messages; it is **not** the deduplication key.
- `app_id`는 Google Play의 Android 패키지명 또는 Apple의 양수 십진 앱 ID 문자열입니다. 실제 데이터 대신 가상 ID를 예제에 쓰세요. / Use an Android package or a positive decimal Apple app ID string. Example IDs are fictional.
- `version`은 Apple 알림의 버전 문자열(숫자 구간 1–3개, 점으로 구분)입니다. Play의 경우 명시적인 `null`이어야 합니다. / Apple uses a numeric-dot version string (1–3 nonempty numeric segments); Play uses explicit null.
- `submission_id`는 Apple 제출을 식별하는 문자열입니다. 동일 제출 ID가 다른 앱 또는 버전에 쓰이면 오류입니다. Play의 경우 명시적인 `null`이어야 합니다. / Use an opaque submission ID for Apple. Reusing it for a different app or version is invalid; Play uses explicit null.
- 알려지지 않은 필드나 유형을 추가하지 마세요. / Do not add unknown fields or notice types.

| kind | app_id | version | submission_id | 기록 기준 / When to record |
| --- | --- | --- | --- | --- |
| `play_update_live` | Android package | `null` | `null` | 정확한 앱의 업데이트 공개 알림 / Play notice identifies the app's live update |
| `play_rating_live` | Android package | `null` | `null` | 등급 정보 알림 / Rating notice |
| `ios_review_issue` | Apple app ID string | string | string | 정확한 앱·버전·제출의 심사 이슈 알림 / Review issue notice for that exact app, version, submission |
| `ios_review_approved` | Apple app ID string | string | string | 정확한 앱·버전·제출의 심사 승인 알림 / Review approval notice for that exact app, version, submission |

## 3. 예제 / Walkthrough

모든 예제는 가상의 앱과 메시지만 사용합니다. / All examples are synthetic.

### A. 하나의 Play 대화, 세 건의 업데이트 / Three Play update notices in one thread

[01-shared-thread.json](examples/01-shared-thread.json)

동일 대화에 서로 다른 패키지의 업데이트 3건이 있고, 별도 대화에는 등급 알림 1건이 있습니다. 이미 본 메시지 하나도 다시 들어 있습니다. 예상 결과:

One thread contains three different update messages for three packages. A separate thread contains one rating message. One update message is replayed. Expected JSON summary:

```json
{
  "unique_notices": 4,
  "play_update_notices": 3,
  "play_rating_notices": 1,
  "ios_review_issue_notices": 0,
  "ios_review_approval_notices": 0,
  "distinct_ios_issue_submissions": 0,
  "distinct_ios_approved_submissions": 0
}
```

`play_apps`에는 앱별 업데이트/등급 알림 수가 각각 표시됩니다. 같은 스레드나 재전송 때문에 업데이트가 1건 또는 4건으로 잘못 집계되지 않습니다. 그러나 3건은 **알림 수**이지 앱 최초 출시 수, 실제 설치 버전 수, 또는 앱 이전 완료 수가 아닙니다.

The per-app records keep updates and rating notices separate. Three update notices are **not** proof of three distinct released versions, first launches, installed builds, or completed account transfers.

### B. 반복된 Apple 심사 알림 / Repeated Apple submission notices

[02-ios-repeated-submission.json](examples/02-ios-repeated-submission.json)

첫 번째 가상의 제출에는 서로 다른 메시지의 심사 이슈 알림 2건과 승인 알림 1건이 있고, 다른 제출에는 이슈 알림 1건이 있습니다. 예상 결과:

The first fictional submission has two distinct issue notices and one approval notice. A second submission has one issue notice. Expected JSON summary:

```json
{
  "unique_notices": 4,
  "play_update_notices": 0,
  "play_rating_notices": 0,
  "ios_review_issue_notices": 3,
  "ios_review_approval_notices": 1,
  "distinct_ios_issue_submissions": 2,
  "distinct_ios_approved_submissions": 1
}
```

`ios_submissions`에는 첫 제출의 이슈 2건/승인 1건, 두 번째 제출의 이슈 1건/승인 0건이 표시됩니다. 첫 제출이 여전히 반려, 최종 승인 또는 공개 상태인지 판단하지 않습니다. 서로 다른 이슈 알림 3건을 고유 반려 3건으로 간주하지 않습니다.

Per-submission records show 2 issue / 1 approval notices for the first submission and 1 issue / 0 approvals for the second. The tool does not infer the current or latest decision, public status, or distinct rejection count.

### C. 충돌하는 메시지 ID / Conflicting message identity

[03-invalid-conflicting-id.json](examples/03-invalid-conflicting-id.json)

하나의 메시지 ID에 서로 다른 앱 및 유형이 지정되어 있습니다. 종료 코드 2이며, 유효한 요약으로 처리하지 않습니다.

The same message ID has conflicting app and notice fields. Expect exit 2 and no valid summary.

## 4. 출력과 미확인 항목 / Output and unknowns

- `summary`: 고유 메시지, 유형별 알림, 이슈/승인 알림이 관측된 고유 Apple 제출 수의 집계. / Unique messages, notice counts by kind, distinct Apple submissions with issue or approval notices.
- `play_apps`: Android 앱별 `update_notices`, `rating_notices`. / Counts by Android package.
- `ios_submissions`: Apple 앱 ID, 버전 및 제출 ID별 `issue_notices`, `approval_notices`. / Counts by exact Apple app, version and submission.
- `limits`: `transfer_completion`, `installed_version`, `rollout`, `ios_public`, `review_reason`은 모두 `not_evaluated`입니다. / All five remain explicitly not evaluated.

이 도구는 알림 내용의 진위, 시간순 최종 판정, 구매·결제·정산, 실제 설치 버전, 계정 소유권, 공개 범위 또는 심사 사유를 증명하지 않습니다. 심사 승인과 공개 배포, 등급 알림과 앱 업데이트, 앱 이전 완료는 서로 다른 사실입니다.

This tool does not authenticate notices, determine the latest decision, verify payments, installed versions, account ownership, rollout, or the review reason. Review approval and public release, rating and update notices, and transfer completion are distinct facts.

## 5. 실무 흐름과 개인정보 / Working with real records

1. 실제 메일·스토어 읽기 권한은 당사자의 명시적 허가와 승인된 접근에서만 사용합니다. 도구 자체에는 로그인 기능이 없습니다. / Access real mail or consoles only with the owner's explicit authorization through approved access. The CLI itself does not log in.
2. 제목이나 최신 대화 미리보기만 보고 분류하지 않습니다. 해당 대화의 **개별 메시지와 모든 페이지**를 읽고, 정확한 앱/버전/제출을 확인합니다. 필수 값이 불명확하면 별도 미분류 메모로 남기고 추정해서 채우지 않습니다. / Do not classify from the subject or latest snippet alone. Read the individual messages and all relevant pages; verify the exact app, version and submission. Leave incomplete or ambiguous evidence unclassified rather than inventing missing fields.
3. 원본 발신자와 내용은 사적으로 확인한 뒤 필요한 필드만 정규화합니다. 알림 본문, 이메일, 액세스 링크, 계정 식별자, 인증 토큰 및 개인정보는 JSON 예제, 저장소, 공개 로그에 넣지 않습니다. / Verify the sender and content privately. Normalize only needed fields; do not paste original bodies, email addresses, access links, account identifiers, credentials or personal data into shared JSON, repositories or logs.
4. 집계 후 스토어 공개 상태나 정확한 심사 사유는 공식 화면에서 별도로 확인합니다. 이전 상태는 공식 이전 완료 통지 또는 대상 계정의 확인과 분리해 기록합니다. / After summarizing, use the official console or storefront to verify publication and actual review details. Keep account transfer evidence separate.
5. 이슈의 정확한 심사 항목·버전·빌드 및 메시지를 읽은 후 필요한 수정인지 판단합니다. 이슈 알림을 근거로 자동 재빌드/재제출하지 않습니다. / Read the exact reviewer message, affected item, version and build before choosing a fix. Do not auto-resubmit or rebuild based only on notice counts.

## 참고 / Further reading

- [알림과 증거 정규화 / Evidence normalization](evidence-normalization.md)
- [Gmail API: Manage threads](https://developers.google.com/gmail/api/guides/threads)
- [Google Play: Transfer apps](https://support.google.com/googleplay/android-developer/answer/6230247)
- [Google Play: Content ratings](https://support.google.com/googleplay/android-developer/answer/9859655)
- [App Store Connect: Reply to App Review messages](https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/reply-to-app-review-messages)

실제 사용 전에 최신 정책·공개 상태는 공식 문서와 해당 계정에서 확인하세요.

Review current policy and actual account/store state via the official sources before relying on operational decisions.

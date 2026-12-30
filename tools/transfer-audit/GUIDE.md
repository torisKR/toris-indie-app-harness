# Play Transfer Audit · 사용 가이드 / Quick guide

계정 간 앱 이전 시 요청 제출, 대상 계정 소유자 승인, 이전 완료, 이전 후 점검을 혼동하지 않도록 만든 **오프라인 체크리스트 감사 도구**입니다. This is an offline audit of recorded transfer milestones and attestations; it does not connect to Google Play or verify an account.

## 1. 시작하기 / Getting started

Rust/Cargo가 설치되어 있고 이 도구의 소스 및 잠금된 의존성이 준비되어 있어야 합니다. 먼저 이 도구의 crate 디렉터리에서 실행하세요. / Run from this tool's crate directory with Rust/Cargo installed and locked dependencies available.

```sh
cargo build --locked --offline
```

아래 명령은 가상의 이전 이력을 읽기만 합니다. 예제에는 실제 이메일·접수증·공식 통지 등 실증빙 자료가 없습니다. / These commands read synthetic transfer logs only; the fixtures contain no real emails, receipts, notices, or underlying evidence.

macOS / Linux:

```sh
./target/debug/play-transfer-audit check examples/01-accepted-pending.json
./target/debug/play-transfer-audit check examples/02-completed-all-checks.json --json
./target/debug/play-transfer-audit check examples/03-mixed-batch.json --json
echo $?
```

Windows PowerShell:

```powershell
.\target\debug\play-transfer-audit.exe check examples/01-accepted-pending.json
.\target\debug\play-transfer-audit.exe check examples/02-completed-all-checks.json --json
.\target\debug\play-transfer-audit.exe check examples/03-mixed-batch.json --json
$LASTEXITCODE
```

의존성이 아직 캐시에 없다면 신뢰할 수 있는 개발 환경에서 먼저 `cargo fetch --locked`로 가져오세요(네트워크 사용). 도구를 실행할 때는 스토어 로그인, 서비스 계정, API 키 또는 결제 정보가 필요하지 않습니다. / If dependencies are not cached, fetch the locked versions first in a trusted environment (network required). No store login, service account, API key or payment details are needed to run this tool.

### 종료 코드 / Exit codes

| Code | Meaning / 의미 | Next step / 다음 행동 |
| --- | --- | --- |
| 0 | Every listed transfer has all seven local checks / 모든 등록 건의 로컬 점검 기록 완료 | Review the underlying private evidence / 원본 근거 최종 검토 |
| 1 | Valid log; at least one transfer is pending / 이력 유효, 미완료 이전 건 존재 | Check state and `missing_checks` / 상태 및 누락 점검 확인 |
| 2 | Invalid input, transition, or execution / 입력·상태 전이·실행 오류 | Fix the log or command, then re-run / 이력·명령 수정 후 재실행 |

종료 코드 1은 유효한 대기 상태입니다. 코드 0도 실제 Google 승인이나 수익 지급 및 광고·결제 정상 동작을 보장하지 않습니다. / Code 1 is a valid pending result. Code 0 is not a guarantee of Google approval, payout, or working ads or billing.

## 2. 이전 상태 / Transfer states

```text
requested ──► accepted ──► completed ──► verified
  요청 제출      대상 소유자 승인   이전 완료       로컬 점검 기록 완료
                                  └────── 7 distinct checks ──────┘
```

| State | Record only when / 기록 기준 |
| --- | --- |
| `requested` | 실제 이전 요청 제출이 확인되었을 때 / Request submission is confirmed. |
| `accepted` | 동일 이전 요청을 **대상 계정 소유자가 승인**했음을 확인했을 때 / The intended target account owner has approved that exact request. |
| `completed` | 해당 배치·패키지의 이전 완료 근거가 확인되었을 때 / Completion evidence is confirmed for that exact batch and package. |
| `verified` | `completed` 후 7종 점검을 모두 기록하면 도구가 판정 / Derived by the tool after all seven checks are recorded after completion. Not a Google status. |

일반 요청 접수 알림만으로는 대상 계정 소유자 승인도, 이전 완료도 확인할 수 없습니다. 다른 앱의 완료 알림이나 공개 버전 업데이트도 해당 이전 완료 또는 계정 소유의 근거가 아닙니다. / A generic acknowledgment confirms neither the target owner's approval nor completion. A notice for another app or a public version update is not evidence of the matching transfer's completion or account ownership.

## 3. 실제 작업 순서 / Workflow

1. 이전 전에 요청 출처, 해당 패키지와 배치를 비공개로 확인하고 `requested`를 기록합니다. / Confirm the request source, package and batch privately, then record `requested`.
2. 해당 요청에 대한 대상 계정 소유자 승인과 공식 이전 완료를 **별도로** 확인한 뒤 `accepted`, `completed`를 순서대로 기록합니다. / Confirm the intended target account owner's approval and official completion separately, then record `accepted` and `completed` in order.
3. 이전이 완료되면 아래의 7개 항목을 실제 담당자가 점검한 뒤 종류별 이벤트를 기록합니다. / After completion, have the responsible operator examine each of the seven checks, then record its event.
4. 확인되지 않은 항목은 기록하지 않습니다. 적용되지 않는 항목(N/A)은 실제로 비적용임을 확인한 뒤 비공개 근거에 이유를 남기고 그 점검 여부를 기록합니다. / Do not attest to unknown items. If a check is not applicable, confirm and document the reason in private evidence before recording that check.
5. 명령을 다시 실행하고 누락 항목을 해결합니다. `verified`는 7종 로컬 증빙 기록의 존재만 뜻합니다. / Re-run the command and resolve missing checks. `verified` means only that all seven local attestations are present.

| Event kind | 확인할 근거 / Evidence to examine |
| --- | --- |
| `target_ownership` | 대상 계정에 해당 앱의 이전 완료 상태 및 관리 권한 확인 / Exact app in the intended target account and management access |
| `test_groups` | 기존 테스트 그룹, 트랙, 테스터 이용 가능성 및 별도 이관·등록 필요 여부 확인 / Test tracks, groups, tester access and any required reconfiguration |
| `linked_services` | Firebase, OAuth, API 프로젝트 등 연동 서비스 소유·권한·구성 확인 / Linked service ownership, permissions and configuration |
| `billing` | 상품·구독·구매 복원 흐름 등 결제 준비 및 기존 구매 처리 기준 확인 / Product, subscription, purchase restoration and legacy purchase handling readiness |
| `ad_integrations` | 광고 SDK·연동 계정·설정과 정책 준수 점검; 실광고 클릭 금지 / Ad SDK, linked account, configuration and policy review; no live ad clicks |
| `settlement_records` | 이전 전후 정산·재무 기록 접근, 보관 및 대사 책임 확인 / Access, retention and reconciliation responsibilities for settlement records |
| `legacy_orders` | 이전 전 주문 조회, 환불·지원 절차 및 담당 계정 확인 / Prior-order access, refund/support procedure and responsible account |

위 항목은 실제 Console 및 서비스 상태를 담당자가 확인할 체크리스트이며, 항목 자체가 자동 검사 기능은 아닙니다. [증거 기록 기준](transfer-evidence-ko.md)을 함께 확인하세요. / These are checks for an operator to examine in the actual Console and services, not automated capabilities. See the [manual evidence criteria (Korean)](transfer-evidence-ko.md).

## 4. 입력 형식 / Log format

```json
{
  "schema_version": 1,
  "events": [
    {"id": "example-001", "batch_id": "demo-batch", "package": "com.example.puzzle.demo", "kind": "requested"},
    {"id": "example-002", "batch_id": "demo-batch", "package": "com.example.puzzle.demo", "kind": "accepted"}
  ]
}
```

- `events`는 빈 배열이 아니어야 하며, 버전과 필드는 위 형식을 따릅니다. / Provide a non-empty event list using the shown version and fields.
- 이전 건의 식별자는 `batch_id`와 `package`의 조합입니다. 해당 조합의 최초 이벤트는 `requested`입니다. / Each transfer is keyed by batch and package and begins with `requested`.
- 이벤트 ID는 로그 전체에서 고유합니다. 모든 필드가 동일한 ID 재전송은 한 번만 처리합니다. 다른 내용에 같은 ID를 재사용하면 오류입니다. / Event IDs are log-wide. An identical retry is a no-op; reusing an ID for different data is invalid.
- 근거는 해당 배치·패키지에만 적용됩니다. 다른 배치로 이전 건을 완료할 수 없습니다. / Evidence applies only to the matching batch and package.
- `verified`는 이벤트 종류로 입력하지 않습니다. 일곱 항목을 모두 기록했을 때의 결과 상태입니다. / Do not enter `verified` as an event kind; it is the derived state.

## 5. 예제 / Sample logs

| Fixture | Expected result / 예상 결과 | Exit |
| --- | --- | --- |
| [01-accepted-pending.json](examples/01-accepted-pending.json) | `accepted`, 대상 계정 소유자 승인 후 이전 완료 전 / Target owner approved; awaiting completion | 1 |
| [02-completed-all-checks.json](examples/02-completed-all-checks.json) | `verified`, 일곱 종류 기록 / All seven attestations | 0 |
| [03-mixed-batch.json](examples/03-mixed-batch.json) | `com.example.focus.demo`: `completed` with five missing checks; `com.example.puzzle.demo`: `verified`. An identical duplicate is deliberate. / 서로 다른 상태와 동일 이벤트 재전송 사례 | 1 |

혼합 배치에서는 앱 하나가 점검을 모두 통과해도 다른 앱이 미완료라면 전체 결과는 1입니다. 각 `transfers` 항목의 `state`와 `missing_checks`를 보세요. / A mixed batch returns 1 if any transfer is pending even when another has all checks. Inspect the per-transfer state and missing checks.

예를 들어 첫 번째 파일을 `--json`으로 검사하면 다음 구조를 출력합니다(가독성을 위해 줄바꿈). / The first fixture's JSON result has this structure (formatted for readability):

```json
{
  "schema_version": 1,
  "transfers": [
    {
      "batch_id": "demo-pending",
      "package": "com.example.puzzle.demo",
      "state": "accepted",
      "missing_checks": [
        "target_ownership", "test_groups", "linked_services", "billing",
        "ad_integrations", "settlement_records", "legacy_orders"
      ]
    }
  ]
}
```

## 6. 개인정보와 한계 / Privacy and limits

- 실제 증빙은 별도 비공개 시스템에 보관합니다. 이 로그에는 계정 이메일·Google 계정 ID·서비스 키·Secret·서명 자료·주문/거래 번호·잔액·개인정보·증빙 원문을 넣지 않습니다. 프로젝트의 앱 소유 정보 자체도 민감할 수 있으므로 실제 로그를 공개하지 마세요. / Keep underlying evidence private. Do not include account emails or IDs, service keys, secrets, signing material, order or transaction IDs, balances, personal data, or raw evidence. Even app ownership histories may be sensitive; do not publish a real log.
- 도구는 이력의 형식, 순서, 기록된 체크 여부만 판정합니다. 실제 이메일이나 접수증을 입력받거나 증빙으로 판정하지 않으며, 실제 소유권, 증빙의 진위, 서비스 정상 작동, 정책 충족, 정산·환불·출시를 검증하거나 변경하지 않습니다. / The tool checks format, sequence and recorded assertions only. It does not ingest or authenticate emails or receipts, nor check or change ownership, service behavior, policy compliance, settlement, refunds, or releases.
- 앱 이전 절차와 출시·테스트 요건은 별개입니다. 테스트 요건을 우회하거나 실제 이전/승인·결제·광고 동작을 시험할 목적으로 이 도구를 사용하지 않습니다. / Transfer and production/testing requirements are distinct. Do not use this tool to bypass testing requirements or execute real transfer, approval, payment or advertising actions.

현재 정책은 [Google Play 공식 앱 이전 안내](https://support.google.com/googleplay/android-developer/answer/6230247?hl=ko)에서 다시 확인합니다. / Check the [official Google Play app transfer guide](https://support.google.com/googleplay/android-developer/answer/6230247?hl=en) for current requirements.

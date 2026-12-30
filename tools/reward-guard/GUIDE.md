# Reward Guard | 보상형 광고 QA 가이드

**KO:** 보상형 광고 연동 뒤 "광고는 끝났는데 보상이 없음", "한 번 봤는데 보상이 두 번 지급됨" 같은 문제를 출시 전에 재현하기 위한 오프라인 도구입니다. 앱·게임 엔진, 광고 네트워크와 독립적인 **합성 QA 기록**을 검사합니다. 실제 광고를 호출하거나, 계정을 읽거나, 플레이어 재화를 바꾸지 않습니다.

**EN:** Reproduce missing and duplicate reward grants before a release using normalized, synthetic QA traces. The audit is independent of the app engine and ad provider. It never starts an ad, accesses an account, or changes a player's balance.

## 1. 빠르게 실행 | Quick start

Rust 1.101.0 툴체인을 준비한 뒤 저장소 내 `tools/reward-guard`에서 실행하세요. 설치 및 최초 의존성 다운로드·빌드 시간은 별도입니다. / From a checkout, install the [Rust toolchain](https://rustup.rs/) once if needed (`rustup toolchain install 1.101.0 --profile minimal`). Run from the `tools/reward-guard` crate directory. Toolchain setup and first dependency download/compilation are separate from the demo.

공개 의존성이 아직 캐시되지 않았다면 먼저 신뢰할 수 있는 환경에서 `cargo +1.101.0 fetch --locked`를 실행하세요. / If locked public dependencies are not cached, fetch them first in a trusted environment with `cargo +1.101.0 fetch --locked`.

```sh
cargo +1.101.0 build --release --locked --offline
./target/release/reward-guard check examples/01-reward-once.json
./target/release/reward-guard check examples/01-reward-once.json --json
```

Windows PowerShell:

```powershell
.\target\release\reward-guard.exe check examples/01-reward-once.json --json
$LASTEXITCODE
```

POSIX shell에서 상태를 확인하려면 실행 후 `echo $?`를 사용합니다. / In a POSIX shell, use `echo $?` immediately after the command to inspect the exit status.

### 동일 기록의 보상 기대 검사 | Compare the same trace against a QA expectation

[03-interleaved-no-reward.json](examples/03-interleaved-no-reward.json)은 A의 무보상 종료, B의 표시 실패, Z의 정상 보상과 1회 지급을 모두 포함합니다. A는 보상 콜백 관측이 없고 최종화되어 있으므로 일반 규칙에서는 정상입니다. **테스트 계획에서 A의 보상을 별도로 기대하는 경우** 같은 기록은 콜백 누락으로 실패합니다.

The same [fixture](examples/03-interleaved-no-reward.json) records one dismissal without earning, one display failure and one rewarded attempt. The ordinary rules allow an explicitly finalized dismissal with no earning or credit. If an independent QA case specifically expected the dismissed attempt to earn, that identical record must instead fail.

```sh
./target/release/reward-guard check examples/03-interleaved-no-reward.json --json
# expected exit 0
./target/release/reward-guard check examples/03-interleaved-no-reward.json --expect-reward a-dismissed --json
# expected exit 1: missing_expected_reward_callback
./target/release/reward-guard check examples/03-interleaved-no-reward.json --json --expect-reward z-reward
# expected exit 0
./target/release/reward-guard check examples/02-late-callback-replay.json --expect-reward demo-late --json
# expected exit 0
```

Windows PowerShell (after the same Cargo build):

```powershell
.\target\release\reward-guard.exe check examples/03-interleaved-no-reward.json --json
$LASTEXITCODE
.\target\release\reward-guard.exe check examples/03-interleaved-no-reward.json --expect-reward a-dismissed --json
$LASTEXITCODE
.\target\release\reward-guard.exe check examples/03-interleaved-no-reward.json --json --expect-reward z-reward
$LASTEXITCODE
.\target\release\reward-guard.exe check examples/02-late-callback-replay.json --expect-reward demo-late --json
$LASTEXITCODE
```

| 옵션 / Option | 예상 결과 / Expected result |
| --- | --- |
| no explicit expectation | 3 observed attempts pass |
| `--expect-reward a-dismissed` | 2 pass, 1 fail (`missing_expected_reward_callback`) |
| `--expect-reward z-reward` | 3 pass; only Z has `expected_reward: true` |
| late fixture, `--expect-reward demo-late` | 1 pass; 2 earned observations, 1 credit |

**주의 / Important:** 이 예제는 동일 관측값에 독립적으로 선택한 테스트 의도를 적용하는 비교입니다. 실제 앱 QA에서는 테스트 계획을 사전에 검토하고 기록된 시도 ID와 같은 합성 토큰을 사용하세요. 실제 광고 종료·노출·클릭, UI 메시지, 설정된 보상 수량 또는 검사할 트레이스의 결과 자체에서 기대 보상을 추론하지 않습니다. 이 도구는 보상 자격을 판정하거나 보상을 지급하지 않으며 SDK의 버그를 수정하지 않습니다.

Choose the synthetic token and expected scenario in a reviewed test plan before examining the trace; correlate it with the corresponding observed attempt. Do not derive expected rewards from the trace under inspection, dismissal, impressions, clicks, configured units or a UI message. This is an opt-in QA gate for explicitly named attempts, not a grant instruction or an assertion of whole-session coverage.

## 2. 기록을 만드는 방법 | Prepare a trace

1. **테스트 세션만 기록:** 실제 광고의 클릭, 노출, 계정 식별자, 기기 ID, 광고 단위 ID, 구매 영수증, SSV 서명·키, 사용자 정보, 잔액, 실제 통화값은 수집하지 마세요. 로컬 QA의 합성 데이터 또는 개발자가 승인한 비식별 합성 재현 사례를 사용하세요. / Capture only synthetic QA scenarios. Never include real user or device IDs, ad-unit IDs, clicks, impressions, receipts, SSV signatures or keys, balances, or real currency.
2. **시도 토큰을 지정:** 예를 들어 `demo-reward`는 한 번의 시도이며 다음 시도와 공유하지 않습니다. 동시에 두 시도가 진행되어도 `attempt_id`로 구분합니다. / Assign one synthetic attempt token to each attempted ad flow, even when flows interleave.
3. **관측 순서 그대로:** 이벤트 번호 예시는 단순 토큰이며 시간값이 아닙니다. JSON 배열에서 실제 테스트 관측 순서를 유지하세요. 처리 순서를 맞추기 위해 이벤트를 재정렬하지 않습니다. / Preserve observation order; do not sort events into an ideal lifecycle. Example event IDs are tokens, not timestamps.
4. **관측과 지급을 구분:** 보상 콜백 관측은 `earned`, QA에서 앱의 개별 재화 지급 작업을 관측하면 `granted`입니다. 지급하지 않은 경우 `granted`를 기록하지 않습니다. 콜백을 받은 것만으로 지급 작업을 기록하지 마세요. / `earned` is a reward callback observation, while `granted` is an observed application credit operation in your QA harness. Do not equate them.
5. **재전송과 새 작업을 구분:** 같은 기록을 재전송할 때만 동일한 `event_id`와 동일한 내용을 사용합니다. 새로운 콜백 관측이나 독립적인 지급 작업은 새 ID여야 합니다. 다른 실제 작업을 고의로 같은 ID로 합치면 중복 지급을 발견할 수 없습니다. / Reuse an event ID only for a replay of exactly the same observation; new observations and independent credit operations must receive new IDs.
6. **마지막을 명시:** 광고 종료 후 관련 콜백과 지급 작업까지 관측이 끝났음을 테스트 담당자가 확인한 뒤에만 `finalized`를 기록합니다. 종료 콜백 `dismissed` 자체는 관측 종료가 아닙니다. 미디에이션 경로에서 보상 콜백이 광고 종료 콜백 뒤에 도착하는 사례도 테스트하세요. / Add `finalized` only when the tester explicitly closes the observation window after all relevant callbacks and grant operations. Ad dismissal is not the observation boundary; test mediation paths where the reward callback arrives later. The tool does not assume any SDK guarantees a universal callback order.

> 로그를 라이브 상태에 연결하는 기능이나 자동 타임아웃은 없습니다. QA 창의 최종화 시점은 통합 테스트에서 결정합니다. / This tool has no live log hooks or automatic timeout. Your integration test defines the observation boundary.

옵션 `--expect-reward ATTEMPT_ID`를 사용할 때에는 해당 시도만 보상 콜백 기대 대상으로 지정하며 기존 `earned`·`granted`·`finalized` 기록 규칙은 유지됩니다. 합성 시도 ID를 여러 번 지정할 수 있으나 같은 ID를 중복 지정하면 안 됩니다. / Optional `--expect-reward ATTEMPT_ID` flags add independently declared expected attempts without changing how observations or finalization are recorded. Repeat the option after FILE for distinct IDs (up to 10,000); the position relative to `--json` is immaterial. Use non-option synthetic IDs: the exact tokens `--json` and `--expect-reward` cannot be expectation values.

## 3. 입력 형식 | Input schema

UTF-8 JSON 파일, 루트 객체의 `schema_version: 1` 및 `events` 배열을 사용합니다. 각 이벤트에는 다음 네 필드가 **모두** 필요합니다. / Use a UTF-8 JSON file containing the versioned events object. Every event must contain all four fields.

| Field | 의미 / Meaning |
| --- | --- |
| `event_id` | 파일 전체에 걸쳐 고유한 합성 관측 ID / synthetic observation ID globally unique within a file (apart from exact replay) |
| `attempt_id` | 같은 광고 시도에 속한 관측 묶음 / synthetic token for the attempted flow |
| `kind` | 아래 여섯 종류 중 하나 / one of the six kinds below |
| `amount` | 가상 정수 재화 단위 또는 명시적 `null` / virtual integer units or explicit `null` |

두 ID의 길이는 1~64 ASCII 문자이며 영문자, 숫자, `_`, `-`만 허용됩니다. / Both IDs are 1–64 ASCII letters, digits, underscores or hyphens.

| `kind` | `amount` | 기록해야 할 시점 / Record when |
| --- | --- | --- |
| `started` | 정수 / integer | 시도가 시작되고 예상 보상 수량을 확정 / attempt starts with expected units |
| `earned` | 정수 / integer | 보상 콜백 관측 / a reward callback is observed |
| `granted` | 정수 / integer | 개별 앱 재화 지급 작업 관측 / an individual application credit operation is observed |
| `dismissed` | `null` | 표시된 광고의 종료 관측 / shown ad dismissed |
| `failed` | `null` | 해당 시도의 최종 표시 실패 / terminal show failure for this attempt, not a separate preload or load failure |
| `finalized` | `null` | 관측 창을 명시적으로 닫음 / explicitly end the observation window |

정수 수량은 1~1,000,000,000의 양의 정수입니다. 소수, 숫자 문자열, 0, 음수, 불리언은 허용하지 않습니다. 비금액 이벤트도 `amount: null`을 생략하면 안 됩니다. / Amounts for `started`, `earned`, and `granted` must be positive JSON integers from 1 through 1,000,000,000. No decimal, numeric string, boolean, zero or negative amount. Non-amount events still need explicit `null`.

[정상 지급 예제 / Successful reward fixture](examples/01-reward-once.json):

```json
{
  "schema_version": 1,
  "events": [
    {"event_id": "evt-01", "attempt_id": "demo-reward", "kind": "started", "amount": 5},
    {"event_id": "evt-02", "attempt_id": "demo-reward", "kind": "earned", "amount": 5},
    {"event_id": "evt-03", "attempt_id": "demo-reward", "kind": "granted", "amount": 5},
    {"event_id": "evt-04", "attempt_id": "demo-reward", "kind": "dismissed", "amount": null},
    {"event_id": "evt-05", "attempt_id": "demo-reward", "kind": "finalized", "amount": null}
  ]
}
```

이 예제가 성공하면 기록상 예상 보상 5단위에 대해 보상 관측 1회, 지급 작업 관측 1회, 종료 및 최종화가 모두 있습니다. 실제 앱 잔액에 5단위가 적립되었다는 보장은 아닙니다. / A successful report shows one observed earning callback, one observed credit operation of five units, a terminal dismissal and explicit finalization. It does not establish the actual app balance.

파일 제한: 최대 1 MiB, 1~10,000개의 원시 이벤트(중복 관측 재전송 포함), 비어 있지 않은 배열. 중복/누락/알 수 없는 키나 종류, 지원하지 않는 버전, 잘못된 JSON 및 충돌하는 이벤트 ID는 입력 오류입니다. 안정적인 로컬 일반 파일만 사용하며 입력 파일 자체가 심볼릭 링크인 경우 거부됩니다. / File bounds: at most 1 MiB and 1–10,000 raw events including replays. Rejects duplicate, missing or unknown keys, unknown version/kind, malformed JSON, and conflicting event IDs. Use a stable local regular file; the input itself must not be a symbolic link. The utility is not a filesystem sandbox or hostile file-race defense.

## 4. 결과 읽기 | Interpret the result

| Exit | 의미 / Meaning | 다음 단계 / Next |
| --- | --- | --- |
| 0 | 모든 시도 `pass` / every attempt passes the recorded contract | 실기기·통합 테스트 유지 / continue device and integration tests |
| 1 | 유효한 기록에 `fail` 또는 `incomplete` 존재 / valid trace with a failure or incomplete observation | 보고서의 시도별 오류·누락 확인 / inspect the report; investigate or complete observation |
| 2 | 잘못된 입력·인수·파일 또는 동일 이벤트 ID의 내용 충돌 / invalid input, arguments, file, or conflicting event identity | 기록 형식과 파일 경로 수정 / correct source recording and file; no partial report |

- `pass`: 위반 없이 명시적 최종화, 종료 또는 실패가 있어야 합니다. 보상 콜백이 없고 지급도 없이 종료·표시 실패가 기록된 경우 역시 올바른 무보상 경로입니다. / No violations and explicit finalization with a terminal dismissal or failure. A path ending without any reward callback or credit operation may pass.
- `fail`: 위반이 하나라도 발견됨. 이후 사건을 추가해도 이미 위반된 기록이 성공으로 바뀌지는 않습니다. / At least one violation exists. A later event cannot erase a prior violation.
- `incomplete`: 지금까지 위반은 없지만 `finalized`가 없음. 콜백·지급·종료가 모두 있어도 종료 마커 없이는 통과하지 않습니다. / No recorded violations yet, but finalization is missing even when callbacks, credit and dismissal have all been seen.

**기대 검사의 결과 / Expected-reward results:** 지정된 ID 자체가 관측되지 않으면 관측 0건·`expected_units: null`의 실패 항목(`missing_expected_attempt`)을 추가합니다. 명시적으로 최종화한 지정 시도에서 `earned`가 0건이면 `missing_expected_reward_callback` 위반을 추가합니다. 보상 기대 지정이 최종화를 대신하지 않으며 정상 지급·금액·종료 등 기존 검사도 유지됩니다. 미최종화 시도는 기존 위반이 없으면 여전히 `incomplete`입니다.

If the named attempt is absent, emit a failing attempt entry with zero observations and null expected units. If it was explicitly finalized without earning, flag the missing expected reward callback. The expectation does not override lifecycle errors or auto-finalize an incomplete attempt. Only named attempt entries include `expected_reward: true`; their addition can change the attempt summary but never the trace's event counts. Without the option, legacy output is unchanged. Duplicate or malformed expected IDs, missing option values and more than 10,000 expected IDs exit 2 without stdout.

대표 JSON 요약 필드 / Key JSON summary fields:

- `unique_events`, `replayed_events`: 고유 기록 수와 동일 ID/동일 내용 재전송 수. / Count distinct records and exact repeats.
- `earned_callbacks`: 새 ID로 관측된 보상 콜백 수. / Count distinct observed earning callbacks.
- `grant_events`: 새 ID로 관측된 지급 작업 수. / Count distinct credit operation records.
- `violations`: 중복 제거 및 사전순 정렬된 위반 코드. / Deduplicated, lexicographically sorted violation codes.

| Violation | 설명 / Meaning |
| --- | --- |
| `missing_start` | 첫 관측이 시작 기록이 아님 / first observation is not a start |
| `duplicate_start` | 같은 시도에 추가 시작 기록 / a new start on an existing attempt |
| `amount_mismatch` | 예상 수량 부재 혹은 다른 수량 / missing expected amount or nonmatching amount |
| `grant_before_earn` | 보상 관측 전에 지급 관측 / credit observed before any earning callback |
| `multiple_grants` | 서로 다른 ID의 지급 기록 두 개 이상 / at least two distinct credit operation records |
| `conflicting_terminal` | 종료와 표시 실패가 같은 시도에 발생 / both dismissal and show failure |
| `earned_and_failed` | 표시 실패와 보상 콜백이 같은 시도에 기록 / show failure and earning callback coexist |
| `grant_on_failure` | 표시 실패에 해당하는 시도에 지급 기록 / credit operation on a failed attempt |
| `missing_terminal` | 최종화 시 종료·표시 실패 모두 없음 / finalized without a terminal observation |
| `missing_grant` | 최종화 시 보상 콜백 있고 지급 없음 / earning without a credit operation at finalization |
| `missing_expected_attempt` | 기대한 시도 자체가 기록에 없음 / explicitly expected attempt absent (opt-in only) |
| `missing_expected_reward_callback` | 기대한 시도를 최종화했으나 보상 콜백 없음 / explicitly expected, finalized attempt lacks earning observation (opt-in only) |
| `after_finalized` | 최종화 이후 같은 시도의 새 이벤트 / distinct event after finalization |

미리 기록된 `finalized` 뒤에 새 이벤트가 들어오면 관측 경계 위반입니다. 동일 이벤트 ID와 내용의 단순 재전송은 무시합니다. 내용이 달라진 동일 ID는 파일 전체를 입력 오류(exit 2)로 처리합니다. / A new event after `finalized` is a boundary violation; a replay of the exact same event ID and semantic content is ignored, but conflicting reuse of an event ID invalidates the whole input.

## 5. 직접 재현해 보기 | Try the synthetic cases

| 입력 / Fixture | Exit | 기대 결과 / Expected behavior |
| --- | ---: | --- |
| [01-reward-once.json](examples/01-reward-once.json) | 0 | 콜백·지급·최종화 1건 / normal exactly-one recorded grant |
| [02-late-callback-replay.json](examples/02-late-callback-replay.json) | 0 | 종료 후 보상 관측, 같은 수량의 두 콜백, 동일 지급 기록 재전송; 고유 지급 1건 / earning after dismissal, two distinct earning callbacks, exact grant-record replay; one recorded credit |
| [03-interleaved-no-reward.json](examples/03-interleaved-no-reward.json) | 0 | 세 시도 분리, 무보상 종료·실패도 정상 / interleaved independent attempts including no-reward dismissal and show failure |
| [04-grant-regressions.json](examples/04-grant-regressions.json) | 1 | 두 번 지급 및 지급 누락 / multiple grants and missing grant |
| [05-finalization-boundary.json](examples/05-finalization-boundary.json) | 1 | 최종화 뒤 새 이벤트 위반, 별도 시도 관측 미완료 / late event after finalization and an incomplete attempt |
| [06-order-and-amount.json](examples/06-order-and-amount.json) | 1 | 잘못된 수량, 선지급 및 충돌하는 종료 상태 / wrong units, grant-before-earn, conflicting terminal |
| [07-invalid-event-id.json](examples/07-invalid-event-id.json) | 2 | 한 이벤트 ID가 두 시도에 충돌 / global event identity conflict |
| [08-invalid-amount.json](examples/08-invalid-amount.json) | 2 | `dismissed`의 수량이 null이 아님 / non-null amount on dismissal |

정상 JSON 출력 및 기대 종료 코드는 각각 `*.expected.json`과 [expected-exits.json](examples/expected-exits.json)에 있습니다. / Valid trace JSON expectations and all expected exit codes are provided alongside the fixtures. Run the reproducible fixture smoke check after building:

```sh
python3 verify_examples.py ./target/release/reward-guard
```

Windows:

```powershell
python verify_examples.py .\target\release\reward-guard.exe
```

검증 스크립트는 JSON 및 일반 출력의 실제 종료 상태, 전체 JSON 기대값, 반복 실행의 결정성, 입력 파일 불변성을 확인합니다. 실패 예제의 exit 1·2는 의도된 기대 결과입니다. / The smoke check validates exact JSON, expected human/JSON exit codes, repeat determinism, and unchanged input files, including explicit-reward checks against the unchanged no-reward and late-callback fixtures. Nonzero statuses in the negative examples are expected, not test-runner failures.

## 6. 출시 게이트에 적용하기 | Use in a release gate

**문제 사례 / Why this matters:** [AppLovin MAX Unity #551](https://github.com/AppLovin/AppLovin-MAX-Unity-Plugin/issues/551)에는 특정 DT Exchange Android 미디에이션 경로에서 시청·종료 후 보상 콜백이 누락됐으며 제공 데모 앱에서도 재현됐다는 보고가 있습니다. [Google Mobile Ads Flutter #1505](https://github.com/googleads/googleads-mobile-flutter/issues/1505)는 특정 Android Next-Gen 버전에서 네이티브 광고 객체 또는 Activity가 없는 경우 표시 호출이 성공으로 반환되지만 필요한 콜백이 전달되지 않을 수 있음을 다룹니다. 두 공개 이슈는 콜백 관측과 테스트 의도를 구분할 이유를 보여줍니다. 이 도구는 해당 네이티브 동작을 재현·수정하지 않고 실제 SDK에서 수집되지 않은 증거도 검증할 수 없습니다.

The reported MAX #551 symptom motivates checking an independently expected reward even when no earning was recorded. Flutter #1505 illustrates a different silent show/terminal-callback problem; an incomplete observation must remain nonpassing, not be converted into a fabricated dismissal or failure. These public issues describe reported environments, not universal SDK behavior or adoption of this project. [AdMob Ad Inspector](https://developers.google.com/admob/android/ad-inspector) and [LevelPlay's integration test suite](https://docs.unity.com/en-us/grow/levelplay/sdk/android/integration-test-suite) remain complementary provider-level tools; Reward Guard compares local synthetic test records instead of exercising an SDK.

앱 광고 통합의 테스트 계측에서 제공자가 지원하는 테스트 광고 방법/테스트 환경을 별도로 사용하세요. **이 도구는 실광고 송출, 클릭·노출을 요구하지 않습니다.** QA에서 발생시키려는 상황마다 별도 합성 trace를 만들고, 유효한 테스트 케이스에서 예상하지 못한 상태 변화가 발생하면 배포 전 investigation 경로로 넘기세요. / Use the provider's documented test mode or test-ad mechanism in your integration environment. This tool does not require production ads, live impressions or ad clicks. Create a separate synthetic trace for each QA scenario and investigate any unexpected result before a release.

실제 재화 지급을 보장하려면 앱 저장소/서버의 독립적인 적립 내역 대사와 멱등성 테스트가 필요합니다. 서버 검증을 적용한 경우 진짜 서명·트랜잭션 검증 및 인증·인가·리플레이 방지는 별도 보안 검토 대상입니다. 이 JSON은 승인된 테스트 증거가 아니라 사람이 만든 가공/합성 관측입니다. / Reconcile independent app or server balance records and test idempotency separately. For server verification, review authentic signatures/transactions, authorization, and replay protection independently. The JSON is normalized or synthetic observations, not authenticated evidence.

출력의 `limits`에 있는 네 가지 영역은 모두 `not_evaluated`로 남습니다.

- SDK callback behavior / 실제 SDK 콜백
- receipt authenticity / 영수증 진위
- actual player balance / 실제 플레이어 재화
- production ad revenue / 실서비스 광고 수익

**Do not interpret `pass` as proof of store approval, correct provider behavior, verified receipt authenticity, actual once-only credit, real payout, or a security certification.** / **통과는 스토어 심사, 실제 SDK 검증, 영수증 검증, 실제 정확히 한 번 지급, 수익 지급 또는 보안 인증을 보장하지 않습니다.**

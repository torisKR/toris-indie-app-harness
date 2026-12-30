# Play transfer audit

A local, read-only checklist for the transfer of Android apps between Google
Play developer accounts. It distinguishes request, target-account acceptance,
the transfer-completed notice, and recorded post-transfer checks. A successful
app update or a support ticket receipt does **not** establish a transfer.

The tool does not connect to Google, validate signatures or ownership, contact
accounts, upload data, submit a transfer, change Firebase or billing, test an
ad, or perform a payment. It reports the claims that **you recorded** in the
input; `verified` means all seven local attestations are present, not that
Google or this software verified a transfer or release.

## Quick start

Requires Rust and Cargo (baseline: Rust 1.101.0) and the dependencies in
`Cargo.lock`.

```sh
cargo build --locked --release
cargo run --locked -- check examples/pending.json --json
cargo run --locked -- check examples/verified.json
```

The first example exits **1** deliberately. The second exits **0**. Both are
fictional; neither establishes a real transfer. After the locked dependencies
have been fetched, add `--offline` before Cargo's `--` separator for
a network-independent build/run. The built CLI itself has no network
dependency.

```text
play-transfer-audit check FILE [--json]
```

The command returns:

| Exit | Meaning |
|---|---|
| 0 | Every listed transfer has a complete, correctly ordered lifecycle and all seven local attestations |
| 1 | Valid input, but at least one transfer/attestation is pending |
| 2 | Invalid input, unsupported schema, conflicting event ID, invalid lifecycle, unreadable input, or other CLI/I/O failure |

On input errors, the tool emits a short diagnostic to stderr, without echoing
the file path, event values, or parser's raw errors. It does not produce a
partial status report for invalid data. On success or pending, the report is on
stdout, ordered by batch ID then package. Reported batch IDs and package names
are visible in stdout: use synthetic or non-sensitive identifiers in shared
logs. Event IDs are not printed.

## Version 1 input

A JSON object with exactly two properties, `schema_version` set to the integer
1 and a nonempty array of `events`. Every event has exactly four string
properties. The input array is event order: there are no implicit dates,
priority rules, or cross-batch inferences.

```json
{
  "schema_version": 1,
  "events": [
    {
      "id": "event-1",
      "batch_id": "demo-batch",
      "package": "com.example.game",
      "kind": "requested"
    },
    {
      "id": "event-2",
      "batch_id": "demo-batch",
      "package": "com.example.game",
      "kind": "accepted"
    }
  ]
}
```

Use stable event IDs for deduplication. Replay of the same event ID and exact
decoded fields is harmless, even after subsequent transitions. Reusing an ID
for a different batch, package, or kind makes the entire input invalid. An
event with a new ID cannot repeat or regress a lifecycle transition.

| Lifecycle kind | Record only after |
|---|---|
| `requested` | The actual transfer request for this package and batch is submitted |
| `accepted` | The target account accepts that precise request (not a generic support receipt) |
| `completed` | The transfer-completed notice identifies the precise package and batch |

Only after `completed`, record each of the following checks after inspecting
the corresponding evidence. A transfer remains `completed` until all seven
checks are recorded; then its state becomes `verified`. The checks can be
recorded in any order. A second event with a new ID for an already recorded
check is harmless but cannot fulfill a different check.

| Evidence kind | Manual check before recording |
|---|---|
| `target_ownership` | Target console shows the transferred package and intended owner/access |
| `test_groups` | Relevant test tracks/groups and tester access reviewed and restored where required |
| `linked_services` | Relevant linked services (e.g. Firebase and account/project access) reviewed |
| `billing` | Relevant billing and purchase/restore behavior reviewed by an authorized operator |
| `ad_integrations` | Relevant ad/account integration and policy status reviewed without clicking live ads |
| `settlement_records` | Relevant pre-transfer settlement/report history retained and accessible |
| `legacy_orders` | Relevant pre-transfer order records and applicable handling reviewed |

These are manual checklist categories, not proof of store eligibility, service
availability, revenue, signing, production deployment, or successful live
testing. For a category that does not apply, independently review the category
and document why it does not apply in your private evidence; never mark it
merely to make the command green. Keep that evidence in an authorized private
location, not in this ledger.

Use the same batch ID and package name for a single lifecycle. A second request
for the same package in another batch needs its own complete event sequence.
Completing one record does not complete any other. Public updates, support
ticket receipts, and any unrecognized kinds are invalid events. The CLI never
assumes missing evidence, nor does it accept or complete actual transfers.

The parser rejects unknown/duplicate/missing object fields, unknown event
kinds, malformed JSON, and inputs over 1 MiB or 10,000 raw events (including
duplicate events). Event and batch IDs are restricted to 1–128 ASCII bytes
starting with an alphanumeric byte, followed by alphanumeric bytes, period,
underscore, or hyphen. Package IDs follow an ASCII dotted app-ID shape with
at least two nonempty segments, each beginning with a letter and continuing
with letters, digits, or underscore; the audit's local limit is 255 bytes.
These bounds are input safety rules, not claims about Google Play validation.
The CLI rejects an ordinary direct symlink, Windows direct reparse point,
directory, or special file. Parent path components may resolve symlinks; trust
the path you provide. The tool assumes a stable local file, not a hostile
concurrently replaced filesystem; it is not a sandbox or a path race defense.
A read is capped even if a file grows. It does not write input files.

## JSON output

The quick-start JSON example produces records in stable order. The
`missing_checks` array lists unrecorded checks in the seven-category order
above, even when the lifecycle has not reached completion. The JSON fields
are `schema_version`, `transfers`, and, per transfer, `batch_id`, `package`,
`state`, and `missing_checks`.

For example (one accepted record):

```json
{
  "schema_version": 1,
  "transfers": [{
    "batch_id": "demo-batch",
    "package": "com.example.game",
    "state": "accepted",
    "missing_checks": [
      "target_ownership", "test_groups", "linked_services", "billing",
      "ad_integrations", "settlement_records", "legacy_orders"
    ]
  }]
}
```

## Tests and official guidance

```sh
cargo fmt --all -- --check
cargo clippy --offline --locked --all-targets -- -D warnings
cargo test --offline --locked --all-targets
```

These tests operate on synthetic local files without accessing any developer
account. Google Play procedures and eligibility can change; consult [the
official app transfer instructions](https://support.google.com/googleplay/android-developer/answer/6230247)
and the current console. Do not use this checklist to evade account
verification, testing, or production access requirements.

## 한국어 핵심 안내

앱 이전 신청, 정확한 대상 계정의 수락, 이전 완료 통지, 사후 7개 항목 확인을
각각 구분하는 오프라인 체크리스트입니다. 이전 완료 통지가 있어도 정산 이력,
기존 주문, 결제, 광고, 연결 서비스, 테스터, 실제 소유권을 확인하기 전에는
`verified`가 아닙니다. 이 상태는 기록된 항목이 모두 존재한다는 뜻이지,
Google의 실제 이전·심사·수익·배포를 검증한다는 뜻이 아닙니다. 실제 계정이나
금융 자료, 개인정보, 증빙 원본은 공개 저장소에 넣지 마세요.

# Store Notice Audit

A small, offline Rust CLI for **normalized store-notice evidence**. It answers two common administrative questions without confusing email metadata with app state:

- Several Play update/rating notices may share the same mail thread. Count unique **message IDs**, not threads, and separate update notices from ratings.
- Several App Store review notices may refer to the same submission. Count issue and approval **notices** separately from distinct submissions in each category. A new issue notice is not automatically a distinct rejection.

The tool does not read mailbox accounts, authenticate senders, parse raw email, query stores, or infer releases, the latest review state, account ownership, installed builds, rollout, reviewer reasons, or transfer completion. It accepts only manually prepared or trusted-adapter normalized records; a record is an assertion, not proof.

## Run

Rust 1.101.0 with the committed lockfile was used for development. Once locked dependencies are available in the Cargo cache:

```sh
cargo build --offline --locked --release
cargo run --offline --locked -- summarize examples/notices.json
cargo run --offline --locked -- summarize examples/notices.json --json
cargo run --offline --locked -- summarize examples/conflict.json --json
```

The first example is fictional and valid (exit 0); the second fixture has an intentionally conflicting submission scope (exit 2, diagnostic only). Offline builds require previously fetched dependencies. The built executable has no network dependency at runtime. On Linux/macOS run `./target/release/store-notice-audit summarize FILE` or append `--json`. On Windows PowerShell use `.\target\release\store-notice-audit.exe summarize FILE`.

- Exit **0**: valid normalized input and a count report, not evidence of a successful release or ownership change.
- Exit **2**: invalid arguments, unreadable input, unsupported/invalid schema, conflicting IDs, bounded-input violation, or output failure.

Invalid input produces no partial report. Diagnostics are static and deliberately do not echo raw paths, keys, message IDs, or values.

## Version 1 input

A JSON object with exactly `schema_version: 1` and a nonempty `notices` array. Each object must contain every key shown below, including explicit `null` for the two Play-only absent fields. Unknown, duplicated, missing, or wrongly typed keys, positional arrays in place of objects, and non-string kind tokens are rejected.

```json
{
  "schema_version": 1,
  "notices": [
    {
      "id": "synthetic-msg-1",
      "thread_id": "synthetic-thread-1",
      "kind": "play_update_live",
      "app_id": "com.example.game",
      "version": null,
      "submission_id": null
    },
    {
      "id": "synthetic-msg-2",
      "thread_id": "synthetic-thread-2",
      "kind": "ios_review_issue",
      "app_id": "9001",
      "version": "1.0",
      "submission_id": "synthetic-submission-1"
    }
  ]
}
```

| Kind | app_id | version | submission_id |
| --- | --- | --- | --- |
| `play_update_live` | Android package | null | null |
| `play_rating_live` | Android package | null | null |
| `ios_review_issue` | iOS decimal app ID | version string | opaque submission ID |
| `ios_review_approved` | iOS decimal app ID | version string | opaque submission ID |

- IDs (`id`, `thread_id`, and iOS `submission_id`) must match ASCII `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`. Use stable message IDs, namespaced before normalization if importing from multiple sources, never thread IDs as a replacement for a message ID.
- An Android package has at least two nonempty dot-separated segments, each starting with an ASCII letter and followed only by ASCII letters, digits, or underscores. Maximum 255 bytes.
- An iOS app ID is a positive canonical decimal string (first digit 1–9, subsequent ASCII digits, at most 128 bytes). No leading zero.
- An iOS version is one to three nonempty ASCII numeric segments separated by dots, up to 128 bytes. Version strings are compared literally; no numeric ordering, trimming or approval/release timing is inferred.
- Play version and submission ID are always `null` in this schema. A notice alone does not establish numeric installed version or rollout.
- Replaying an exactly decoded matching message record is idempotent. A changed field under the same ID makes the entire input invalid (including a different thread or platform). Different IDs count separately even if all other values match. Same submission ID across different app IDs or version strings is invalid; an issue and approval for one submission may coexist. Neither decides which state is latest.

## Output and limits

`--json` produces schema version 1 with:

- `summary` totals `unique_notices`, `play_update_notices`, `play_rating_notices`, `ios_review_issue_notices`, `ios_review_approval_notices`, `distinct_ios_issue_submissions`, and `distinct_ios_approved_submissions`.
- `play_apps` per-package update/rating notice counts, ordered lexically by `app_id`.
- `ios_submissions` issue/approval notice counts, ordered lexically by exact `app_id`, `version`, and `submission_id`.
- `limits`: `transfer_completion`, `installed_version`, `rollout`, `ios_public`, and `review_reason` are always `not_evaluated`.

The same distinct submission can appear in both approval and issue totals because these are independent observed notice categories. Do not add these two totals to infer a count of distinct submissions across categories.

The input must be a stable, explicit local regular file (direct symlinks/reparse points and ordinary nonregular files are rejected). The read is bounded to **1 MiB** including whitespace, and raw records to **10,000** before deduplication. The program does not modify the file. This is not an OS sandbox or a defense against hostile filesystem races or symlinked parent directories. Do not run it against changing or untrusted paths. Output includes app IDs and submission IDs, but no source message/thread IDs. Keep real input/output in private operator-controlled storage, never public test fixtures or CI logs. Never place credentials, addresses, raw emails or user data in the normalized ledger.

## Release workflow

For a real deployment decision, obtain separate official console/reviewer evidence and public store evidence where available. A Play rating notice is not a release notice. A Play update notice is not a transfer-completion notice. An iOS approval is not public-store release evidence. Do not trigger an actual transfer, publication, resubmission, or rebuild from these counts.

For transfer-stage tracking use the separate local `play-transfer-audit` tool with its own evidence contract.

## Tests

```sh
cargo fmt --all -- --check
cargo clippy --offline --locked --all-targets -- -D warnings
cargo test --offline --locked --all-targets
```

Integration tests cover exact totals and JSON shape, idempotence, conflicting message/submission scopes, deterministic ordering, malformed/ambiguous schema, required nullable fields, output limits, identifier/size/count boundaries, no raw values on errors, input-file preservation and direct symlink rejection.

This crate is a local candidate; cross-platform hosted CI and actual console verification are separate gates.

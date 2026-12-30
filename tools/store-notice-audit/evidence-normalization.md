# Evidence normalization / 알림 증거 정규화

This CLI validates an operator-prepared JSON ledger, not email authenticity, mailbox completeness, review status or public availability. Never publish mailbox extracts.

1. Read the authoritative full message and every relevant message in its thread, following pagination. Gmail message ID identifies a message; thread ID groups messages and does not deduplicate them. Use a synthetic or consistently pseudonymized immutable message ID in test data.
2. Identify actual app, notice kind, and evidence separately. An Android update publication notice is not a content-rating notice. A rating notice does not prove an update is live. The supported Play kinds have explicit null version and submission fields.
3. For Apple, identify the numeric app ID, exact version and exact submission identity. Repeated issues on the same submission are separate messages. Issue and approval can coexist within a submission; do not invent a chronology or treat approval as public release. A resolution may use the same build; do not infer a new submission ID from a subject line or build number alone.
4. If required evidence is missing or ambiguous, leave it unresolved outside the normalized ledger, rather than fabricate an ID. Exact duplicates are idempotent; conflicting IDs fail closed.
5. After review approval, verify actual release state or public listing independently; Pending Developer Release is not public. Confirm exact market and version where relevant.

Schema and synthetic examples: [guide](GUIDE.md). The audit neither requests messages nor submits changes. Keep raw correspondence, account and app identifiers, attachments, order data and customer information private.

Official references:
- [Gmail thread management](https://developers.google.com/gmail/api/guides/threads)
- [Gmail list messages](https://developers.google.com/gmail/api/reference/rest/v1/users.messages/list)
- [Google Play content ratings](https://support.google.com/googleplay/android-developer/answer/9859655)
- [App Store Connect app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses)

Reconstructed from previous evidence research; verify current source policies before operations.

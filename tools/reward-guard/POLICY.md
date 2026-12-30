# Reward Guard — official SDK evidence and QA boundaries

Reviewed 2026-12-30 UTC. This is an original engineering note based on official developer documentation and public issue reports; it is neither a provider product nor an ad-policy determination. `reward-guard` v1 audits an offline, synthetic, normalized trace. It never serves an ad, invokes an SDK, credits a balance, verifies an SSV signature, or measures revenue.

## Callback ordering / 보상 콜백 순서

- Android (Google Mobile Ads SDK Legacy): handle earned rewards through `OnUserEarnedRewardListener.onUserEarnedReward`. Google-served ads notify earning before dismissal; mediation can differ because the third-party source controls its callbacks. A single close callback carrying reward information is adapted to earning followed by dismissal. [Android rewarded ads](https://developers.google.com/admob/android/rewarded)
- iOS: the reward handler (`userDidEarnRewardHandler`) is separate from the fullscreen delegate's dismissal. Google-served ads deliver the reward handler first. Mediation depends on the third-party SDK; an adapter receiving one close-with-reward event emits the earn event first. [iOS rewarded ads — FAQ](https://developers.google.com/admob/ios/rewarded)
- Unity LevelPlay Android: reward and close notifications can arrive asynchronously, including a reward notification after closing. Continue to observe the reward independently from close. [LevelPlay Android rewarded integration](https://docs.unity.com/en-us/grow/levelplay/sdk/android/rewarded-ads-integration)
- Consequently, the fixture contract permits both earn-before-dismiss and dismiss-before-earn. Dismissal alone, a click, or an impression is not an earned reward. The test must observe the app's credit operation separately; a second identical-value **credit operation** can still be an overpayment. This permissive fixture model does not promise that every adapter emits both orders, nor prescribe production callback ordering.

## Normalize a test trace / 테스트 기록 변환

The following mapping is a recommended test convention, not a provider's raw payload schema:

| Fixture kind | Observation |
| --- | --- |
| `started` | Before one explicit show attempt, allocate a fresh synthetic attempt token and record the expected positive integer virtual units. Not proof of an impression; a load or preload is a different operation. |
| `earned` | Observe the reward-earning callback and its amount. Do not infer earning from closing the ad or from its configured reward alone. This observation is not authenticated proof. |
| `dismissed` | Android `onAdDismissedFullScreenContent`, iOS `adDidDismissFullScreenContent`. |
| `failed` | Terminal display failure of this same attempt: Android `onAdFailedToShowFullScreenContent`, iOS `didFailToPresentFullScreenContentWithError`. Do not map unrelated preload/load failures or errors for different attempts here. |
| `granted` | Observe an app credit actually applied in the controlled fixture, not a request, callback, UI message, or retry alone. |
| `finalized` | Tester explicitly ends observation after all relevant callbacks and credit operations have been collected. It is not an SDK event or a fixed timeout. |

Document callback mappings for the SDK and adapters actually in use. Use synthetic tokens (no account/device IDs, raw callback URLs, logs with personal data, credentials, or real user balances). Reuse a synthetic event ID for retransmission of the *same* observation; assign a distinct ID for a different observed event, including genuinely distinct grants. Preserve observation order instead of sorting timestamps or inventing callbacks. Convert amounts only when the app's virtual-unit convention is unambiguous; do not silently round fractional values to fit v1. The fixture has no currency/item-type field, so check reward item identity and non-integer amounts elsewhere.

## Independent QA expectations / 독립적인 QA 기대값

Declare `--expect-reward ATTEMPT_ID` for a synthetic test case that independently expects an earning callback. Choose its attempt token before examining the recorded result. A finalized dismissal without earning can be valid in the ordinary audit, but fails with an explicit reward expectation. A named attempt absent entirely also fails; observations without a finalization marker do not become complete merely because a reward was expected. These checks concern the selected recorded test case, not the entire session, and never establish reward eligibility, receipt authenticity or actual credit.

A public [MAX Unity #551](https://github.com/AppLovin/AppLovin-MAX-Unity-Plugin/issues/551) report describes missing reward notifications from a particular mediated network after completion. [Flutter #1505](https://github.com/googleads/googleads-mobile-flutter/issues/1505) concerns a silent display-call return in certain Android Next-Gen conditions with no corresponding callback. These reports motivate independent QA expectations, not assumptions about all provider behavior. Do not derive expectations from an observed close, elapsed time, configured amount, impression or UI message; do not invent callbacks, mark early finalization or automatically award a reward.

한국어: 사전 검토한 합성 QA 계획에서 보상을 기대한 시도 ID만 지정합니다. 해당 시도가 없거나 명시적으로 관측을 마쳤는데 보상 콜백이 없으면 차단합니다. 지정하지 않은 시도에는 기존 규칙이 적용되고 미완료 관측을 강제로 성공시키지 않습니다. 실제 광고 자격·보상 지급·스토어 승인 또는 전체 세션 관측을 증명하지 않습니다.

## SSV and retry caveats / 서버 검증과 재전송

Google's SSV documents describe a separate service-to-server signed callback, verification using the corresponding Google public key and ECDSA (keep signed content unchanged), and a provider transaction identifier. This is a different trust boundary from the app's local earn handler. SSV delivery can be delayed; Google also documents retries if an endpoint is unreachable or does not return its expected success response. It recommends balancing responsiveness against validation: immediate client reward with later verification, or waiting for verified SSV where economy integrity matters. [Android SSV](https://developers.google.com/admob/android/ssv) · [iOS SSV](https://developers.google.com/admob/ios/ssv)

For real systems, separately design signature/key-rotation validation, reward-item and attempt/account correlation, durable transaction deduplication and atomic ledger crediting. In particular, one client reward plus one verified SSV must not automatically imply two credits. Replaying an exact normalized JSON observation (same event ID) is a no-op **in the audit only**. This is not evidence that a server retry, a second grant hidden behind a reused ID, or a real balance update is safe. Do not record live SSV URLs, signatures, transaction identifiers, or custom account data in the fixture.

The verifier's `grant_before_earn` checks only observed order. For SSV-driven architectures, define an appropriate normalized eligibility observation and separately verify its authenticity; never fabricate a client callback to achieve a pass. There is no signature verification, network request, receipt interpretation, or proof of completeness in this tool.

## QA checklist / 확인 절차

1. Use a synthetic harness first and keep real SDK testing separate. Independently declare one expected-reward case and one ordinary dismissed-without-earn case, check that a missing expected callback/attempt blocks, and check actual controlled credit observations, not just a success UI.
2. Test both callback orders, repeated observations, conflicting IDs, two genuine credit operations, amount mismatch, terminal display failure, and multiple interleaved attempt tokens. Ensure a credit is never inferred solely from dismissal. Check that no finalize marker means incomplete (unless a prior violation already makes it fail); a valid finalized failure with no earn/credit can pass the lifecycle check.
3. For recorded integration QA, wait for the explicit observation endpoint. Never turn a delayed callback into a failed show by guesswork or add a finalize marker merely to suppress incomplete output.
4. If an authorized developer later performs SDK/device integration testing, use official demo units or properly configured test devices, never deliberate production-ad interactions. Google's demo units exercise Google ads, not the actual mediation mix. For each mediation network enable its supported test mode; its creatives need not have Google's test label. If unsure, do not interact. [Android test ads](https://developers.google.com/admob/android/test-ads) · [iOS test ads](https://developers.google.com/admob/ios/test-ads)
5. Record SDK/adapter versions, tested platform, fixture outcome and independent device/ledger evidence; remove test-only configuration as the platform guides require before publishing. This repository's fixture pass is not evidence of real SDK callbacks, receipt authenticity, actual player balance, production revenue, account policy compliance, or release readiness.

한국어 요약: 미디에이션에서는 닫기와 보상 콜백 순서를 하나로 강제하지 않습니다. 콜백 수신과 실제 지급은 별개로 기록하고, 관찰 종료는 테스트 담당자가 명시합니다. 합성 기록만 검사하며 하나의 결과로 실제 광고·정산·스토어 심사를 증명하지 않습니다.

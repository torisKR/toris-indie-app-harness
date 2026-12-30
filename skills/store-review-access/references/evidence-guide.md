# Engineering evidence guide / 점검 증거 가이드

이 표의 아홉 항목은 `location-gated-anonymous-chat`이라는 **한 가지 내부 점검 프로필**이다. Google이 이 아홉 테스트 또는 메뉴를 일률적으로 요구한다는 뜻이 아니다. 공식 요구사항과 출처는 [official-sources.md](official-sources.md)를 읽는다.

This is a nine-case in-house test plan for one app profile, not nine mandated Google Play tests. Read the linked official sources and adapt your own assessment for other app types; do not mark an out-of-profile app as passing.

## Before measuring / 테스트 전에

1. Match the actual review or release candidate to its app ID, version/build, track, package artifact and SHA-256. Review approval and public availability are separate. Source code, a listing description, an old build or a notification cannot prove the submitted bytes.
2. Run on an approved local or staging test environment with synthetic adult test actors, an isolated test queue, and harmless invented messages such as `QA ping A`. Keep the path representative of the release build. If an app bundle (AAB) generates installed APKs, document the verified bundle-to-install relationship privately; their hashes are not interchangeable. Do not claim a candidate was tested if that relationship is unverified.
3. Record only short opaque aliases in the local checklist. Store any necessary redacted supporting observations in authorized restricted storage, outside the repo, CI output or examples. No production accounts, credentials, usernames, location history, actual conversation, child data, genuine abuse reports or graphic material.

1. 실제 제출/출시 대상의 앱 ID·버전/빌드·트랙·아티팩트 SHA-256과 테스트 대상을 대조한다. 심사 승인과 공개 상태는 따로 확인한다. 소스·스토어 설명·이전 빌드만으로는 제출본을 증명하지 못한다.
2. 승인된 로컬 또는 스테이징에서 가상 성인 QA 계정, 격리된 접수 대기열, 무해한 가상 메시지(`QA ping A` 등)를 사용한다. 출시 경로와 테스트 경로의 차이를 기록한다. AAB와 설치된 APK의 해시는 서로 같을 필요가 없으므로 빌드/설치 연계 증거를 별도 보관한다. 연계가 불명확하면 통과로 표시하지 않는다.
3. 체크리스트에는 안전한 임의 참조값만 기록한다. 상세 증거는 권한이 확인된 비공개 장소에 최소한으로 보관한다. 실제 계정·개인정보·대화·위치·비밀값·아동 관련 자료·실제 신고를 공개 저장소, 예제, CI에 넣지 않는다.

## Test matrix / 점검표

| Check ID | 관찰한 통과 조건 / Evidence to observe |
| --- | --- |
| `reviewer_access_without_location` | 위치 미허용/위치 제약 상태에서도 승인된 심사용 경로를 통해 필요한 기능에 도달한다. 예시 대화 화면만으로는 불충분하다. / From denied or out-of-area location, the approved review route reaches actual in-scope features. A static chat preview does not suffice. |
| `public_chat_report` | 공개 채팅의 가상 메시지로 앱 내 신고·사유 선택·제출·결과를 직접 확인한다. / Submit a synthetic concern from a public conversation and observe the outcome inside the app. |
| `direct_message_report` | 수락된 QA 계정 간 1:1 대화에서 앱 내 신고가 완료된다. / Complete a report in an accepted private test conversation without leaving the app. |
| `report_failure_retry` | 안전한 테스트 오류를 유도해 실패를 성공으로 표시하지 않고 재시도·복구가 이해 가능함을 확인한다. / With an injected test failure, the UI distinguishes failure from success and offers a usable recovery path. |
| `moderation_receipt` | 지정된 QA 접수 담당자가 동일한 가상 신고가 실제 격리 대기열에 도달했음을 확인한다. UI 표시 또는 가짜 DB 호출만으로는 불충분하다. / An authorized test moderator confirms the synthetic report arrived at the isolated queue, not merely that a success message was shown. |
| `published_standards` | 로그아웃한 새 브라우저에서 심사에 사용할 공개 URL, 앱/개발자명, CSAE 금지 규정을 확인한다. 한 번의 로컬 조회가 전 세계 접근을 증명하지는 않는다. / Inspect the declared public page signed out, including name and explicit prohibition. One probe cannot prove availability worldwide. |
| `designated_contact` | 지정된 실제 역할의 책임 범위·연락 가능성 확인. 개인 이름·연락처는 로컬 체크리스트에 쓰지 않는다. / Verify responsibility and reachability of the designated contact; keep identity and contact details out of the checklist. |
| `declaration_checked` | 권한 있는 담당자가 현재 콘솔 선언의 내용과 실제 검증한 기능·공개 규정·담당자 및 대응 절차가 일치하는지 읽기 전용 대조한다. / An authorized owner compares the current declaration with the observed functionality, standards, contact and response process; no automatic edits or self-certification. |
| `csam_handling_process` | 문서화한 대응·상신 책임과 관할 기관 신고 절차를 무해한 모의 연습으로 검토한다. / Review the documented escalation, response and authority-reporting process in a harmless tabletop exercise. Never use actual abusive content or file a live report as a test. |

The matrix records local attestations. `pass` requires an observation/reference from the matching candidate and workflow, `fail` records an observed unmet condition, `not_run` means no adequate observation. Unsupported, ambiguous or stale evidence stays incomplete. All required cases must be present and passing on one matching candidate for a complete local checklist. A `synthetic` record can exercise only the format and workflow; it cannot establish production compliance. Even a `local-attestation` does not authenticate supporting observations, verify legal compliance, or predict review approval.

`pass`는 일치한 대상과 경로에서 실제 확인한 관찰·참조값이 있는 경우만 사용한다. 실패가 관찰되면 `fail`, 증거가 없거나 평가하지 못했다면 `not_run`이다. 합성 기록(`synthetic`)의 통과는 형식·워크플로 테스트일 뿐이며 실제 앱 준수를 증명하지 않는다. `local-attestation` 역시 참조값의 진위·법률 준수·스토어 승인을 인증하지 않는다.

## Stop conditions / 중단 기준

If a real safety concern comes up, stop treating it as test material. Use the designated response process and appropriate authority guidance; do not collect, copy or redistribute harmful material for this workflow. Do not submit, appeal, certify, contact someone, change privacy settings or edit a live system through this skill. Prepare a remediation checklist for human approval only.

실제 안전 문제가 발견되면 합성 테스트로 취급하지 말고 지정 대응 절차와 관련 기관 안내를 따른다. 이 워크플로를 위해 유해한 자료를 수집·복제·공유하지 않는다. 실제 신고·이의신청·자기 인증·심사 제출·외부 연락·권한 또는 운영 설정 변경은 이 스킬이 수행하지 않는다. 수정 계획만 별도 승인 대상으로 준비한다.

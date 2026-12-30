---
name: solo-monorepo-production
description: Plan and verify a local-first, multi-app mobile/game monorepo using scoped React Native/Expo, Flutter and Godot workflows; avoid indiscriminate indexing/builds and distinguish evidence from release actions.
---

# Solo monorepo production harness

## Prepare the work deliberately
1. Ask for the goal and app scope; inspect project manifests, repository instructions and current ignored/generated paths. Do not discover credentials, index every app, or inherit irrelevant project instructions.
2. Maintain a small app manifest with unique ID, relative root, Android/iOS/platform intent, stack, artifact contract and relevant shared dependencies. Keep signing, API secrets and owner IDs out.
3. Scope by changed paths using a reviewed base-revision app/watch/global configuration and a successful, unfiltered, complete Git diff of the intended revisions. If paths, config, graph or diff completeness are uncertain, select all apps or fail closed. Treat both ends of renames and copies as potentially affected. A manifest or impact plan is not an executed SDK test. Never infer release or store readiness from file presence.
4. Provide each worker a distinct app/worktree or owned files. Use a read-only plan first, test-first for behavior, independent review for critical boundaries. Do not mutate another app's lockfile or merge without current head evidence and intended approval.
5. Use a stack-specific toolchain only when present: RN/Expo lint/types/unit then actual native build, Flutter analyze/test then native build, Godot headless checks then platform export. Record executable command, revision, platform and outcome; do not fabricate device or hosted CI evidence.

## Production checks
- Game and UI assets: original or rights-cleared sources, record provenance, expected dimensions, sprite frames/atlas, transparency, import settings and performance budgets. Review at intended screen size. Do not reconstruct protected artwork, audio or gameplay assets.
- App flow: first-use onboarding, real user needs, accessibility/contrast, offline and recovery paths, data safety. Validate monetization with synthetic receipts/fixtures; no real purchases or ad clicks.
- Releases: per-app identifier, semantic version/build numbers, actual artifact checks, test matrix and signed artifact only as appropriate. Upload/schedule/deploy are separate authorized actions.
- Final evidence table: app, commit, format/lint/unit, native build, artifact identity, device QA, store state, reviewer, blocker. Missing/invalid/skipped is not PASS. Keep all original data local; share only synthetic examples.

A local manifest tool may help if installed; otherwise record exact repository paths without executing builds or claiming verified results.

선택 도구: 로컬 `reward-guard`가 설치된 경우 보상형 광고 합성 트레이스를 감사할 수 있다. SDK 콜백의 반복/순서와 앱 지급 작업 관측 기록을 구분한다. 사전에 독립적으로 검토한 보상 기대 시도는 `--expect-reward ATTEMPT_ID`로 지정하여 기대 콜백·시도 누락을 차단할 수 있다. 지정하지 않은 시도에는 일반 규칙을 적용하며 기록을 위조하거나 관측을 자동 최종화하지 않는다. 콜백 관찰은 영수증 또는 SSV 검증이 아니며 실제 잔액/수익을 보장하지 않는다. 광고 테스트 ID와 공식 테스트 기기 가이드를 검토하되 현재 하네스는 합성 파일만 읽으며 실광고 클릭이나 지급을 실행하지 않는다.

선택 도구: 로컬 `impact-plan`에 검토된 설정과 `git diff --name-status -z`의 전체 기록을 입력할 수 있다. `--complete`가 없거나 모르는 변경/전역 경로가 나타나면 전체 앱을 선택한다. 종료 2는 실패로 다루고 빈 결과로 치환하지 않는다. 설정/의존성 그래프 신뢰성과 실제 Git 비교 범위는 별도 검증이 필요하다.

선택 도구: 로컬 `ci-head-audit`는 신뢰된 현재 PR head와 검토된 필수 체크의 (정확한 이름, GitHub App ID), 실행 ID, 상태 및 결론을 비교한다. 수집 완전성은 호출자 선언이며 같은 체크의 여러 실행, 누락, 이전 SHA, 성공 외 상태는 병합 근거가 될 수 없다. 실제 체크아웃 SHA·필수 단계 실행·정확한 호스팅 체크의 현재성·최신 base 통합·브랜치 보호/규칙셋·독립 리뷰는 별도로 검증한다. 신뢰되지 않은 PR이 생성한 스냅샷이나 바이너리를 권한 있는 환경에서 실행하지 않는다. 합성 pass만으로 병합하지 않는다.

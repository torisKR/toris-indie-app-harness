# Toris Indie App Harness

**잘못된 앱이나 이전 빌드의 AAB·IPA를 제출하기 전에 찾아내는 로컬 우선 출시 검증 도구.**

**Catch a wrong-app or stale mobile release candidate before handoff.** Compare packaged identity with your reviewed release plan; optionally pin the SHA-256 recorded independently by a trusted final build.

[한국어 · English: 한 명령 AAB 체험 / one-command AAB quickstart](docs/QUICKSTART.md) (도구 설치 및 최초 빌드 시간 별도 / setup and first compilation time excluded)

## 먼저 실행해 보세요 / Start here

공식 AAPT2와 bundletool로 직접 만든 906바이트 메타데이터 전용 AAB를 같은 상태로 두고, 검토된 대상만 바꿔 검사합니다. 실제 Android SDK 설치, 키·스토어 계정, 업로드는 필요 없습니다. Rust/Cargo로 처음 빌드할 때에는 잠금 파일의 공개 의존성을 내려받을 수 있습니다.

| 같은 AAB / Same fixture | 결과 / Result |
| --- | --- |
| 기대 앱 ID `com.example.releasematrix` | Match · exit **0** |
| 틀린 앱 ID `com.example.wrongapp` | `APP_ID_MISMATCH` · exit **1** |

저장소를 내려받고 루트에서 실행하세요. Python 3.10+와 rustup(1.101.0 Rust/Cargo 툴체인)이 준비되어 있으면 계획 파일을 직접 작성할 필요가 없습니다. From a checkout with these tools ready:

```sh
python3 tools/release-matrix/scripts/quick_demo.py
```

Windows PowerShell:

```powershell
py -3 tools/release-matrix/scripts/quick_demo.py
```

[최초 준비·설치 / Setup and installation →](docs/QUICKSTART.md#run) · [내 최종 AAB와 해시 검사 / Verify your own final AAB →](docs/QUICKSTART.md#your-artifact)

지원되는 AAB/IPA의 로컬 식별 정보를 선언한 대상과 비교합니다. 신뢰하는 최종 빌드 단계에서 독립적으로 기록한 해시를 `expected_sha256`에 넣으면 실제 파일 해시도 일치해야 합니다. 서명·설치·스토어 심사·실제 업로더의 원격 대상·동시 제출 충돌·전체 패키지 유효성은 확인하지 않습니다. 정책 관련 스킬과 다른 출시 운영 CLI도 독립적으로 사용할 수 있습니다.

The same original, unsigned fixture matches one reviewed plan and fails the wrong-target plan. The demo pins the fixture independently; an own-artifact plan can optionally pin the trusted expected digest. No SDK setup or store credentials are required for this demo. This is not a signing, publishing, store approval, remote-routing or parallel-upload verifier.

> 초기 버전입니다. Linux 로컬 검증과 공개 hosted CI, macOS/Windows, native SDK 실행을 구분합니다. 실제 검증 기록을 [VERIFICATION.md](VERIFICATION.md)에서 확인하세요. 로컬 테스트만으로 실제 출시·정산·신고를 보장하지 않습니다.

## 원하는 작업부터 선택

| 시작점 | 결과 |
| --- | --- |
| 사업 시작 | 사업자·게임업·통신판매 조건 및 공식 출처 체크 |
| 재무·정산 | 원천 자료, gross/fee/refund/tax/payout의 구분, 수식 견적·손익 문서 |
| 앱 제작 | 앱별 manifest와 로컬 경로/선언 확인; 실행 결과로 오인하지 않음 |
| 모노레포 CI | 전체 Git 변경 기록과 선언된 경로로 영향 앱 계산; 미확인 경로·불완전 diff는 전체 선택 |
| PR 병합 준비 | 검토된 필수 체크의 정확한 head SHA·App ID·run ID 증거 비교; 모호·누락·실패 차단 |
| 출시 준비 | 실제 IPA와 지원 AAB의 주 앱 ID·버전·빌드·SHA-256 확인; 선택적 신뢰 해시 일치 확인; 미지원 인코딩 차단 |
| Play 앱 이전 | 배치·패키지별 접수·승인·완료·7개 사후 확인 기록 구분 |
| 스토어 알림 | 같은 스레드의 별개 통지와 같은 Apple 제출의 중복 이슈 통지 구분 |
| Play 수수료 | 지원 earnings CSV에서 구분값·부호 금액·환불/조정을 보존 |
| 게임 보상 QA | 보상형 광고의 콜백 순서·중복 지급·보상 누락 및 사전 지정한 시도의 보상 콜백 누락을 합성 기록으로 검증 |
| 심사 접근·신고 | 위치 제한 익명 채팅 앱의 실제 테스트 경로와 빌드 다이제스트·정규화된 증거 체크리스트; 실제 정책 승인과 구분 |
| 운영 | SOP·FAQ·출시 런북; 독립 리뷰, 승인대기와 미검증 표시 |

## 다른 도구 사용 예제

아래 예제는 각 도구별로 실행하세요. 실제 AAB의 한 명령 첫 실행은 [위 퀵스타트](docs/QUICKSTART.md)를 사용하세요.

Rust 1.101.0 및 잠금 파일 사용. 공개 의존성이 캐시되어 있지 않은 경우 신뢰할 수 있는 환경에서 cargo fetch --locked를 먼저 실행합니다.

```sh
cd tools/manifest-core
cargo run --locked -- plan --root examples/demo --manifest manifest.json
cd ../release-matrix
python3 examples/generate_demo.py --out demo-ok
cargo run --locked -- verify --plan demo-ok/release-plan.toml --dist demo-ok/dist --format json
python3 examples/generate_aab_demo.py --out aab-ok --scenario match
cargo run --locked -- verify --plan aab-ok/release-plan.toml --dist aab-ok/dist --format json
cd ../transfer-audit
cargo run --locked -- check examples/pending.json --json
# 위 예제는 실제로 exit 1(기록상 사후 확인 대기)을 반환합니다.
cd ../store-notice-audit
cargo run --locked -- summarize examples/notices.json --json
cd ../play-fee-audit
cargo run --locked -- summarize examples/02-known-fee-labels.csv --json
cd ../reward-guard
cargo run --locked -- check examples/01-reward-once.json --json
cd ../impact-plan
cargo run --locked -- plan --config examples/impact-config.json --changes examples/02-shared.z --complete --json
cd ../ci-head-audit
cargo run --locked -- check examples/01-all-pass.json --json
```

Play 앱 이전에서 verified는 로컬 기록 항목의 완결성입니다. 스토어 알림 도구는 사람이 정규화한 기록만 집계하며 실제 메일이나 Play Console을 조회하지 않습니다. fee-audit는 지원 CSV의 구조와 구분별 기록금액을 검토할 뿐 실제 수수료율, 지급액, 세금, 자격, 설치 코호트를 판단하지 않습니다. 미인식 비어 있지 않은 값은 검토 상태로 남기고 0으로 처리하지 않습니다. reward-guard는 합성 이벤트의 보상 콜백과 앱 자체 지급 작업을 별도로 확인합니다. 실제 SDK, SSV, 영수증, 잔고나 광고 수익은 검증하지 않습니다. impact-plan의 --complete는 검토된 설정 및 전체 변경 기록이라는 호출자 선언일 뿐 실제 Git 범위·의존성 그래프·CI 성공을 입증하지 않습니다. 불확실하면 전체 앱을 검사하고 invalid 입력은 CI 실패로 처리하세요.

ci-head-audit는 인증된 원본에서 정규화한 입력의 체크 이름·App ID·현재 SHA 및 완료 성공을 비교합니다. 스냅샷이 불완전하거나 동일 체크 실행이 둘 이상이면 차단합니다. 체크 레코드의 SHA와 실제 checkout/test는 별도 증거이며, 현재 base 통합·규칙셋·독립 리뷰·권한 및 실제 호스팅 상태를 검증한 뒤에만 병합할 수 있습니다. 합성 예제의 pass는 실제 검사 성공이 아닙니다.

### 심사 접근 증거 체크(위치 제한 익명 채팅)

저장소 루트에서 Python 3.9+로 실행합니다. 공개·수락형 DM이 모두 있는 위치 제한 익명 채팅 앱을 위한 좁은 합성 체크리스트이며, 로컬 검사만 합니다.

```sh
python3 skills/store-review-access/scripts/check_evidence.py skills/store-review-access/examples/01-complete-synthetic.json --json
python3 skills/store-review-access/scripts/check_evidence.py skills/store-review-access/examples/03-digest-mismatch.json --json
# 두 번째 예제는 9개 항목이 pass여도 아티팩트 해시 불일치로 종료 1
```

Windows에서 Python 실행 명령이 다르면 `py -3` 또는 `python`을 사용하세요. 종료 0은 로컬 기록 형식과 필수 항목/해시 일치만; 실제 신고·심사 승인·정책 준수 증명이 아닙니다. [시작 가이드](skills/store-review-access/SKILL.md)에서 9개 항목과 증거 수집 경계를 확인하세요.

### 보상형 광고: 같은 기록, 두 가지 기대 / Reward QA: same trace, two expectations

Rust 준비 후 `tools/reward-guard`에서 아래 세 명령을 실행하세요. 처음에는 공개 의존성 다운로드와 빌드 시간이 필요할 수 있습니다. / From `tools/reward-guard` after Rust setup (first dependency fetch/build may take longer):

```sh
cargo +1.101.0 build --locked --release
./target/release/reward-guard check examples/03-interleaved-no-reward.json --json
./target/release/reward-guard check examples/03-interleaved-no-reward.json --expect-reward a-dismissed --json
```

| 같은 합성 파일 / Same synthetic file | 예상 종료 / Expected exit |
| --- | --- |
| 보상 기대 미지정 / no explicit expectation | **0** — 종료만 관찰된 시도 허용 / dismissal without earning is allowed |
| 별도 QA 계획에서 `a-dismissed`의 보상을 기대 / QA expects reward for `a-dismissed` | **1** — `missing_expected_reward_callback` |

기대 시도 ID는 결과를 보기 전에 독립적으로 검토한 테스트 케이스에서 정하세요. 종료 콜백만으로 정상 보상을 추론하거나 시험 기록을 수정하지 않습니다. 지정하지 않은 시도에는 기존 규칙이 적용됩니다. 테스트 계정·광고 SDK·실광고·지급은 필요하지 않습니다. Windows 명령, 늦게 도착한 정상 보상, 기대 시도 미관측 및 입력 계약은 [Reward Guard guide](tools/reward-guard/GUIDE.md)를 확인하세요.

Choose the expected attempt token in an independently reviewed synthetic QA case, not from the trace result. Neither option changes the trace or proves actual reward eligibility, SDK behavior, credit, or full-session coverage. See the [Reward Guard guide](tools/reward-guard/GUIDE.md).

### 상세 도구 설명

- [manifest-core](tools/manifest-core/README.md)
- [release-matrix](tools/release-matrix/README.md) · [AAB 검사 가이드](tools/release-matrix/docs/AAB-IDENTITY.md)
- [play-transfer-audit](tools/transfer-audit/README.md)
- [store-notice-audit](tools/store-notice-audit/README.md)
- [play-fee-audit](tools/play-fee-audit/GUIDE.md)
- [reward-guard](tools/reward-guard/GUIDE.md)
- [impact-plan](tools/impact-plan/GUIDE.md)
- [ci-head-audit](tools/ci-head-audit/README.md) · [CI 원본 증거 정규화](tools/ci-head-audit/docs/evidence.md)
- [Play 이전 상세 가이드](tools/transfer-audit/GUIDE.md)
- [스토어 알림 상세 가이드](tools/store-notice-audit/GUIDE.md)
- [편집 가능한 합성 문서 7종](examples/document-fixtures/README.md)
- [한국 사업·재무 합성 예제](examples/business-finance/README.md)

## Agent Skills

- kr-indie-business-compliance
- indie-finance-docs
- play-account-and-transfer
- sop-builder
- launch-runbook
- solo-monorepo-production
- release-matrix
- [store-review-access](skills/store-review-access/SKILL.md) — 위치 제한 익명 채팅 앱의 리뷰어 접근·신고 증거. Python 3.9+ 로컬 체크리스트, 실제 심사·선언·서명·제출은 별도.

필요한 스킬의 SKILL.md와 자체 참고문서를 읽으세요. 게임 기획과 에셋은 직접 창작하거나 라이선스가 확인된 도구/소스를 연결하고, 기존 작품·캐릭터·음원은 복제하지 않습니다.

## 검증과 보안

[검증 기록](VERIFICATION.md) · [기여](CONTRIBUTING.md) · [보안](SECURITY.md). 실제 정부 신고, 계정 생성/이전, 스토어 출시, 결제·SNS 발송을 실행하지 않습니다. 공개 예제는 모두 가상입니다. 상점·메일·금융 원본/출력과 키는 공개 PR/CI/로그에 넣지 마세요.

## English

Korean-first, local-first tools for solo mobile and game developers: [start with the bilingual AAB walkthrough](docs/QUICKSTART.md), then explore scoped app manifests, offline asset identity evidence, local store-transfer attestations, normalized notice evidence, strict earnings CSV review, synthetic rewarded-ad lifecycle and grant audit, conservative affected-app planning from full Git name-status records, conservative PR-head check evidence audit, reusable business and operational skills, and a narrow local reviewer-access/reporting evidence checklist for location-gated anonymous chat. The prototype is not a store integration or legal, financial or security certification.

---
name: launch-runbook
description: Use when an indie app or game release needs a reproducible Android Google Play runbook, current CI and AAB identity evidence, testing and policy gates, or accurate release, review, publication and payout status.
---

# 앱/게임 출시 런북

핵심: **성공한 빌드가 의도한 앱·커밋·아티팩트의 제출/공개를 증명하지 않는다.** 출시 계획은 읽기 전용 조사와 증거 확인으로 시작한다. 의도하지 않은 비용 발생, 권한·서명 키·스토어/배포 변경 및 승인받지 않은 제출/게시를 금지한다. 공식 정책과 도구는 [공식 자료](references/official-sources.md)를 재확인한다.

## 1. 출시 계약을 먼저 확정

앱별로 다음 입력을 받거나 신뢰 가능한 프로젝트 자료에서 확인한다.

- 앱/게임 이름, Android 실제 package name, versionCode/versionName, 목적 트랙, 배포 국가와 공개 범위.
- 의도한 커밋 전체 SHA, 빌드 변형(flavor/build type), 소스 저장소/작업 경로, 허용된 워크플로와 빌드환경.
- 실제 AAB 경로, 예상 SHA-256(신뢰할 수 있는 해당 CI 아티팩트 기록), 서명 공개 인증서 지문, 실행 시각·run ID·attempt.
- 해당 플랫폼의 테스트·정책·심사·출시 권한, 개인/조직 계정 및 판매자 상태(해당 시).

모르면 UNKNOWN. 파일명, 파일 수정 시각, Git tag, Gradle 설정 텍스트, EAS 빌드 명칭만으로 실제 AAB의 신원을 단정하지 않는다.

## 2. 읽기 전용 빌드·아티팩트 증거

| 관찰 대상 | 일치할 기준 |
|---|---|
| 소스 | `git rev-parse HEAD` 전체 SHA, 의도한 릴리스 커밋, 변경이 있으면 추적 |
| CI | 정확한 repo/워크플로/attempt/run ID, head SHA, 완료시각 및 필수 test jobs 결과 |
| AAB | 실제 파일을 읽어 package/versionCode/versionName 확인, 릴리스 변형 및 구조·호환성 점검 |
| 바이트 | 실제 파일 SHA-256을 신뢰할 수 있는 동일 빌드의 아티팩트 다이제스트와 비교 |
| 서명 | AAB 서명 검증 및 예상 업로드 인증서와 대조; Play가 서명한 사용자 APK 인증서와 혼동 금지 |
| 테스트 | 실제 이 AAB 또는 증명 가능한 동일 소스/변형 결과 및 필수 스모크 테스트 |

예시(설치된 신뢰 가능한 도구와 실제 경로 필요):

```bash
git rev-parse HEAD
bundletool dump manifest --bundle=path/to/app-release.aab --module=base
jarsigner -verify path/to/app-release.aab
keytool -printcert -jarfile path/to/app-release.aab
sha256sum path/to/app-release.aab
```

macOS에서는 `shasum -a 256 <file>`, PowerShell에서는 `Get-FileHash -Algorithm SHA256 <file>`로 해시를 확인할 수 있다. 명령/도구 미설치·종료 코드 실패·출력 해석 불가·신뢰할 목표 지문 없음은 확인 완료가 아니다. JAR 검증에서 경고/서명되지 않은 항목·예상 인증서 불일치가 없는지 확인한다. 서명 성공만으로 특정 커밋에서 생성되었다고 증명할 수 없다. 민감한 경로나 키 자료는 공유하지 않는다.

이전 커밋 CI PASS, 실행 중/취소/skip, 다른 트랙/variant, 파일명이 같지만 바이트 변경, 실제 파일 없이 설정만 확인한 경우 모두 필수 게이트 미통과다. 현재 SHA에 대한 필요한 테스트 및 아티팩트 신원을 추가 확인한 후 재판정한다. 테스트 재실행이나 빌드는 권한 및 자원 범위 내에서만 수행한다.

## 3. 정책·승인 게이트와 제출 후

- 앱의 실제 데이터 처리에 맞는 개인정보 처리방침, Data safety, 필요한 계정 삭제 경로, 권한·광고·결제 정책, 연령/타깃/게임 등급, 현재 target API 요건 및 등록정보를 확인한다. 정책 문구와 실제 동작의 차이는 NO-GO.
- 신규 개인 계정 등 적용되는 비공개 테스트·기기 인증·프로덕션 접근은 앱별 증거를 확인한다([테스트 요건](https://support.google.com/googleplay/android-developer/answer/14151465?hl=en)). 날짜나 유형이 불명확하면 적용을 임의 면제하지 않는다.
- 유료/IAP라면 판매자 프로필·은행 검증·판매 국가 추가 정보 및 결제 테스트를 확인한다. 실제 지급/수익 발생은 별도 상태다.
- 제출 직전 승인된 파일과 실제 업로드 대상의 SHA-256, package/version/track, CI run·커밋을 다시 대조한다. 변경되었다면 승인이 그 새 파일에 적용되는지 재확인한다.
- 권한이 있는 사용자의 별도 제출/게시 승인과 범위가 확인된 후에만 실행한다. 심사 결과/게시/롤아웃/실제 공개 관찰은 별도 후속 확인이다. 이미 제출되었다면 실제 공개 버전과 목표 버전을 혼동하지 않는다.

## 4. 보고 양식

```text
대상: <app/package/versionCode/versionName/track/market>
소스: <expected SHA> / <actual SHA> / <CI run, attempt, time>
파일: <path / actual SHA256 / expected SHA256 / manifest / signing>
게이트 | 근거(시각/링크 또는 안전한 참조) | 상태 | 다음 행동
현재 커밋 CI/필수 테스트
실제 AAB 일치/서명/출처
앱별 테스트·프로덕션 접근
등록정보·정책·검증
판매자·은행 준비(해당 시)
제출 권한/승인
제출/심사/게시/공개(각각)
실제 지급(해당 시)
판정: GO_CANDIDATE / NO_GO / UNKNOWN
미실행: <무엇을 하지 않았는지>
```

상태를 `확인`/`미확인`/`실패`/`차단`/`승인대기`/`해당 없음`으로 분리한다. 필수 증거 누락·불일치·실패·승인 미확보 시 실제 출시 NO-GO. `GO_CANDIDATE`는 검토 준비 상태이지 제출/게시 승인이 아니다. 승인받은 단계 후에도 심사 완료, 공개 완료, 지급 완료를 실제 근거 없이는 쓰지 않는다.

**합성 사례:** orchard-release.aab, 목표 com.example.orchard/versionCode 17, 최신 커밋 new와 CI 통과 old가 다름, 파일명만 있음. 결론: 이전 커밋 CI 통과는 확인되나 현재 소스와 실제 AAB 일치 미검증으로 배포 보류. 현재 SHA 테스트, 실제 manifest, 서명 및 다이제스트, 제출 직전 재검증이 필요하다. 아직 제출·게시 안 함.

선택 도구: 설치된 로컬 `store-notice-audit`는 사람이 정규화한 비식별 알림을 개별 불변 ID와 정확한 제출 키로 묶어 제공한다. 이메일 원문·실제 콘솔을 자동 조회하지 않으므로 실제 공개 판정은 별도 근거가 필요하다.

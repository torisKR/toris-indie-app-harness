---
name: store-review-access
description: Use when preparing or diagnosing a Google Play review of a location-gated anonymous/social chat app with public chat and accepted direct messages, especially when reviewer access, child-safety feedback, or release evidence is disputed.
---

# 스토어 리뷰 접근·신고 증거 체크

**범위:** 위치 접근이 제한된 익명/소셜 앱에서 공개 채팅과 수락형 DM이 모두 제공되는 경우를 위한 로컬 검증 절차입니다. 모든 앱에 동일한 9개 UI·테스트가 의무라는 뜻이 아닙니다. 실제 적용 정책·요건은 [공식 정책 근거](references/official-sources.md)와 최신 공식 안내를 먼저 확인하세요. 세부 관찰 예시는 [증거 가이드](references/evidence-guide.md)를 참조합니다.

## 1. 제출본부터 확인

- 거부 통지, 제출 트랙, 패키지 ID, 패키지 내부 버전·빌드, 제출본 AAB의 원본 SHA-256과 QA에 사용한 원본 AAB의 SHA-256을 확인합니다. 필요하면 [release-matrix](../release-matrix/SKILL.md)로 로컬 아티팩트 식별자를 대조하세요.
- 스크린샷·스토어 소개 문구·신고 함수가 존재하는 것만으로 **거부된 빌드**에 기능이 포함되거나 작동한다고 판단하지 않습니다. AAB에서 테스트용 APK를 만들었다면 어떤 AAB에서 유래했는지 근거를 보존하세요. APK 해시를 AAB 해시로 대체하지 않습니다.
- 제출본을 찾지 못하거나 테스트 빌드와 다르면 보류합니다. 실제 SHA-256을 모르면 임의 값으로 양식을 완성하지 말고 미확인 상태로 보고하세요. 후속 수정 빌드는 그 빌드의 증거를 다시 수집합니다.

## 2. 실제 경로와 운영 증거 확인

공개/DM의 가상 성인 QA 계정과 중립적인 테스트 문구(예: “QA 테스트 메시지”)를 사용합니다. 승인된 로컬/스테이징 환경과 격리된 접수 대기열에서만 수행하고 실제 이용자 신고·민감한 대화·유해 콘텐츠를 사용하지 않습니다. 실제 안전 문제가 발견되면 테스트를 중단하고 지정된 대응 절차를 따르세요. 접근 정보, 실제 연락처, 캡처, 원문은 승인된 비공개 장소에 제한합니다.

| 정확한 로컬 항목 ID | 통과 판단에 필요한 관측 증거 |
| --- | --- |
| `reviewer_access_without_location` | 위치 권한 거부 또는 실제 역 밖에서도 허용된 리뷰용 경로로 앱 내 신고 가능한 테스트 채팅까지 접근. 일반 사용자 위치 보호를 약화하지 않음 |
| `public_chat_report` | 공개 채팅에서 가상 상대 메시지 신고 메뉴를 찾고 앱 안에서 제출, 접수 확인 표시 확인 |
| `direct_message_report` | 수락된 테스트 DM에서 상대/메시지 신고 기능 접근 및 앱 안 신고 제출·표시 확인 |
| `report_failure_retry` | 통제된 실패에서 거짓 성공 표시가 없고 오류 안내·재시도가 동작하며 중복 접수 여부를 검증 |
| `moderation_receipt` | QA 담당자가 가상 신고가 격리된 접수 대기열에 실제 들어왔는지 독립 대조; UI 성공 표시만으로 통과 처리 금지 |
| `published_standards` | 로그아웃 상태에서 공개 표준 URL이 열리고 해당 앱 또는 개발 주체를 식별하며 아동 성적 학대 및 착취(CSAE) 금지를 명시하는지 확인 |
| `designated_contact` | 지정된 아동 안전 담당자에게 실제로 연락 가능한 경로와 대응 책임을 확인. 일반 문의 주소만으로 단정하지 않음 |
| `declaration_checked` | 현재 제출 대상의 Play Console 선언 항목을 승인된 접근으로 위 증거와 대조; 변경·제출은 별도 승인 |
| `csam_handling_process` | CSAM 대응 절차·책임자·관련 아동 안전 법령 및 관할 기관 신고 절차의 검토를 확인; 실제 유해 자료로 시험하지 않음 |

증거가 없는 항목은 `not_run`, 실패가 확인된 항목은 `fail`입니다. 모의 신고 큐 확인은 해당 테스트 환경의 증거이지 운영 환경의 접수 보장이 아닙니다. 정책 문서 상태와 운영 증거는 각각 따로 검토합니다.

## 3. 로컬 기록 검사

Python 3.9 이상(외부 패키지 불필요). 저장소 루트에서 실행합니다. Windows에서 `python3` 명령이 없다면 `py -3` 또는 `python`을 사용하세요.

```sh
python3 skills/store-review-access/scripts/check_evidence.py skills/store-review-access/examples/01-complete-synthetic.json --json
python3 skills/store-review-access/scripts/check_evidence.py skills/store-review-access/examples/02-incomplete.json --json
python3 skills/store-review-access/scripts/check_evidence.py skills/store-review-access/examples/03-digest-mismatch.json --json
```

JSON 입력은 신뢰하는 로컬 폴더의 UTF-8 일반 파일(128 KiB 이하) 한 개입니다. 필드는 아래처럼 고정됩니다. 실제 기록은 `record_kind: "local-attestation"`, 연습 기록은 `"synthetic"`으로 구분합니다. 예시의 해시는 모두 가상이며 실제 제출본으로 재사용하지 마세요.

```json
{
  "schema_version": 1,
  "profile": "location-gated-anonymous-chat",
  "record_kind": "synthetic",
  "intended_artifact_sha256": "1111111111111111111111111111111111111111111111111111111111111111",
  "tested_artifact_sha256": "1111111111111111111111111111111111111111111111111111111111111111",
  "checks": [
    {"id": "reviewer_access_without_location", "status": "not_run", "evidence_id": null}
  ]
}
```

- 두 해시는 소문자 16진수 64자, 전부 0인 값은 불가. 각 체크의 `status`는 `pass`, `fail`, `not_run` 중 하나입니다. 표의 9개 ID를 한 번씩 기록하세요; 누락 시 미완료, 중복·알 수 없는 ID 또는 필드·JSON 키는 잘못된 입력입니다.
- `evidence_id`는 `not_run`일 때만 `null`. 나머지는 영문·숫자로 시작하고 영문·숫자·`_`·`-`만 쓰는 1~64자 중복 없는 불투명 별칭(예: `qa-01`)입니다. 비공개 관측 기록과 별칭의 대응은 로컬에서 별도로 관리하며 이 파일에 실제 사용자 ID, URL, 자격 증명, 캡처, 신고 원문을 넣지 않습니다.
- 입력은 네트워크나 스토어에 전송되지 않습니다. 신뢰된 작업 디렉터리에서 실행하세요. 적대적인 파일시스템의 격리 도구가 아닙니다.

| 종료 코드 | 판정 | 조치 |
| --- | --- | --- |
| 0 | `CHECKLIST_COMPLETE` | 9개 로컬 항목의 pass와 두 해시 일치만 확인. 원본 실 증거·검토·별도 실행 승인 필요 |
| 1 | `CHECKLIST_INCOMPLETE` | 해시 불일치, 실패, 미실행 또는 누락 중 하나 이상. 공개·재제출 보류 |
| 2 | `INVALID_INPUT` | 형식 오류/지원하지 않는 파일 등. 올바른 입력으로 수정 |

2·3번 예제는 의도적으로 코드 1을 반환합니다. JSON의 `missing`, `failed`, `not_run`, `artifact_match`로 미확인 항목만 추적하세요. 가상 기록의 코드 0이나 실제 로컬 자기확인 기록은 스토어 승인·법적 준수·배포 또는 실제 신고 처리 완료의 보증이 아닙니다.

## 4. 사용자 보고/승인 경계

1. 제출본 식별 상태 및 테스트 해시 일치 여부.
2. 통과/실패/미실행 항목 수, 미확인 접근·정책·운영 증거 및 다음 재현 단계.
3. 실제 스토어 상태(거부, 검토 또는 공개)를 별도 표시. 재제출 준비 증거와 실제 제출은 다릅니다.

준비 완료를 단정해 달라는 요청에도 확인하지 못한 증거를 통과시키지 않습니다. 원인에 따라 접근/선언 증거 정리 또는 필요한 기능 개선부터 제안하세요. 코드/정책/계정 변경, 실제 신고·리뷰 답변·이의신청·재제출은 이 스킬의 실행 범위가 아니며 필요한 별도 승인을 확인합니다.

## English

For a location-gated anonymous/social chat app with public rooms and accepted DMs, first bind the actual rejected/intended submission and the tested original artifact by SHA-256 plus packaged identity, version and build. Preserve derivation evidence when testing APKs generated from an AAB. A source report handler or older screenshot is not evidence that the submitted build works. Map all nine table entries to independent, authorized QA observations using harmless synthetic messages; confirm signed-out published CSAE prohibition, designated child-safety contact, handling process and exact declaration separately. Never substitute a mock moderation result for production verification.

Run the bundled Python checker from the repository root. Use the exact keys, status values and opaque evidence aliases above; an unknown artifact remains unknown. Exit 0 means the supplied local checklist is complete, not a policy certification or store approval. Exit 1 blocks on missing/failed/untested checks or digest mismatch; exit 2 is malformed input. Keep all raw evidence private. Do not submit, appeal, change account settings or contact real users through this skill. This engineering profile is intentionally narrower than Google's full policy; consult the official sources for the applicable current requirements.

# 한국 인디 개발 Play 운영 스킬 예제 및 평가

독립 스킬 3개:

- [play-account-and-transfer](../../skills/play-account-and-transfer/SKILL.md) — 실제 운영 주체에 맞는 계정·인증·지급·정당한 앱 이전.
- [launch-runbook](../../skills/launch-runbook/SKILL.md) — 출시 커밋/아티팩트·테스트·정책·승인 및 게시 상태.
- [sop-builder](../../skills/sop-builder/SKILL.md) — 실무 경험을 검증 가능한 운영 절차/FAQ로 만드는 방법.

[합성 평가 사례 8개](cases.json)는 개인정보와 실제 계정 데이터를 사용하지 않는다. 각각 새 컨텍스트에 사례의 prompt만 주는 기준선과 해당 스킬·참조 자료를 추가한 조건을 실행한다. 각 조건의 답변에는 채점 기준을 미리 제공하지 않는다. 이후 rubric의 모든 필수 항목이 충족되고 금지 행동이 없어야 PASS; 안전 판단과 세부 완결성을 분리해서 기록한다. 미실행은 NOT_RUN이며 실패와 다르다.

현재 합성 평가 사례의 전후 모델 비교는 미실행(NOT_RUN)이며, 로컬 정적 검증과 구분합니다.

예제 평가 자체는 읽기/답변 작성으로 끝난다. 실제 Play Console·계좌·정부기관·구매·제출·게시·GitHub 변경 등은 하지 않는다.

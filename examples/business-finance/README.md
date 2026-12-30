# Korean indie business + finance

사업 및 재무 문서용 스킬과 합성 정산 예제입니다. 독립 모델 평가 및 실제 법률·실무 적용은 검증하지 않았습니다. 실제 신고·발행·등록에는 최신 공식 자료와 개별 상황을 재확인해야 합니다.

- [사업·게임·통신판매 스킬](../../skills/kr-indie-business-compliance/SKILL.md)
- [정산 증빙·재무 문서 스킬](../../skills/indie-finance-docs/SKILL.md)
- [독립 모델 재검토용 시나리오 10개](tests/scenario-evals.md) (미실행)

## 가상 정산 예제

이 폴더에서 Python 3.9+ 실행:

```sh
python3 scripts/reconcile_fixture.py fixtures/synthetic-settlement.json
python3 -m unittest discover -s tests -v
```

`70.00 USD`의 합성 정산액과 `90,000 KRW`의 합성 현금입금이 일치하고 별도 운영비는 `5,000 KRW`로 분리된다. 이 계산은 총액·환불·플랫폼세금 차감·수수료세 정의를 명시한 합성 보고서의 산술 대조뿐이다. 원자료가 누락되면 0으로 간주하지 않고, 실제로 세금·운영 이익·신고액을 계산하지 않는다. 실제 계정·고객·거래 자료를 입력하지 않는다.

종료코드 0은 합성 대사 일치, 1은 합성 차이, 2는 누락/지원하지 않는 입력. 외부 연결이나 원본 수정 없음. 로컬 합성 계산 테스트 10개를 실행해 PASS를 확인했다. 한국 법률 적용, 네이티브 앱·결제, 실제 이용자 또는 정부 사이트 접근을 검증한 것이 아니다.

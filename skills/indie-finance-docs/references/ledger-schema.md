# 소형 개발사업 재무 문서의 논리 스키마

정산 검토 예시이며 법정 회계기준/신고 서식은 아니다. 원자료는 권한이 있는 별도 보관소에 두고 가상의 내부 키로 참조한다. 금액은 십진수 문자열 또는 정확한 정수 minor unit으로 기록한다. 동일 통화·기간 및 금액의 정의가 확인되어야 합계·공제할 수 있다.

## 판매·정산

| 필드 | 설명 |
|---|---|
| report_period, source_ref, observed_at | 보고 기간·증빙 내부 참조·확인 시각 |
| transaction_at, refund_at, settled_at | 거래 발생·환불·정산 날짜, 별도 |
| sales_channel, revenue_type, customer_region | 결제 유형 및 지역 |
| seller_role, counterparty_role | 계약에 따라 확인된 역할 또는 null |
| report_currency | ISO 4217 통화 |
| gross_customer_charge, gross_basis | 총 결제액, tax_included/tax_excluded/unknown |
| refunds, refund_basis | 환불 규모 및 총액과 동일한 기준 확인 |
| customer_tax_reported | 거래세 보고 금액·환불 반영 여부 |
| customer_tax_deducted_by_platform | 실제 정산 차감 고객세, 보고된 전체 거래세와 다를 수 있음 |
| tax_collecting_party, tax_remitting_party | 거래세 징수 및 납부 주체 |
| platform_fee, fee_basis, fee_tax_charged | 마켓 수수료, 수수료세 포함 여부·별도 세금. 이중 차감 금지 |
| income_withholding | 소득 원천세, 고객 거래세와 구분 |
| signed_settlement_adjustment | 부호 있는 조정, 원자료의 기간·원인 보존 |
| reported_settlement_due, calculated_settlement_due | 보고 정산금과 확인된 항목의 계산 정산금 |
| settlement_residual | 보고값 - 계산값, 불명확 시 null |

`0`은 확인된 0, `null`은 미확인. 예제 환불·수수료·세금은 양수 규모, 조정액은 부호 있는 값이다. 총액 기준, 실제 차감 여부 및 수수료 정의를 확인하기 전 공제하지 않는다. 예제 산식을 모든 업체에 적용하지 않는다.

## 은행 입금

| 필드 | 설명 |
|---|---|
| settlement_ref, bank_evidence_ref | 대사용 가상/내부 연결 키 |
| bank_received_at, bank_currency, actual_bank_credit | 은행 입금일·통화·실금액 |
| payout_currency, payout_amount | 지급 정산통화와 금액(미지급 제외) |
| fx_rate, fx_source, fx_timestamp | 정산 실제 환율 근거, 신고용 기준환율과 구분 |
| bank_fee, bank_fee_currency | 은행 증빙 실제 비용 |
| expected_bank_credit, bank_residual | 산술 예상값 및 실제 - 예상 차이 |
| reconciliation_status | matched/unmatched/unknown |

다수 지급이 합쳐지거나 보류/이월이 발생하면 매칭 근거와 지급 범위를 확인한다. 발생/정산/입금 중 어떤 날이 세무귀속 기준인지 이 스키마는 판단하지 않는다.

## 별도 비용·증빙

일자, 비용 분류, 공급자 가상 키, 거래 금액/통화, 세금 포함 여부, 증빙 참조, 사업관련성, 개인 지출 구분, 환불·상계·결제 여부를 기록한다. 마켓 수수료 원장과 교차 참조로 비용을 중복계상하지 않는다. 비용 인정·매입세액 공제·최종 세액은 별도 전문가 확인 사항이다.

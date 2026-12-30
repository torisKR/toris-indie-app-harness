# Play Fee Audit — 빠른 시작 / Quick start

## 이 도구가 하는 일 / What this tool does

Google Play **월별 earnings(수익) CSV**에서 수수료 설명과 거래 유형, 상품, 그룹, 국가, 통화가 다른 기록을 분리해 집계하는 로컬·읽기 전용 CLI입니다. 새 수수료 설명이나 조정·환불 행을 기존 자동화가 조용히 누락하는 일을 발견하도록 설계했습니다.

This local, read-only CLI summarizes selected fields of a Google Play **monthly earnings CSV** so reporting scripts can notice new fee labels or transaction types rather than dropping signed fee, refund or adjustment rows. It does not contact a Play Console account or server.

> Earnings CSV 전용입니다. 예상 판매량(estimated sales), 인보이스 기반 결제(invoice billing), 정산 명세서, 세무 신고 자료를 그대로 입력하지 마세요. 수수료율, 적용 자격, 설치 코호트, 세금·환율, 실제 지급액을 판정하지 않습니다.
>
> Earnings CSV only—not estimated sales, invoice billing, a payout statement or a tax filing. This is **not** an eligibility, install-cohort, fee-rate, tax, conversion or payout calculator.

Google의 공개 문서에는 2026년 10월부터 `APPS_GAMES_PROGRAM`, `APPS_GAMES_PROGRAM_NEW_INSTALL` 설명 값이 추가된다고 안내되어 있습니다. 한국 적용 예정일은 2026년 12월 31일로 안내되었지만, 이 도구에서 토큰을 인식하는 것은 실제 적용 또는 자격 보장이 아닙니다. / Google's public documentation describes these two additional labels from October 2026. The Korea rollout is listed for December 31, 2026; recognizing a label does not establish actual rollout or account eligibility.

Sources (checked 2026-12-29): [Google Play monthly report formats](https://support.google.com/googleplay/android-developer/answer/6135870?hl=en), [Google Play service fee schedule](https://support.google.com/googleplay/android-developer/answer/16954621?hl=en), [policy boundaries / 정책 범위](POLICY.md).

## 1. 빌드 및 실행 / Build and run

저장소의 `tools/play-fee-audit` 디렉터리에서 실행합니다. Rust 1.101.0 및 잠금 파일을 기준으로 합니다. 필요한 의존성 캐시가 없으면 신뢰할 수 있는 개발 환경에서 먼저 `cargo fetch --locked`를 실행하세요.

Run from the repository's `tools/play-fee-audit` crate directory. Use the Rust 1.101.0 verification setup and lockfile. If dependencies are not cached, fetch them once in a trusted environment with `cargo fetch --locked`. Running the built audit CLI does not use network access.

```sh
cargo build --locked --offline
```

macOS / Linux:

```sh
./target/debug/play-fee-audit summarize examples/01-reordered-extra.csv
./target/debug/play-fee-audit summarize examples/02-known-fee-labels.csv --json
./target/debug/play-fee-audit summarize examples/03-review-unknown.csv --json
echo $?
```

Windows PowerShell (same intended interface; native verification is separate):

```powershell
.\target\debug\play-fee-audit.exe summarize examples/01-reordered-extra.csv
.\target\debug\play-fee-audit.exe summarize examples/02-known-fee-labels.csv --json
.\target\debug\play-fee-audit.exe summarize examples/03-review-unknown.csv --json
$LASTEXITCODE
```

`--json`을 생략하면 사람이 읽는 요약을 표시합니다. 자동화에는 JSON과 종료 코드를 함께 확인하세요. / Omit `--json` for a human-readable summary. In automation, check both the JSON and exit code.

| Exit | 의미 / Meaning | 권장 행동 / Next step |
| --- | --- | --- |
| 0 | 입력을 정상 집계했고 검토 표시 행이 없음. / Valid report; no review rows. | 실제 수수료·지급액 검증은 별도입니다. / Verify actual fees and payout separately. |
| 1 | 정상 집계했지만 검토 필요 행이 있음. 전체 결과를 출력함. / Valid report with review rows; full aggregates returned. | 새 토큰이나 그룹-자격 표시 불일치를 공식 자료와 대조하세요. / Inspect flagged groups before downstream reporting. |
| 2 | 입력·형식·열·값·크기·읽기 오류. 부분 결과는 stdout에 출력하지 않음. / Input, CLI, format, limit or file-read error; no partial result on stdout. | 원본을 보존하고 작업 복사본을 검토 후 재실행하세요. / Preserve the original, inspect a working copy and rerun. |

종료 코드 1을 0으로 바꾸거나 미인식 수수료 행을 0원으로 대체하지 마세요. 종료 코드 2의 부분 결과에 의존하지 마세요. / Do not suppress exit 1 or replace unrecognized fees with zero; do not rely on a partial result after exit 2.

## 2. 로컬 입력 / Local input

필수 열은 순서를 바꿀 수 있지만 이름이 정확히 일치하고 한 번씩 있어야 합니다. 추가 열은 집계에서 무시하며 CSV 자체의 구문과 행의 열 개수는 유효해야 합니다.

The nine required headers are case-sensitive, appearing exactly once each. Columns may be reordered. Extra columns are ignored, but CSV structure (including row width and quoting) must still be valid.

| Required column | Meaning / 입력 규칙 |
| --- | --- |
| `Package ID` | 점으로 구분한 ASCII 패키지 구문. 최소 2개 구간이며 각 구간은 영문자로 시작, 최대 255 bytes. / Dotted ASCII package syntax, at least two segments each starting with a letter; max 255 bytes. |
| `Buyer Country` | ASCII 대문자 2자 / Two uppercase ASCII letters (syntax, not a country registry check). |
| `Product Type` | `Subscription`, `One-time product`, `Paid app` 인식. / These recognized labels; other well-formed types are retained and flagged. |
| `Group ID` | 빈칸 또는 숫자 문자열 1–32자; 앞의 0 보존. / Empty or 1–32 digits; leading zeros preserved. |
| `First USD 1M Eligible` | `Yes`, `No`, 빈칸만 허용. 그룹 없이 Yes/No이면 검토 표시. / Blank means unknown, not no; explicit Yes/No without a group is flagged. |
| `Transaction Type` | 기록에 적힌 거래 유형, 아래 설명 참고. / Reported transaction type, see below. |
| `Fee Description` | 빈칸 또는 대문자 ASCII·숫자·밑줄 1–64자. / Blank or 1–64 uppercase ASCII letters, digits or underscores. |
| `Merchant Currency` | ASCII 대문자 3자 / Three uppercase ASCII letters (syntax only). |
| `Amount (Merchant Currency)` | 기록된 부호 포함 십진 금액 / Signed decimal as reported, up to 18 integral and 6 fractional digits. |

- 유형 라벨은 최대 64 ASCII 영문자·숫자·공백·하이픈·밑줄로 이루어집니다. 앞뒤 공백과 연속 공백은 허용하지 않습니다. / Type labels are at most 64 ASCII letters, digits, spaces, hyphens or underscores, without leading, trailing or consecutive spaces.
- 인식되는 거래 유형: `Charge`, `Google fee`, `Tax`, `Charge refund`, `Google fee refund`, `Charge rebill`, `Tax rebill`, `Google fee rebill`, `Adjustment`. 다른 유효한 이름은 금액과 함께 유지하고 검토 표시합니다. / Other well-formed transaction names are retained, not silently dropped.
- 인식되는 Fee Description: `SUBSCRIPTIONS`, `NEW_INSTALL`, `EXTERNAL_WEB_LINK`, `APPS_GAMES_PROGRAM`, `APPS_GAMES_PROGRAM_NEW_INSTALL`, `MEDIA_PARTNERSHIPS` (마지막은 공개 인보이스 문서에 나온 토큰으로, 이 CLI가 인보이스 구조를 지원한다는 뜻은 아닙니다). / Recognized tokens only; the last token is also seen in public invoice documentation, not a claim of invoice CSV support or eligibility.
- Fee Description 빈칸은 `null`입니다. `Google fee`, `Google fee refund`, `Google fee rebill`의 빈칸만 `blank_fee_description_rows`로 계산합니다. 빈칸만으로 오류 또는 검토 필요 처리하지 않습니다. / A blank is missing/optional, not zero fee. Count these blanks only on the three exact fee transaction types; a blank alone does not flag a review.
- 쉼표·줄바꿈을 포함한 CSV 값은 큰따옴표로 감싸고 큰따옴표 자체는 두 번 써야 합니다. LF/CRLF, UTF-8 BOM 유무를 지원합니다. 빈 행, 중복 열, 행의 열 수 불일치는 오류입니다. / Properly CSV-quote commas, line breaks and double quotes. LF/CRLF and optional UTF-8 BOM are supported; blank records, duplicate headers and inconsistent row widths are invalid.
- 직접 지정한 일반 로컬 파일이어야 합니다. 최대 1 MiB (1,048,576 bytes), 데이터 10,000행, 128개 열, 디코딩된 필드당 4,096 bytes. 직접 심볼릭 링크나 일반 파일이 아닌 입력은 거부합니다. / Supply a regular local file within these limits; direct symlinks and non-regular files are rejected.
- 입력 경로와 파일은 읽는 동안 안정적인 상태여야 합니다. 이 도구는 파일 시스템 격리/샌드박스 또는 경로 교체 공격 방지 기능이 아닙니다. 신뢰하는 로컬 위치에서 일반 복사본을 사용하고 다른 프로세스가 동시에 수정하거나 교체하지 않도록 하세요. / Use a stable regular file in a trusted local location. This is not a filesystem sandbox or a guarantee against concurrent changes or path-replacement races.

### UTF-16 → UTF-8 변환 / Converting UTF-16

UTF-16인 원본은 보존하고 **새 파일**로 변환하세요. 아래 Python 3 예시는 UTF-16 BOM이 있는 파일용입니다. 대상 파일이 이미 존재하면 배타적 생성(`x`) 모드가 실패하여 덮어쓰지 않습니다. BOM 없는 UTF-16은 실제 바이트 순서를 확인한 후 `utf-16-le` 또는 `utf-16-be`를 명시하세요. 임의로 추정하지 마세요.

If a report is UTF-16, preserve the original and convert to a **new** UTF-8 file. The Python 3 example expects a UTF-16 BOM. Exclusive creation (`x`) refuses an existing destination. For UTF-16 without a BOM, confirm the actual byte order and explicitly use `utf-16-le` or `utf-16-be` rather than guessing.

```sh
python3 -c "from pathlib import Path; import sys; src,dst=map(Path,sys.argv[1:]); data=src.read_bytes().decode('utf-16'); f=dst.open('x',encoding='utf-8',newline=''); f.write(data); f.close()" "earnings-original.csv" "earnings-audit-utf8.csv"
```

Windows에서는 설치 환경에 따라 `py -3` 또는 `python`을 사용하세요. 변환 파일도 도구의 크기 제한을 충족해야 합니다. 큰 원본을 잘라서 일부 결과만 얻었다면 전체 보고서에 대한 결과로 주장하지 마세요. / Use the installed Python 3 launcher on Windows. The converted file must fit CLI limits. Never present truncated input as a complete audit.

## 3. JSON 결과 / Understanding the JSON

아래 그룹은 가상 데이터입니다. / This group is synthetic.

```json
{
  "package": "com.example.game",
  "buyer_country": "KR",
  "product_type": "Paid app",
  "group_id": "00042",
  "first_usd_1m_eligible": "no",
  "transaction_type": "Google fee",
  "fee_description": "APPS_GAMES_PROGRAM_NEW_INSTALL",
  "merchant_currency": "KRW",
  "row_count": 2,
  "amount": "-175.750000",
  "review_required": false
}
```

- `row_count`는 실제 입력 레코드 수입니다. 동일한 행도 개별 행으로 계산합니다: 이 도구는 신뢰할 만한 고유 행 키가 없는 CSV에서 자동 중복 제거하지 않습니다. / Identical rows count separately. Do not concatenate overlapping files and assume deduplication.
- 앱, 구매자 국가, 상품 유형, 그룹 ID, 보고서 자격 표시, 거래 유형, Fee Description, 정산 통화 8개 항목이 모두 같을 때만 묶습니다. 출력 그룹은 결정적인 순서로 정렬됩니다. / All eight dimensions must match to aggregate; results are deterministically ordered.
- 금액은 입력에 적힌 부호 그대로 소수점 6자리 **문자열**로 정확히 합산합니다. 양수/음수 부호를 거래명이 결정하지 않습니다. 반올림, 쉼표 제거, 과학 표기, 환율 변환을 하지 않습니다. / Exact decimal-string aggregation without rounding, changing signs by type, accepting grouping separators/scientific notation, or converting currencies.
- 수수료, 환불, 세금, 조정은 별개 거래 유형으로 집계되고 서로 다른 통화나 유형에 걸친 순매출·이익 총계는 계산하지 않습니다. / Charge, fee, refund, tax and adjustment remain separate; no cross-type or cross-currency net revenue is calculated.
- `review_row_count`는 하나 이상의 검토 조건에 해당하는 실제 행을 한 번씩 셉니다. `review_required`는 해당 그룹의 표시입니다. 새로운 유효 토큰의 금액도 유지됩니다. / Count each review row once despite multiple reasons; the corresponding groups retain their signed values.
- `limitations`의 `not_evaluated`는 평가 대상이 아니라는 뜻입니다. 코드 0 또는 알려진 Fee Description이 해당 거래의 실제 요율, 자격, 지급액, 정책 준수, 설치 코호트나 세금을 증명하는 것은 아닙니다. / Exit 0 and recognized tokens do not establish any of these actual outcomes.

## 4. 가상 예제 / Synthetic walkthrough

예제의 앱, 숫자 그룹 ID, 금액은 모두 가상입니다. 소수 단위 KRW 등은 파서의 정확한 산술을 시험하기 위한 값이지 실제 원화 단위나 수수료 부호 규칙을 나타내지 않습니다. / All examples are invented. Fractional KRW values exercise decimal arithmetic; they do not describe actual KRW currency conventions, fee signs or a publisher's reported amounts.

| Input | Exit | 예상 결과 / Expected result |
| --- | ---: | --- |
| [01-reordered-extra.csv](examples/01-reordered-extra.csv) | 0 | 재정렬한 열과 추가 설명 열의 쉼표/따옴표/줄바꿈을 파싱. 동일 수수료 2건의 합계 `-200.250000` KRW; refund/adjustment/USD separate. 7 rows, 3 blank fee labels, 0 review rows. |
| [02-known-fee-labels.csv](examples/02-known-fee-labels.csv) | 0 | 새 토큰 2개 분리, 그룹/유형/통화 유지. 8 rows, 0 review; new-install program fee group `-175.750000` KRW. |
| [03-review-unknown.csv](examples/03-review-unknown.csv) | 1 | 새 토큰 및 유형과 빈 그룹의 명시 Yes/No를 검토 표시. 5 rows, 4 review, 1 blank fee label; `FUTURE_TAG` retained. |
| [04-malformed.csv](examples/04-malformed.csv) | 2 | 유효 행 다음 잘못된 금액 `1e2`를 배치. No stdout; no partial summary. |
| [05-header-only.csv](examples/05-header-only.csv) | 0 | 구조상 유효한 빈 입력. Zero data rows/groups, not proof of report completeness. |

[예제 매니페스트 / Example manifest](examples/expected-exits.json) 및 같은 디렉터리의 예상 JSON을 참고하세요. 실제 실행 결과와 수동 산정한 예상값을 비교하는 스크립트는 다음과 같습니다. / The fixture checker compares real CLI output with the hand-enumerated expected JSON and exit codes.

```sh
python3 verify_examples.py ./target/debug/play-fee-audit
```

## 5. 운영 데이터 보호 / Protect production data

- 가상 파일만 Git이나 공개 PR에 포함하세요. 원본 CSV에는 주문 번호, 구매자 정보, 앱/그룹 식별자, 금융 기록 등이 있을 수 있습니다. / Commit only synthetic files; real reports can contain sensitive order, buyer, app/group and financial fields.
- 승인된 본인 로컬 환경에서 보고서를 읽고, 공유 저장소 밖에서 복사본과 결과를 관리하세요. 원본·변환본·집계 JSON/stdout·오류 로그를 공개 이슈, CI, 채팅으로 붙여넣지 마세요. 문제가 있으면 별도 가상 데이터로 재현하세요. / Keep real inputs and derived results in an authorized local workspace outside shared repositories. For bug reports reproduce with unrelated synthetic records.
- 추가 열은 출력하지 않지만 집계 결과에는 앱/그룹 식별자와 금액이 남습니다. 익명화 도구가 아닙니다. / Ignored columns are omitted, but aggregates still carry identifiers and amounts. This is not an anonymizer.
- 신뢰할 수 없는 CSV는 스프레드시트가 수식이나 링크를 해석하지 않도록 로컬 비실행 텍스트/CSV 도구로 확인하세요. / Inspect untrusted CSVs with a non-executing local text/CSV viewer; spreadsheets may interpret formula-like cells.
- CLI가 원본을 직접 변경하거나 출력 파일을 생성하지 않습니다. 명시적으로 stdout을 리디렉션할 때는 새 로컬 파일명을 선택하고 기존 파일을 덮어쓰지 마세요. / The CLI writes no result files by itself. If redirecting stdout, choose a fresh local destination and avoid overwriting originals.

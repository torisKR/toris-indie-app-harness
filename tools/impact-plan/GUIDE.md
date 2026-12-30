# Impact Plan | 안전한 변경 영향 선택

모노레포 안에서 Expo, Flutter, Godot 앱을 따로 빌드한다면 모든 앱을 매번 빌드하는 대신 **어떤 앱을 먼저 검사할지** 계획할 수 있습니다. 영향이 불명확한 경우는 일부 앱을 조용히 건너뛰지 않고, 선언된 앱 전체를 선택합니다.

이 도구는 Git에 기록된 변경 파일과 사람이 검토한 경로 목록을 비교하는 읽기 전용 로컬 CLI입니다. 실제 의존성 그래프, 앱 빌드나 테스트 성공 여부, Git 커밋의 진위, 변경 목록의 완전성, 스토어 배포 가능 여부는 검증하지 않습니다. 유료 서비스나 계정은 필요 없습니다.

## 1. 1분 체험

이 가이드와 예제는 모두 가상의 앱이며 실제 앱 소스나 계정을 포함하지 않습니다. 빌드된 `impact-plan` 바이너리를 사용합니다. 아직 바이너리가 없으면 이 도구의 Rust 크레이트에서 아래와 같이 실행할 수 있습니다(잠금 파일을 사용하고, 오프라인 실행 전 필요한 공개 의존성을 신뢰할 수 있는 환경에서 확보하세요).

```sh
cargo build --release --locked
# 크레이트 루트에서 실행(예제는 examples/ 안에 있음)
./target/release/impact-plan plan --config examples/impact-config.json \
  --changes examples/03-rename.z --complete --json
```

예상 출력(JSON 한 줄):

```json
{"schema_version":1,"scope":"declared-path-impact-only","executed":false,"complete_asserted":true,"change_records":1,"selected_apps":["habit-flutter","puzzle-godot"],"fallback_reasons":[]}
```

파일 하나가 Flutter 앱에서 Godot 앱으로 이동했습니다. 이동 전후 경로를 모두 검사하므로 두 앱을 선택합니다. `--json`을 생략하면 아래와 같은 사람용 계획이 출력됩니다.

```text
Declared-path impact only; no build or deployment executed.
Complete diff asserted: true; change records: 1
Selected apps: habit-flutter, puzzle-godot
Fallback reasons: (none)
Completeness and dependency declarations are caller-supplied, not verified.
```

`--complete`를 생략하면 변경 목록이 일부일 수 있으므로 선언된 앱 세 개를 모두 선택합니다.

### 예제 파일은 왜 .z일까요?

예제의 `.z` 파일은 Git의 `--name-status -z` 형식을 그대로 나타내는 **NUL(0x00) 구분 바이트 파일**입니다. 압축 파일이 아닙니다. 줄바꿈, 탭, 쉘 문자열로 바꾸지 마세요. 다음은 확인용 표기입니다(실제 예제의 NUL을 그림처럼 표시):

```text
R100␀apps/flutter/habit/assets/card.json␀games/godot/puzzle/assets/card.json␀
```

`R100`은 100점 유사도의 이름 변경 기록입니다. 복사본도 원본·목적지 모두 평가합니다. UTF-8 한글과 공백을 포함한 파일명도 경로 분리 기준으로 오인하지 않습니다.

## 2. 내 앱 목록 등록하기

기본 구성: [가상 앱 설정](examples/impact-config.json).

| 앱 ID | 루트 | 추가 감시 경로 |
|---|---|---|
| habit-flutter | `apps/flutter/habit` | `shared/design-tokens` |
| puzzle-godot | `games/godot/puzzle` | `shared/game-assets`, `packages/localization` |
| tasks-expo | `apps/expo/tasks` | `shared/design-tokens`, `packages/localization` |

`global_paths`에는 공유 잠금 파일(`pnpm-lock.yaml`), 공통 CI(`ci`, `.github/workflows`), 이 도구의 설정 파일(`impact-config.json`)처럼 누락 시 전체 확인이 필요한 영향을 넣습니다. 프로젝트 설정과 함께 실제로 사용 중인 공통 의존성·생성 스크립트·빌드 도구·설정 변경 경로를 검토해 추가하세요. CI에서는 아래 예시처럼 보호된 base 리비전에 설정을 두고 감시 경로에 포함하세요.

- `schema_version`: 숫자 1.
- `apps`: 1~1,000개. 각 앱에 고유한 `id`, `root`, `watch` 배열이 필요합니다. 추가 감시가 없다면 `"watch": []`로 명시합니다.
- `id`: 소문자 ASCII 영문자로 시작하고 영문자/숫자로 끝나는 1~64자 슬러그(중간에 하이픈 사용 가능).
- `root`, `watch`, `global_paths`: 글로브가 아닌 저장소 기준 상대 경로. 슬래시 구분, 설정 경로에는 ASCII 영문자·숫자·점·밑줄·하이픈만 사용하며 `.`, `..`, 빈 구간, 후행 점, Windows 예약 이름, 드라이브·절대경로를 허용하지 않습니다.
- 앱 루트들은 ASCII 대소문자 무시 기준으로 겹치면 안 됩니다. 감시 경로끼리 겹치거나 앱 루트와 겹치는 것은 여러 앱에 영향이 미칠 수 있는 정상적인 설정입니다. 각 감시 배열 안의 중복은 오류입니다.
- 변경 경로가 설정 경로와 같거나 하위/상위에 있을 때 해당 앱을 함께 선택합니다. 단순 문자열 접두사를 쓰지 않습니다. 예를 들어 `apps/expo/tasks2`는 `apps/expo/tasks`의 하위가 아닙니다.
- 경로를 열거나 이름을 명령어로 실행하지 않습니다. 선언에 없는 의존성을 분석하거나 심볼릭 링크/서브모듈 내부의 실제 내용을 검사하지 않습니다. 예를 들어 Godot 앱이 Expo 앱 루트 안의 파일에 의존하지만 이를 watch에 등록하지 않았다면, 파일이 Expo 루트에 이미 분류되기 때문에 Godot 앱의 누락을 도구가 알아낼 수 없습니다.

### 판단 흐름

1. 설정과 변경 목록의 형식이 유효하지 않으면 종료 코드 2.
2. 모든 변경 경로(이름 변경/복사는 두 경로)를 평가.
3. `global_path`(전역 경로 변경) 또는 `unknown_path`(어떤 선언에도 해당하지 않는 변경), `incomplete_diff`(완전성 미확인)가 하나라도 있으면 **선언된 모든 앱**을 선택.
4. 나머지는 루트/추가 감시 경로와 일치하는 앱들의 합집합만 선택. 같은 앱은 한 번만 표시.

이때 이유는 중복 없이 정렬되며 동시에 여러 이유가 나올 수 있습니다. 정상 계획은 종료 코드 0, 잘못된 입력·인자·출력은 2입니다. **종료 코드 0은 빌드 성공이나 안전한 배포를 의미하지 않습니다.**

## 3. 결과 읽기

| 항목 | 의미 |
|---|---|
| `scope` | 고정 값 `declared-path-impact-only` |
| `executed` | 항상 `false`: 빌드·배포 미실행 |
| `complete_asserted` | 호출자가 `--complete`를 넣었는지 여부. 실제 완전성의 증명 아님. |
| `change_records` | 변경 기록 수(이름 변경의 두 경로는 1개 기록) |
| `selected_apps` | 현재 선언 기준 대상 앱 ID(정렬된 목록) |
| `fallback_reasons` | 전역·미분류 경로·완전성 미확인에 따른 전체 선택의 이유 |

예제별 호출 시 `--complete`를 붙이되, 표에 ‘미지정’으로 표시된 경우만 생략합니다. `--json`을 붙이면 출력 JSON을 읽을 수 있습니다.

| 파일 | 완전성 선언 | 선택 결과 | 이유 / 종료 코드 |
|---|---|---|---|
| `01-direct.z` | 지정 | Flutter | 한글·공백이 포함된 자체 경로, 0 |
| `02-shared.z` | 지정 | Flutter + Expo | 공통 디자인 토큰, 0 |
| `03-rename.z` | 지정 | Flutter + Godot | 이동 전후 경로, 0 |
| `04-copy.z` | 지정 | Godot + Expo | 복사 전후 경로, 0 |
| `05-global.z` | 지정 | 전부 | `global_path`, 0 |
| `06-unknown.z` | 지정 | 전부 | `unknown_path`, 0 |
| `07-empty.z` | 지정 | 없음 | 검토된 빈 변경 목록, 0 |
| `08-ancestor.z` | 지정 | Godot | 상위 경로 변경, 0 |
| `09-prefix-boundary.z` | 지정 | 전부 | 비슷한 이름이지만 다른 경로: `unknown_path`, 0 |
| `10-global-and-unknown.z` | 미지정 | 전부 | 세 이유 모두, 0 |
| `01-direct.z` | 미지정 | 전부 | `incomplete_diff`, 0 |
| `07-empty.z` | 미지정 | 전부 | `incomplete_diff`, 0 |
| `13-truncated-rename.z` | 지정 | 유효 결과 없음 | 이동 후 경로 누락, 2 |
| `14-unmerged.z` | 지정 | 유효 결과 없음 | 지원하지 않는 미병합 상태, 2 |
| `15-missing-final-nul.z` | 지정 | 유효 결과 없음 | 마지막 NUL 누락, 2 |

예제 실행 검증:

```sh
python3 examples/verify_examples.py ./target/release/impact-plan
```

각 시나리오의 예상 구조와 종료 코드, 반복 실행 결과, 입력 파일 비변경 여부를 검증합니다. 기대값은 [expected.json](examples/expected.json)에 있습니다.

## 4. Git에서 완전한 비교 목록을 만드는 방법

GitHub의 워크플로 경로 필터와 PR 변경 파일 API에는 비교 파일 수 등에 한계가 있습니다(2026-12-30 검토 기준 3,000개; 수치는 변경될 수 있으니 [공식 근거](docs/evidence.md)를 확인하세요). 필터된 이벤트 목록, 페이지 일부만 가져온 API 응답, 실패한 `git diff`, 얕은(shallow) 체크아웃, 사용자가 편집한 목록을 완전한 입력처럼 넘기지 마세요. **`--complete`는 파일을 검사했다는 의미만이 아니라 호출자가 대상 리비전과 전체 비교 목록, 감시 정책의 적절성을 확인했다는 표시입니다.** CLI 자체는 그 전제를 증명하지 못합니다.

다음은 일반 PR 비교용 **로컬 계획 생성 예시**입니다. 빌드나 배포, 원격 작업, 실제 CI 상태 확인은 하지 않습니다. Git 및 POSIX 셸을 사용하는 환경을 대상으로 합니다.

실행 전:

- 신뢰할 수 있는 실행 환경에서 보호된 base와 정확한 PR head의 **전체 커밋 SHA**를 지정하세요. shallow 체크아웃이 없어야 하고 두 커밋 및 필요한 Git 객체가 있어야 합니다. 신뢰할 수 없는 PR의 작업 환경이나 객체, Git 설정, 스크립트를 그대로 실행하지 마세요.
- `IMPACT_PLAN`은 신뢰할 수 있는 빌드에서 얻은 바이너리의 절대 경로입니다. PR이 수정한 바이너리나 실행 스크립트·경로 감시 설정은 사용하지 마세요. 예시의 설정은 보호된 base 리비전의 `ci/impact-config.json`에서 읽습니다.
- 전체 영향 정책과 실제 선언 목록을 검토했고 조건이 안정적일 때만 신뢰된 호출자가 `TRUSTED_GRAPH_REVIEW=stable`을 지정합니다. PR 입력·필드로 이 플래그를 제어하지 않습니다. 감시 설정·빌드 그래프 변경 또는 로컬 증거 부족 시 지정하지 않습니다. 아래의 추가 변경 가드는 알려진 일부 정책 경로에 대한 보수적 확인이며, 모든 그래프 변경을 감지하는 도구는 아닙니다.

```sh
#!/bin/sh
set -eu

: "${BASE_REV:?Set trusted protected-base full commit SHA}"
: "${HEAD_REV:?Set exact head full commit SHA}"
: "${IMPACT_PLAN:?Set trusted absolute path to impact-plan}"
case "$IMPACT_PLAN" in
  /*) ;;
  *) printf '%s\n' 'impact-plan path must be absolute.' >&2; exit 2 ;;
esac

root=$(git rev-parse --show-toplevel)
test "$(git -C "$root" rev-parse --is-shallow-repository)" = false || {
  printf '%s\n' 'Shallow checkout: cannot assert complete diff.' >&2
  exit 2
}
base=$(git --no-replace-objects -C "$root" rev-parse --verify --end-of-options "${BASE_REV}^{commit}")
head=$(git --no-replace-objects -C "$root" rev-parse --verify --end-of-options "${HEAD_REV}^{commit}")
test "$base" = "$BASE_REV" && test "$head" = "$HEAD_REV" || {
  printf '%s\n' 'Use exact full commit SHAs.' >&2
  exit 2
}

mb=$(git --no-replace-objects -C "$root" merge-base --all "$base" "$head")
# Newline means more than one merge base. Do not guess which to compare.
case "$mb" in
  ''|*'
'*) printf '%s\n' 'Missing or ambiguous merge base.' >&2; exit 2 ;;
esac
test "$(git --no-replace-objects -C "$root" rev-parse --verify --end-of-options "${mb}^{commit}")" = "$mb"

tmp=$(mktemp -d)
trap 'rm -f "$tmp/config.json" "$tmp/changes.z" "$tmp/plan.json"; rmdir "$tmp"' 0

# Trusted base configuration, never the PR's version.
git --no-replace-objects -C "$root" show "$base:ci/impact-config.json" > "$tmp/config.json"

# Capture all change records from the unique merge base to the exact head.
# No pathspec, filter, combined diff, external diff driver or textconv.
git --no-replace-objects -C "$root" diff \
  --name-status -z --find-renames --no-relative --ignore-submodules=none \
  --no-ext-diff --no-textconv "$mb" "$head" -- > "$tmp/changes.z"

# Guard checks use explicit policy paths; these do NOT generate the input diff.
# Missing/changed evidence never permits selective planning.
if [ "${TRUSTED_GRAPH_REVIEW:-}" = stable ] &&
   git --no-replace-objects -C "$root" diff --quiet --no-relative \
     --no-ext-diff --no-textconv --ignore-submodules=none \
     "$mb" "$head" -- ci/ .github/workflows/ pnpm-lock.yaml &&
   git --no-replace-objects -C "$root" diff --quiet --no-relative \
     --no-ext-diff --no-textconv --ignore-submodules=none \
     "$mb" "$base" -- ci/ .github/workflows/ pnpm-lock.yaml; then
  # The trusted caller asserts completeness; the tool does not prove it.
  "$IMPACT_PLAN" plan --config "$tmp/config.json" --changes "$tmp/changes.z" \
    --complete --json > "$tmp/plan.json"
else
  # Default: all apps in the trusted declared inventory.
  "$IMPACT_PLAN" plan --config "$tmp/config.json" --changes "$tmp/changes.z" \
    --json > "$tmp/plan.json"
fi

# Only reached if every required command succeeded.
cat "$tmp/plan.json"
```

이 예제는 PR의 merge-base → head 비교입니다. 실제 검사 대상이 별도의 병합 커밋이라면 그 검사 기준에 맞는 리비전을 따로 검토하세요. 출력이 현재 CI 실행과 일치하는지 독립적으로 확인해야 합니다. Git 객체가 부족하거나 diff 수집이 실패하면 스크립트가 실패합니다. 빈 파일로 대체하거나 오류를 감추지 마세요.

위 셸 예제 자체도 가상 Git 저장소에서 검증할 수 있습니다(Git, POSIX 셸, Python 3 필요, 외부 연결 없음):

```sh
python3 examples/verify_git_guide.py ./target/release/impact-plan
```

검토된 부분 선택, 기본 전체 선택, 빈 비교, PR의 설정 변경, base의 정책 변경, 복수 merge base, 누락된 설정·커밋 객체, 축약/비정확 SHA, shallow 체크아웃을 검증합니다.

### CI 연결 시 꼭 지킬 것

- 선택은 **빌드 계획의 참고 자료**로만 사용합니다. 새 앱 추가, 앱 ID/그래프/감시 경로 변경, 보호된 설정 부족/검토 미완료는 전체 검증 또는 명시적 실패와 검토로 처리하세요. 설정에 없는 신규 앱은 기존 선언의 ‘전부’에 자동으로 포함되지 않습니다. 실제 최신 앱 목록까지 검증된 별도 전체 테스트 흐름이 필요합니다.
- [GitHub Actions의 매트릭스 제한](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstrategymatrix)은 검토일 기준 256 jobs로, 이 도구에서 선언 가능한 최대 앱 1,000개와 다릅니다. 제한을 넘는 대상은 누락하지 말고 분할하거나 전체 확인을 실패 처리하세요.
- `selected_apps: []`은 유효한 빈 변경 목록일 수 있지만 **요구되는 CI 체크 자체를 생략할 근거가 아닙니다.** always-run 검증 게이트에서 증거와 계획 유효성을 확인하고, 빈 목록 처리 경로를 명시하세요. 빈 목록을 임의의 성공 빌드로 표시하지 않습니다.
- 도구나 Git 오류(종료 코드 2 또는 기타 비정상 종료), 잘못된 JSON, 누락된 산출물은 CI 실패 또는 신뢰된 전체 앱 검증으로 처리하세요. 성공한 결과 전까지 downstream job에 매트릭스로 전달하지 마세요. `|| true`, 실패한 명령 출력 캐싱, 실패가 가려지는 파이프는 피하세요.
- 앱 ID는 신뢰된 매트릭스/앱 목록과 대조하고 값으로만 전달하세요. `eval`, PR 문자열을 셸 명령에 직접 삽입, 권한 있는 `pull_request_target` 실행에서 신뢰하지 않는 head 체크아웃/실행은 사용하지 마세요.
- 이 도구는 네트워크에 접속하거나 서명·SDK·CI·스토어를 호출하지 않습니다. CI에서 따로 실행하는 빌드/테스트가 필요한 실제 증거입니다. Git 작업 자체는 도구 범위 밖입니다.

## 5. 제한과 문제 해결

입력은 일반 파일이어야 하며 직접 심볼릭 링크는 허용하지 않습니다(파일시스템 샌드박스나 모든 경로 별칭을 보증하는 것은 아님). 안정적이고 신뢰할 수 있는 체크아웃에서 사용하세요. 설정은 최대 1 MiB, 변경 목록은 최대 4 MiB, 최대 10,000개 변경 기록과 20,000개 경로 필드까지 지원합니다. 선언 경로와 변경 경로는 최대 4,096바이트와 128구간, 전체 루트·감시·전역 선언 경로는 10,000개까지입니다. 앱별 감시 경로와 전역 경로는 각각 128개까지입니다.

Git의 A/D/M/T, 0~100점 점수가 있는 R/C 및 M의 점수 형식을 처리합니다. U/X/B 등 지원하지 않는 상태, 잘못되거나 잘린 레코드, UTF-8이 아닌 경로, 제어문자·역슬래시·드라이브·절대경로·빈/점 구간 등은 실패합니다. 이런 경우 입력을 조용히 삭제하거나 필터링하지 말고 별도 전체 검증을 실행하거나 CI를 실패시키세요. `--complete`를 생략해도 형식 오류를 통과시키지는 않습니다. 선언된 앱 ID가 출력되므로 민감한 앱 이름이라면 결과의 외부 공유를 피하세요.

[근거와 운영 경계](docs/evidence.md)에 현재 공식 정책과 Git 캡처 검증 사례가 정리되어 있습니다.

공식 참고 자료:

- [Git diff: name-status, NUL 구분, 이름 변경과 복사 상태](https://git-scm.com/docs/git-diff)
- [Git merge-base: 공통 조상과 복수 merge base](https://git-scm.com/docs/git-merge-base)
- [GitHub Actions 경로 필터와 Git diff 비교 제한](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#git-diff-comparisons)

---

## English quick start

Impact Plan is an offline, read-only, conservative monorepo planner for **declared** app roots and watches. It never executes Git, tests, builds, CI, uploads or deployments. The examples contain three fictional apps and real NUL-delimited name-status record shapes.

```sh
cargo build --release --locked
./target/release/impact-plan plan --config examples/impact-config.json \
  --changes examples/03-rename.z --complete --json
python3 examples/verify_examples.py ./target/release/impact-plan
```

Use an already-reviewed trusted base configuration and an exact, complete Git diff between the intended revisions. A separate trusted caller may assert `--complete` only after validating its evidence. A missing assertion, global path change, or unclassified path selects **all declared** apps. Renames and copies include both paths; scope is component-based, case-insensitive for ASCII, and checks ancestors in either direction. Exit 0 is a valid plan, not a passed build. Exit 2 is invalid or unsupported input/usage/I/O; stop CI or run a separate full trusted verification path, never treat it as an empty matrix. Empty valid complete diffs select no apps, but required CI gates must still run. Changes to the reviewed app inventory or dependency declarations require full verification/review, including any new apps absent from the old inventory. Do not run untrusted PR code in a privileged workflow or use PR-derived configurations as the only required test gate.

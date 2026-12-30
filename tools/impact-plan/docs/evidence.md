# 근거와 운영 경계 / Evidence & boundaries

검토일: 2026-12-30 KST. 이 문서는 Git 변경 파일 증거만 이용하는 `impact-plan` 설계의 근거이며, 실제 CI 실행·배포 승인 증명은 아닙니다.

## 왜 별도 영향 범위 계산인가?

- GitHub Actions 자체 경로 필터는 워크플로우 시작 여부를 결정합니다. 현재 영문 공식 [Workflow syntax — Git diff comparisons](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#git-diff-comparisons) 및 [Triggering a workflow](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run#git-diff-comparisons) 설명은 3,000개 초과 변경에서 대상 파일이 반환된 최초 3,000개 밖에 있으면 해당 필터가 워크플로우를 시작하지 않을 수 있다고 명시합니다. 1,000개 초과 커밋의 push나 diff 생성 시간 초과 때는 항상 실행합니다. 이 수치는 변경될 수 있으므로 운영 시 공식 문서를 확인하세요.
- [List pull requests files](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files) REST 목록 자체에도 3,000개 최대치가 있습니다. 모든 페이지를 받았거나 응답이 비었다는 사실만으로 전체 Git diff라고 간주하지 않습니다.
- [Required status check troubleshooting](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks)에서는 경로 필터로 생략된 워크플로우의 체크가 대기 상태에 남을 수 있음을 설명합니다. 따라서 필수 CI는 변경 파일 수에 의존하는 시작 필터로 생략하지 않고, 항상 시작된 상위 체크에서 계획 및 필요한 테스트 결과를 검증하는 방향이 안전합니다. 계획이 성공했다는 이유만으로 병합하거나 배포하지 않습니다.
- 기존 브랜치 push와 PR의 비교 기준은 다릅니다. PR은 base/head의 공통 조상에서 head까지, 기존 브랜치 push는 해당 이벤트의 이전/이후 커밋을 직접 비교합니다. 새 브랜치, 삭제, force-push, merge queue 등을 동일한 하나의 임의 비교 범위로 처리하지 않습니다.

## 신뢰할 수 있는 전체 변경 목록

[Git diff](https://git-scm.com/docs/git-diff)에서 `--name-status -z`는 이름과 변경 상태를 NUL(`\0`) 경계로 전달합니다. 일반 A/D/M/T는 한 경로, R/C는 점수와 원래·새 경로, M은 선택적 점수를 갖습니다. R/C 점수는 유사도이고 M 점수는 재작성 비유사도입니다. 합법적 Git 파일명이라도 이 도구의 지원 제한(예: 제어문자, 비 UTF-8, 비정규 경로) 밖이면 **불완전/실패 처리**하며, 무시하지 않습니다. 합쳐진 merge diff(`-c`, `--cc`)는 일부 변경만 표현하고 단일 부모 형식과 다릅니다. 사용하지 않습니다.

- PR에서는 이벤트의 정확한 base/head OID를 확보하고 full history에서 [git merge-base --all](https://git-scm.com/docs/git-merge-base) 결과가 유일한지 검사하세요. 다수 merge base에서는 임의 하나를 고르지 않습니다. [git rev-parse --is-shallow-repository](https://git-scm.com/docs/git-rev-parse)로 shallow 여부도 확인하고 [actions/checkout](https://github.com/actions/checkout)의 `fetch-depth: 0` 등으로 필요한 이력을 확보하세요. base/head가 실제로 커밋이고 정확한 이벤트 SHA인지 확인합니다. 모르는 비교 기준이나 누락된 객체, 실패한 명령 결과는 전체 검증 또는 중단으로 처리합니다.
- 전체 저장소 루트에서 정확한 두 커밋을 비교할 때 다음 캡처 명령 형태를 권장합니다. `from_oid`와 `to_oid`는 이미 위 조건을 통과한 검증된 커밋 OID여야 합니다. 명령의 성공 후에만 결과 파일을 사용합니다. 이 코드는 캡처 형태만 보여주며 OID 검증이나 CI workflow 전체 예제가 아닙니다.

```sh
git -C "$repo_root" diff --no-relative --ignore-submodules=none \
  --no-ext-diff --no-textconv --no-renames --name-status -z \
  "$from_oid" "$to_oid" -- > "$changes"
```

- 경로를 지정하거나 줄 수 제한, 파일명 grep, `--diff-filter`, API 목록 등으로 사전 필터링하지 않습니다. 캡처 명령 실패를 `|| true`로 숨기거나 기존 빈 파일을 재사용하지 않습니다. 새 임시 파일을 사용하고 성공 시에만 `--complete`를 전달합니다. 명시적 `--no-renames`는 이동을 D+A로 표현하며 두 경로 모두 유지합니다. R/C 탐지가 활성화된 캡처도 해당 양쪽 경로를 보수적으로 계산할 수 있습니다.
- Gitlink는 하위 모듈 커밋 변경 하나만 나타낼 수 있습니다. 내부 파일은 자동 분석하지 않습니다. `--ignore-submodules=none`으로 설정에 따른 누락을 막고, 사용하는 서브모듈/경로 상위 전체를 watch 또는 global에 선언합니다.

## 신뢰 경계와 필수 운영 판단

| 함정 | 보수적 설계와 운영 |
|---|---|
| 설정에 없는 공유 패키지·빌드 스크립트 | 미인식 경로면 전체 선택. 이미 다른 app의 root/watch에 포함되지만 누락한 의존성은 검출할 수 없음. 각 app의 직접·간접 공유 입력을 검토하고 불명확할 때 해당 경로를 global로 선언. |
| 영향 설정, planner, CI 설정, lockfile 변경 | 신뢰된 설정의 global에 이러한 경로를 포함. PR에서 설정 또는 도구를 바꾸는 경우 full trusted inventory 테스트와 별도 검토. 변경된 설정의 `selected_apps`만 믿으면 삭제된 app 자체를 누락시킬 수 있음. |
| 변경 목록의 근거 부족, truncated diff, 잘못된 merge base | `--complete` 없는 유효 입력은 전체 선택. 누락 여부를 도구가 판정할 수 없으므로 캡처 출처와 CI용 비교 범위를 호출자가 검증. 지원 외 형식, 한도 초과·입력 읽기 오류·파싱 오류(2)는 전체 검증 또는 CI 실패. |
| Git의 경로와 호스트 파일시스템의 다른 정규화 | 문자 비교는 ASCII 대소문자와 슬래시 성분 단위. Unicode/정규화 별칭이나 symlink를 따라가지 않으며 실제 파일이나 import graph를 확인하지 않음. portable 선언과 검토된 경로를 사용. |
| 빈 선택 또는 너무 많은 앱 | `--complete`를 검증한 빈 변경 목록만 의미 있음. 빈 matrix 생성/skip으로 무조건 성공하지 않도록 항상 실행되는 상위 체크에서 빈 계획을 검증. [Actions matrix 제한](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstrategymatrix)은 현재 256 jobs이며 도구의 app 상한과 별개. 많은 앱은 모든 대상을 유지한 채 분할하거나 검증을 중단. |
| PR의 변경된 코드/출력 | 신뢰된 planner 및 검토된 inventory를 사용하고 최소 `permissions: contents: read`, 불필요한 토큰/secret 없는 테스트. [GitHub Secure use](https://docs.github.com/en/actions/reference/security/secure-use#mitigating-the-risks-of-untrusted-code-checkout): 권한 있는 `pull_request_target` 또는 `workflow_run`에서 신뢰되지 않는 PR 코드를 checkout·실행하지 않음. 경로, commit ref, app ID를 shell 소스에 삽입하지 않고 검증된 인자·데이터로 전달. |

## 확인한 로컬 증거와 검증 사례

Linux Git 2.56.1의 독립적인 임시 합성 저장소(원격 없음)에서 다음을 실제 확인했습니다. 두 커밋의 diff는 D, M(한글 공백 파일), C100(원본→새 경로), A, R100(원래→이동 경로)을 NUL로 분리했습니다. `--no-renames`를 사용하면 이동이 D+A로 나타났습니다. Gitlink 포인터 변경에서 `diff.ignoreSubmodules=all`을 설정하자 빈 diff가 되었고 `--ignore-submodules=none` 추가 시 `M\0vendor/shared\0`가 출력됐습니다. 이는 Git 캡처 동작 검증이며 impact-plan 실행 결과는 별도 테스트 기록에서 확인해야 합니다.

필요한 합성 회귀 입력/기댓값:

- app A와 B의 양방향 이름 변경 및 복사(C100/R100): 양쪽 선택. R/C 대상 경로 누락 혹은 점수 범위 초과: 2. D+A의 이동도 양쪽 선택.
- `apps/a`와 `apps/ab`의 경계, `APPS/A/file` 대소문자, `apps` 상위 변경 및 `vendor/shared` gitlink 상위 경로: 슬래시 성분과 상하위 일치, 의존 app 합집합.
- shared watch를 두 app이 공유: 둘 다. global 변경 및 unknown 경로: 전체. 둘 모두 있으면 두 이유 모두. `--complete`가 없으면 전체 + incomplete 이유.
- 3,001개 이상의 실제 Git 변경 기록 안의 마지막 app 변경을 선택. 명세의 10,000 레코드/20,000 경로/4 MiB 경계 초과는 2. 알려지지 않은 상태, 잘린 NUL, 유효하지 않은 UTF-8, 직접 symlink, 중복 키, 객체 대신 배열도 2.
- 빈 입력+검증된 `--complete`: 빈 목록, 일반 입력과 동일하게 결정적. 빈 입력+완전성 미주장: 전체. 파서 오류 이후 빈 목록을 성공으로 간주하지 않음.

The plan is an offline, conservative calculation over declared roots/watches and caller-supplied Git evidence; it is not a proof of a dependency graph, diff completeness, test execution, or permission to merge. A failed or uncertain capture must not turn into a successful empty build matrix.

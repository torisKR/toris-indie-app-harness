# Google Play child-safety and reviewer access / 공식 근거

Checked / 확인일: **2026-12-30 (KST)**. This is a limited engineering reference, not legal advice or a statement that an app complies. Recheck the live policy and the exact review notice before use. / 이 자료는 제한된 엔지니어링 참고 자료이며 법률 자문 또는 앱의 정책 준수 확인서가 아니다. 실제 적용 전 최신 공식 정책과 해당 심사 통지를 다시 확인한다.

| Source / 공식 자료 | What it establishes / 확인 범위 |
| --- | --- |
| [P1 — Google Play: Child Endangerment](https://support.google.com/googleplay/android-developer/answer/9878809?hl=en) | The operative child-safety requirements; 적용 대상 앱, 공개 표준, 의견 제출 경로, 대응·법률 준수 및 담당자. |
| [P2 — Child Safety Standards FAQ](https://support.google.com/googleplay/android-developer/answer/14747720?hl=en) | Scope, age-gating, standards URL, choice of feedback method and responsible individual; 적용 범위·연령 제한·공개 문서·신고 경로·담당자 해설. |
| [P3 — Prepare your app for review](https://support.google.com/googleplay/android-developer/answer/9859455?hl=en) | App content declarations and restrictions on access, including authentication and location; 앱 콘텐츠 선언 및 로그인·위치 제한에 대한 심사 접근 정보. |
| [P4 — Requirements for providing sign in details for review](https://support.google.com/googleplay/android-developer/answer/15748846?hl=en) | Stable and location-independent reviewer access details; 검토자가 기능에 접근할 수 있도록 지속적으로 유효한 안내 및 인증 정보 제공. |

## 한국어 요약

- **적용**: 익명 또는 랜덤 채팅 앱과 소셜·데이트 분류 앱이 아동 안전 표준의 대상이다. 성인 전용 설정이나 연령 제한만으로 면제되지 않는다. 이 도구는 그중 위치 제한과 공개 채팅, 수락된 1:1 채팅이 모두 있는 앱의 내부 점검만 다룬다. (P1, P2)
- **공개 표준**: 아동 성적 학대·착취(CSAE)를 명시적으로 금지하고 Play 등록정보상의 앱 또는 개발자 이름을 표시한, 누구나 접근 가능한 웹 문서를 운영한다. 해당 URL은 콘솔 선언에도 연결한다. (P1, P2)
- **앱 내 제출**: 앱을 벗어나지 않고 우려 사항을 전달할 수 있는 기능이 필요하다. 구체적인 메뉴 형태나 기술은 하나로 정해져 있지 않다. 이메일·채팅·양식 등의 방법을 선택할 수 있으나 실제 접근·제출 가능성을 확인한다. 콘솔에서 실제 기능의 존재를 진실하게 인증한다. (P1, P2)
- **대응·담당자**: 아동 성적 학대 자료(CSAM)를 인지한 경우 공표한 규정과 관련 법에 따라 조치하는 절차, 확인된 CSAM의 NCMEC 또는 해당 지역 관할 기관 신고 절차 및 이에 관한 콘솔 자기 인증이 요구된다. 실제 연락 가능하고 조치 권한을 가진 담당자를 지정하며, 지역별 의무는 전문가와 확인한다. (P1, P2)
- **심사 접근**: 제한 기능을 검토자가 실제로 확인할 수 있도록 필요한 안내와 접근 정보를 제공한다. 안내는 위치에 의존하지 않고 재사용 가능해야 하며, 실제 콘솔에는 필요한 접근 정보를 영어로 제공한다. 일반 사용자의 보호 기능이나 위치 제한을 풀라는 뜻은 아니다. (P3, P4)

## English summary

- The child-safety standards cover anonymous and random chat as well as the Social and Dating categories, even for age-gated or adult-only services. This skill targets one narrower profile with location restrictions and both public conversations and accepted DMs. (P1, P2)
- A public, working page must name the listed app or developer and prohibit child sexual abuse and exploitation (CSAE). Associate the page with the declaration. The actual feedback channel must be accessible within the app and be honestly certified; Google does not prescribe one particular user interface. (P1, P2)
- Developers must maintain a responsible contact, an appropriate response when they learn of child sexual abuse material (CSAM), and a process to report confirmed CSAM to NCMEC or the appropriate regional authority. Applicable laws and the required self-certifications remain the operator's responsibility. (P1, P2)
- Reviewers need usable access to restricted functions. Supply the required details in English, keep them reusable and valid independently of the reviewer's location. Do not weaken the product's protections to create review access. (P3, P4)

The local profile is not a comprehensive Google Play checklist, an exemption, legal certification, or approval mechanism. Other obligations (including platform policies, user-generated content, privacy, age and regional rules) must be assessed separately. / 이 프로필을 Google Play 전체 정책, 예외, 법적 인증 또는 심사 승인으로 해석하지 않는다. 다른 정책 및 국내외 법적 의무는 별도 확인한다.

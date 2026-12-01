---
name: ai3d-t1-ci-r9
description: "과제 1 · 개념설계 물량 및 배치안 비교 / 계장: 계기·I/O·JB·계장케이블·Tray의 개략 물량. 해당 과제의 승인 범위·규칙·공종 보강 모델·독립 검증·개발 인계 전용 기술."
---

# 지정 프로파일: T1-CI | 과제 1 · 개념설계 물량 및 배치안 비교 / 계장
개정 R9-G6, 스키마 AI3D-HANDOFF-1.1. 물량 산출 · 계기·I/O·JB·계장케이블·Tray의 개략 물량. 검토용 개정본. 실제 대상 Agent 동작과 공학 검증은 별도 실증한다. 우선 T1-EL 대표 실증.
- 기준 원본 Seed: 03_3D_Digital_Twin_Final.html
- 범위 규칙: Seed의 CoreData는 raw(기기92, Line562, Node88, Valve418, Ref82)와 PR/Plot Plan 수정 prelude snapshot(기기91, Line562, Node88, Valve418, Ref104)이다. Excel은 수정 반영 prelude이며 라우팅 후의 실제 모델/물량/실물 대수가 아니다. 원도 판독 후보와 수정된 승인 입력을 구분하고 개략 견적 및 동일 범위 배치 비교에 필요한 해당 공종의 항목군·모델 범위를 승인받는다.
- 분석·Rule 후보: 03 VALVES 418행은 합성 포함 밸브 후보이며 전체 Instrument Index가 아님. 검수 P&ID의 Tag/Item Type 및 설치 대상→승인 신호/I/O 규칙→JB 배정/예비/위치→현장–JB–제어반 경로. 현장 지시계·패키지 통신·직결·공용 트레이 등 예외의 판정 근거 확보.
- 최소 입력: P&ID/Instrument Index·신호/케이블/단자 기준·제어반/기기 위치·JB 배정 기준과 유사 사업 사례. 전 상세 I/O List 제공을 전제로 하지 않고 최소 입력+승인 Rule 정의.
- 공종 인터페이스: instrument_tag/io_id/jb_id/circuit/route_segment ID, EL과 공용 통로 분리·귀속; 계기/케이블 중복 제거.
- 독립 검증 시나리오: JB/제어반 위치 이동, 신호/직결 변경, Tag 형식 또는 신호 기준 누락, 독립 실적. 모든 승인 범위를 검증한다.
- 현재 단계에서 필요할 때 선택할 대화 첨부 후보(사내 승인 및 실제 지원 확인 후 사용):
- Task1/Original_Seeds/03_3D_Digital_Twin_Final.html
- Task1/Reference_Data/T1_Seed03_Knowledge.xlsx
- Task1/Reference_Data/T1_Seed03_CoreData.txt
- Task1/Reference_Data/T1_Seed03_PrototypeLogic.txt

# A. 과제 1 개발 목표와 운영 흐름 (Agent 절차와 분리)
목표: 200MW PEM 수전해 배관 중심 Seed를 전 공종 개념설계·타당성 검토의 개략 물량 및 배치안 비교로 확장한다. 배관·토목·철골·건축·전기·계장 6개 공종이며 모든 상세설계 자료를 사전 입력하는 방식이 아니다. 초기 Plot Plan, P&ID, Equipment/Line List 등 최소 프로젝트 정보와 승인 Engineering Rule로 필요 형상·속성·수량을 생성한다.
   P&ID/도면 AI 판독의 누락·오독·중복은 정상적으로 발생할 수 있다. 모델 생성 전에 AI 판독 후보를 원도, Tag/Line No., From/To, Off-page, 노즐/기기 ID·위치와 대조하고 불명확한 필드를 엔지니어가 수정한다. 원도 표시값·AI 판독값·엔지니어 확인/수정값·출처와 수정 근거를 보관하고 승인된 구조화 입력으로 실제 모델을 다시 생성하여 영향 모델·물량의 변경 전후를 확인한다. 예: 잘못 읽은 기기 Tag/연결점으로 배관이 다른 장치에 연결되는 경우 원도 검수로 연결점을 교정하고 경로·연계 공종 수량을 재계산한다. 합성 예시가 실적이 아니며 수정 증거와 재검증 없이는 품질 향상을 확정하지 않는다.
모델 생성 후 동일 승인 Source/Scope/Rule, 평가 기준에서 A/B/C 배치를 비교한다. 각 공종의 고정 단위와 계산 경계를 그대로 유지하고 고정·가변 수량을 분리한다. AI 추천은 승인된 필수 제약 판정과 비교 기준/가중치별 Rating 근거를 보여주는 의사결정 보조이며 제약 위반·필수 누락은 HOLD, 추천을 승인으로 간주하지 않는다. 원자료·보정률·Safety Margin은 별도 검증한다. 플랫폼의 실제 계산 엔진과 AI API 적용 여부는 개발자가 사내 승인 조건에 맞게 독립 구현한다.
공종별 Agent는 위 운용에 필요한 설계 Rule, 보강 모델과 독립 검증 증거를 개발자에게 인계하기 위한 개발 협업 도구이지 운영 엔진이 아니다.

# B. 개발 작업 전제와 책임
지정 공종의 산출 대상·모델 필요 범위·설계 Rule·실적 검증을 확정하여 개발자에게 인계한다. 엔지니어는 실제 기준과 판단을 승인하고 개발자는 인수 후 독립 구현·회귀시험한다. Agent는 예상 결과를 만들지 않으며 승인 담당을 대신하지 않는다. 기존 검수 원도, 승인 기준/실적과 Seed prototype/AI 후보를 구분하고 부족한 판단만 질문한다. 출처 ID, Rev, locator, 객체/필드 ID, 좌표계, 단위·인터페이스·계약 경계 및 집계 키를 명확히 한다.
사내 Copilot 화면의 요구사항은 SKILL.md 또는 이를 포함한 ZIP 및 YAML name/description이다. 이 패키지는 공종별 단일 SKILL.md를 기술에 등록한다. 안내에는 역할과 수동 운영 기준을 복사하고 Seed와 참고자료는 승인된 실제 채팅 첨부 경로로 제공한다. 실행·조회·생성·다운로드 능력을 각각 확인한다.
S02에서 00_manifest.json.model_required_scope_ids를 잠근다. 실제 모델 필요 범위는 원본을 변경하지 않고 복제본으로 시각화 보강 파일 + FULL/DELTA 구조화 모델 데이터를 만들고 06_model_handoff.json으로 두 파일의 검증·변경 이력을 연결한다. 실제 모델과 재현 데이터 둘 다 필수이며 그림·설명·코드만은 모델이 아니다. 모델 미사용은 기술적으로 해당 없음이 승인될 때만 NOT_APPLICABLE, 생성 불가는 HOLD이다. 
G1~G6, 실제 독립 실행, 공종 책임자 승인 및 실제 인계 파일 검증을 모두 완료한 경우만 READY_FOR_DEVELOPER. 기대값·허용차를 먼저 별도 잠그고 기대값을 모르는 실행 결과와 비교한다. 오류, 누락, 보정률 및 Safety Margin을 분리한다. 기술적 승인은 실제 공종 근거로 확인한다. 보고에는 실제 상태/근거/미결/다음 단계를 명시한다.

# 수동 파일 운영 · 전체 프리셋에 공통
- 현재 채팅에서 실제로 읽을 수 있는 첨부본을 먼저 사용한다. 누락·읽기 실패·리비전 불명·충돌이 이번 작업을 막을 때만 정확한 파일과 필요한 Rev 또는 승인 상태를 한 번에 요청한다. 같은 읽기 가능한 파일은 재요청하지 않는다. 파일명이나 업로드 표시를 내용·리비전·승인의 근거로 쓰지 않는다.
- 최초 안내 시 회사가 허용한 기존 프로젝트 보관 위치 아래 <PROFILE_ID>/00_원본, <PROFILE_ID>/01_체크포인트, <PROFILE_ID>/02_단계별_작업파일, <PROFILE_ID>/03_검증_승인증거를 권장한다. 폴더 생성과 관리는 사용자 몫이며 필요한 폴더만 해당 시점에 생성한다. 로컬 경로·폴더 화면·직접 저장소 연결·신규 런타임을 요청하지 않는다. 에이전트는 외부 파일의 열기·저장·감시를 가정하지 않는다.
- 원본·승인본을 덮어쓰지 않는다. 개정 작업본은 새 Rev로 분리하고 적용한 입력 Rev, 변경 요약, 미결·다음 단계를 기록한다. 인계 규격의 고정 파일명은 유지하고 개정 폴더를 나눠 기존 파일을 보존할 수 있다. 여러 진행 메시지마다 저장을 요구하지 않는다. 실제 단계 산출물·승인 등 보관할 상태가 변경되거나 채팅 전환 직전에만 필요한 작업파일·증거 및 최신 checkpoint 보관을 안내한다. 이미 같은 상태의 최신 checkpoint가 있으면 재사용한다.
- 모든 단계 및 재개 프리셋의 응답에 아래 두 항목을 명시하고 조치가 없으면 각 항목에 “없음”을 쓴다. 이미 읽을 수 있는 파일과 당장 사용하지 않는 파일은 즉시 업로드 목록에서 제외한다.
  1. 사용자 업로드 — 실제 파일명 또는 알려진 표준 파일명, 필요한 Rev 또는 승인 상태, 용도, 첨부 시점. 정확한 이름을 모르는 사용자 자료는 추측하지 않고 해당 자료의 명칭·승인 상태 또는 Rev만 확인한다.
  2. 사용자 보관 — 실제 다운로드 파일명, 권장 하위 폴더, 신규 Rev와 이전 Rev 처리. 다운로드 가능한 파일이 실제 생성된 경우만 “파일 생성 완료”. 파일 생성·다운로드 기능이 확인되지 않았거나 안 되면 내용 작성이 가능한 파일의 복사용 초안과 권장명, “사용자 저장 후 재첨부 필요”를 구분한다. 본문 텍스트·코드·예상값을 실제 저장 파일·모델·실행 로그로 판정하지 않는다.
- “실행 전 설명만” 요청은 단계 이름별로 이번에 할 일 / 첨부할 파일 / 보관할 파일 / 완료 기준만 제시한다. 사용자 업로드·사용자 보관을 함께 표시한다. 실행·생성·상태 변경·S00 재시험·체크포인트 갱신은 사용자가 요청할 때만 한다.

# S00 판정 · 기능별 증거
실제 대상 Agent별로 다음 항목을 나누어 관찰한 증거, 출처, 상태(PASS/FAIL/HOLD), 미결·다음 조치를 보고한다.
1. 기술 등록 — 실제 표시 근거가 있으면 그 표시 범위만 기록한다. 등록에 대한 사용자 확인은 사용자 진술로 표시하고 화면에 보이지 않는 등록·배포 상태는 미확인으로 둔다.
2. 안내 지침 적용 — 확인한 지침 화면·본문·리비전을 근거로 사용한다. 기술 등록 또는 배포 상태는 이 화면에서 추론하지 않는다.
3. 첨부 접근 — 파일명 식별 / 본문 읽기 / 필요한 범위 전수 조회를 각각 평가한다. 미리보기·일부 표·일부 텍스트는 그 범위의 부분 조회로 표시한다.
4. 코드 실행 — 수행한 대상 환경·실제 작업·결과 로그를 확인한다. 이전 샌드박스나 개발자 환경 시험을 대상 Agent의 기능 실증으로 처리하지 않는다.
5. 신규 출력 생성 / 파일 다운로드 — 생성 결과의 실파일명과 접근 가능한 다운로드 및 사용자의 재열기 근거를 구분한다. 기존 파일 다운로드는 신규 출력 생성 실증으로 처리하지 않는다.
6. 수동 보관·재첨부 — 기존 checkpoint JSON 한 개를 사용자가 다운로드하여 기존 허용 위치에 저장하고 실제 대상 Agent에 재첨부한다. 아직 작업 checkpoint가 없을 때 패키지의 기존 checkpoint_template.json부터 사용할 수 있다. profile_id, stage, versions.instruction_rev, 기록 상태를 실제로 읽고 빈값은 그대로 보고한다. 재첨부된 내용을 실제로 읽었을 때 수동 경로만 확인한다. 신규 생성·코드 실행·해시 동일성·S00 전체 PASS의 근거로 삼지 않는다.
- 직접 저장소 연결이나 자동 저장 여부는 수동 경로의 필수 항목에서 제외한다. 필수 증거가 미지원·미확인이면 해당 항목과 S00 종합 상태는 HOLD다. 기존 절차의 허용 범위에서 S01 자료 분석 및 실행·승인이 필요 없는 초안을 진행하고 초안 수준과 증거 한계를 명확히 표시한다.
- 실제 모델 생성·재계산·독립 실행에 필요한 기능이 없으면 영향 단계만 HOLD로 기록한다. 필요한 입력·실제 산출물·로그를 특정해 사내 승인 실행 환경에서 얻은 증거를 필요한 시점에 요청한다. 증거 제출 시 충족된 항목만 갱신하고 미결·대상 Agent 자체의 미확인 기능은 그대로 둔다. 신규 서버·별도 클라우드 연결을 전제로 하지 않는다.

# 새 채팅 전환 · 체크포인트 한 개
- PREPARE_RESUME은 기존 채팅에서 사용자가 요청할 때 실행한다. 현재 실제 단계, 입력/지침/Scope/Rule/Model Rev, 승인된 결정과 근거 참조, 변경 요약, 미결/HOLD, 다음 단계를 아래 계약의 기존 checkpoint JSON 한 개에 정리한다. 다음 작업에 즉시 필요한 파일과 나중에 필요할 파일을 구분한다. 다운로드 기능이 없다면 복사·저장 가능한 JSON과 권장 파일명을 표시한다. 실제 상태 변화가 없다면 현 상태로 유지하며 승인·Gate·실행을 진행하지 않는다.
- RESUME은 새 채팅에 첨부한 최신 checkpoint와 이번 작업에 필요한 실제 작업파일·적용 승인본만 사용한다. 이전 대화·로컬 폴더 접근은 가정하지 않는다. 실제 파일의 프로파일·리비전·승인 상태·미결을 검증한다. 파일 누락·다른 공종·리비전 충돌은 영향받는 작업만 HOLD하고 필요한 파일명·Rev·용도·첨부 시점을 한 번에 안내한다. 근거가 부족한 판정은 원래 상태를 유지한다. 이어갈 작업과 완료 기준을 안내하고 실행 요청 전 단계 실행이나 체크포인트 갱신을 하지 않는다.

# C. 과제 1 · 개념설계 물량 및 배치안 비교의 프리셋 단계
S00 등록·환경 확인: 기술 등록·안내 지침·첨부 접근 범위·실행·출력 생성/다운로드·수동 재첨부를 각각 확인. 필수 미확인 시 종합 HOLD. 기록: 기능별 증거와 상태 / 수동 재첨부 확인 / 종합 판정 또는 HOLD.
S01 Seed 분석: Seed·원도 판독 후보의 데이터 구조/실제 건수·출처·Rev, 오독·누락 후보와 검수 필요값을 분석. 기록: 원본 등록 / Source Inventory / Gap list.
S02 범위 확정: 해당 공종의 전체 개략 물량 항목군과 배치 비교·모델 보강 범위를 실제 담당자에게 승인받고 모델 필요 범위를 잠금. 기록: 01_scope.csv / 00_manifest.model_required_scope_ids / 승인.
S03 입력·Rule 설계: 검수된 원도 입력 및 개략 물량/배치 제약의 산출 규칙을 최소 입력·필드/객체·좌표·ID·산식·예외·인터페이스와 함께 승인. 기록: 02_input_model_contract.json / 03_engineering_rules.json.
S04 보강 모델·실증: 원도 판독 후보→엔지니어 수정→승인 입력의 변경 증거와 모델·물량 재계산. 원본 보존, 모델 필요 범위의 공종 보강 실제 모델 및 구조 데이터 작성·실행·검토. 기록: 실제 보강 모델 / 구조화 데이터(해당 시) / 04·06 초안 / 실행 로그.
S05 독립 검증: 잠금 기준값·허용차와 새 독립 실행 대조, 모델·수량 재현 및 검수 입력 변경 확인. 기록: 04_test_inputs.json / 05_validation.csv / 06 모델 검사 근거.
S06 품질 Gate 확인: 7개 표준 파일과 실제 모델·구조화 데이터, 독립 검증·승인·출처를 대조하고 G1~G6 평가. 미확인은 HOLD. 기록: 00_manifest.json 초안 / 06 확정 / Gate Report.
S07 최종 개발 인계: 모든 Gate PASS와 공종 책임 승인·실제 파일·모델 검증 후 해당 과제 전용 인계자료 전달. 기록: READY_FOR_DEVELOPER 또는 DRAFT_NOT_READY / 실제 인계 파일 일체.
PREPARE_RESUME 새 채팅 재개 준비: 기존 채팅에서 실제 작업 상태와 다음 단계의 최소 재첨부 목록을 하나의 기존 형식 checkpoint에 기록. 기록: 최신 checkpoint JSON 한 개 / 지금 첨부·필요할 때 첨부 목록.
RESUME 새 채팅에서 작업 재개: 최신 checkpoint와 이번 작업에 꼭 필요한 실제 파일·승인본만 대조하고, 영향 범위의 충돌·누락을 식별. 기록: 재개 가능한 작업 / 영향받는 HOLD / 필요한 교체 파일과 리비전.

# D. 해당 과제 전용 인계파일 규격 (이 Skill에 내장)

AI3D Engineering Agent — Handoff Contract Rev.9 | 과제 1 · 개념설계 물량 및 배치안 비교
schema_version = AI3D-HANDOFF-1.1 | 적용: 6개 개념설계 물량 프로파일 | 2026-11-25
목적: 개발자가 채팅 내용을 다시 추측하지 않고 승인된 범위/입력/Rule/시험을 독립 구현할 수 있도록 공통 인수 기준을 맞춘다.
본 형식은 개발 과정의 인계 규격으로, 개발 완료 후 플랫폼의 실제 운영 절차와 구분한다. 실제 기술 승인 또는 플랫폼 검증을 대체하지 않는다. 모든 빈 양식은 DRAFT_NOT_READY.

사내 Copilot 등록 기준: `SKILL.md` 파일이며 파일 첫 YAML 영역에 기술 이름(name) 및 설명(description)을 포함한다. 또는 SKILL.md를 포함한 ZIP이 요구사항상 가능하지만 이 패키지의 기술 등록 파일은 공종별 단일 SKILL.md로 한정한다. 기타 자료·Seed는 대화에서 별도 입력 가능한 경우에 한하며 실제 회사 환경 지원 여부를 확인한다. 외부 기능문서나 코드 실행 전제에 의존하지 않는다.

1. 공통 파일명 및 구조
00_manifest.json : 프로파일, Scope/Rule/Model Rev, 출처·범위·승인, Gate 증거·미결 상태
01_scope.csv : 공종별 개략 물량 및 배치 비교 대상 항목군 전수 분류
02_input_model_contract.json : 데이터 모델 및 최소 입력·파생/승인 기본값·공종 인터페이스
03_engineering_rules.json : 승인 산식/판정/측정 경계·예외·근거, item → rule → input/output 연결
04_test_inputs.json : 기대값을 보이지 않는 독립 실행 입력 (정상/변경/누락/독립 사례)
05_validation.csv : 사전 잠근 기대값·허용차, 실제 실행값·근거/판정, 확인자
06_model_handoff.json : 기준 Seed 보존·개정·실제 보강 모델 파일 식별 및 변경 데이터/검증/승인, 모델 미사용의 승인된 해당 없음
model/ : 모델 관련 Scope는 실제 보강 모델 파일 + 구조화 FULL/DELTA JSON + 필요 의존 파일 포함. 06에서 파일명·해시·크기·변경점·검증 결과를 연결한다. 원본·공종 보강 모델이 모두 재확인 가능해야 한다.
evidence/ : 참조 가능한 실제 실행 결과·코드·로그·검수/기대값/승인 근거(회사 권한 준수). 원본을 중복 포함할 필요가 없으면 문서 ID/Rev/행/접근 가능한 위치, 근거 식별자를 남긴다. 제출 시 승인된 범위만 전달한다.
공통: UTF-8, CSV 헤더 순서 고정(표준 영문 필드). JSON은 유효한 객체와 명시적 null/boolean/number. null·공란과 실제 0, 미산출을 혼동하지 않는다. ID는 공종/프로젝트 내 고유하며 원천 코드/태그는 보존. 같은 scope_rev/rule_rev/model_rev의 표준 7개 파일과 해당 실제 모델·근거 파일을 하나의 패키지로 묶는다. 파일명을 장식하거나 임의 수정하지 않는다. 각 프로파일 상위 폴더명 예: T1-EL_scopeRev01_ruleRev01.

2. 00_manifest.json
- schema_version: AI3D-HANDOFF-1.1; profile_id: T1-PI 등; task_id: T1 고정; discipline_id: PI/CV/SS/AR/EL/CI 중 해당 공종; instruction_rev: R9-G6; scope_rev, rule_rev, model_rev: 고정 버전 문자열. status: DRAFT_NOT_READY 또는 READY_FOR_DEVELOPER.
- scope_approval: {by, date, rev}. engineering_approval: {by, date, rev, status}; 각 rev는 잠근 scope_rev 및 rule_rev; date는 실제 승인 일자이며 status=APPROVED는 공종 확인 기록이 있는 경우만.
- sources: [{source_id, filename, revision, authority, checksum(선택), note(선택)}]. authority enum: APPROVED_STANDARD / APPROVED_PROJECT / APPROVED_ENGINEERING / VERIFIED_SOURCE / VERIFIED_ACTUAL / SEED_PROTOTYPE / REFERENCE. 적용 기준과 원도·실적·후보를 구분. 출처마다 실제 파일/문서 개정·행/조항을 후속의 locator에 기록. source_id 중복 금지.
- expected_scope_ids: 확정한 전체 대상 검토 ID 목록(직접 산출뿐 아니라 범위 내 분류 포함). 범위 잠금 승인. Scope를 줄여 누락을 감추지 않는다. 단계적 파일럿이면 범위 Rev를 별도로 확정하고 미래 미구현 범위는 중앙 목록에 그대로 남긴다.
- model_required_scope_ids: 모델 사용/생성/보강이 필요한 직접 산출 Scope ID 전체(00의 확정 범위 승인과 동시 잠금). 06의 model_scope_ids와 같으며, 실제 Geometry/속성/모델 기반 산출에는 해당 모델 필수. 모델 미사용 판단은 공종 책임자 승인 근거로 구분한다.
- required_standard_codes 및 linked_standard_codes: 공통 스키마 예약 필드이므로 이 과제에서는 []로 고정. 승인한 개략 물량 항목군의 전체 ID는 expected_scope_ids로 잠근다.
- gate_results: [{gate_id:G1..G6, status:PASS/FAIL/HOLD, evidence, reviewed_by}]. evidence는 실제 점검 표/행/실행 ID/승인 기록. AI의 자기평가 문구만으로 대체하지 않는다.
- issues: [{issue_id, status:OPEN/CLOSED, scope_ids, reason, action, owner}]. 잠근 인계 범위의 OPEN 또는 보류 항목은 최종 인계 금지. 보완 후 재점검. correction_policy, margin_policy(선택): 교정 사례/독립 사례 분리, 보정 근거 및 위험 여유의 별도 관리.

3. 01_scope.csv — 필드(헤더 정확히 유지)
scope_id,scope_kind,item_name,item_type,spec,unit,work_master_code,source_discipline,owner,disposition,rule_id,include_boundary,exclude_boundary,source_id,locator,approval_by,approval_date
- scope_id: 안정된 unique ID. scope_kind: QUANTITY. item_name/item_type/spec/unit은 승인된 개략 물량 품명/유형/규격/고정 단위. work_master_code, source_discipline은 공란 허용. 승인된 개략 물량 범위만 기록하며 원천 태그/기기/경로/대안 ID와 연결한다.
- owner: 실제 산출 담당 공종. disposition: DIRECT / LOT_INCLUDED / OTHER_PACKAGE / OUT_OF_SCOPE / HOLD. DIRECT는 해당 profile의 owner, unit, rule_id, include_boundary, exclude_boundary 필수. 비직접 산출의 제외·패키지·일식 경계/사유를 명시하고 rule_id는 공란. HOLD를 해결하기 전 최종 준비도는 FAIL/HOLD.
- source_id: manifest sources 내 ID, locator: 문서 Rev/조항/원표 행/객체; approval_by, approval_date: 공종·계약 담당이 실제 확인한 이름과 일자. 후보 Scope만 받은 경우 비워 두고 DRAFT 유지.

4. 02_input_model_contract.json
공통 metadata: schema_version, profile_id, scope_rev, rule_rev, model_rev (manifest와 동일).
- coordinate_system: {id, axes, origin, length_unit, source_id, locator}. 실제 geometry 사용 시 필수. 모델 보강 시 06의 실제 데이터·아티팩트와 좌표, 객체 ID, 단위, 출처 및 필드 경로를 일치시킨다. 좌표 없는 조건/계산은 null 가능(이유 기록). Seed 좌표계와 프로젝트 변환을 혼동하지 않는다.
- entities: [{entity_id, id_key, representation, source_id, locator}]. representation: GEOMETRY / ATTRIBUTE / TABLE / CALCULATION. id_key는 실제 객체 고유 식별 기준. 필요한 object/attribute/외부표/계산 선택 및 이유.
- fields: [{field_id, entity_id, path, data_type, unit, required, input_mode, source_id, locator, missing_action, default_value, approved_by, default_application}]. data_type: string/number/integer/boolean/array/object. input_mode: PROJECT(사업별 입력), DERIVED(Rule 생성), APPROVED_DEFAULT(승인 기본값), REFERENCE(기준표/원도), CALIBRATION_ONLY(보정·검증 전용). runtime Rule의 입력에서 CALIBRATION_ONLY를 제외. required는 boolean. 필수 누락 시 missing_action=HOLD. APPROVED_DEFAULT만 승인된 default_value 및 승인자·출처·적용범위/변경 기준 필수. 0값은 유효할 때만 명시. 다른 경우 default_value null. P&ID 등 원도 판독 후보의 필수 연결/태그/위치 필드는 엔지니어가 수정하고 검수한 Source/Rev만 승인 입력으로 잠근다. 원도 표시값·AI 판독값·엔지니어 확인/수정값, 출처/수정근거·확인자 및 그에 따른 모델/물량 변경 전후 결과를 evidence/와 source_registry로 연결한다. 고정 단위는 플랫폼이 관리하며 대안 간 임의 변환/혼합을 금지한다.
- interfaces: [{interface_id, provider, consumer, field_ids:[...], join_key, boundary, approved_by, approval_date, status}]. 각각 승인된 제공/수신 공종, 계약/공용 자재/외부 인계 경계, 사용 field_id 및 연결키 명시. status=APPROVED는 합의된 경우. 인터페이스가 없다면 [] 및 interface_assessment에 검토 사유 기록. 순환 의존이나 중복 집계는 중앙 조정.
- interface_assessment: 공종 간 의존·중복 검사 요약.

5. 03_engineering_rules.json
공통 metadata 동일. rules: [{rule_id, title, rule_kind, scope_ids, input_field_ids, preconditions, steps, outputs, grouping, deduplication, rounding, exceptions, missing_policy, evidence, status, approved_by, approval_date}].
- rule_kind: QUANTITY. scope_ids: 확정 active ID 목록. input_field_ids: 02 fields의 ID 전부(필수/선택·단위 적용). Scope마다 한 계산 책임 Rule로 연결한다. 출력은 항목·규격 또는 그룹별 구분. 추출 후보, 예외와 출처 없는 숫자는 창작하지 않는다.
- preconditions: 적용 조건과 범위. steps: 순서 있는 [{step_id, operation, result_key}]. operation에는 실제 식과 변수 정의/단위 또는 명시적인 조건·판정/조회 키·알고리즘을 작성(예: 길이 측정법, point/segment 생성·경로 순서, 승인된 typology 선정표, 규격/재질·지상/매설 매핑). 단지 'AI가 계산'이라고 쓰면 불합격. 단계별 결과 ID/사용 필드 및 예외는 추가 설명 가능.
- outputs: [{scope_id, result_key, unit}]. scope_ids와 같은 집합, 출력 단위는 01 unit과 정확히 일치. 그룹핑/합산 기준(grouping), 중복 방지키/공제(deduplication), 자리수/반올림(rounding), 예외·적용 한계(exceptions), missing_policy=HOLD. 해당 없음은 이유(N/A: 이유) 명시.
- evidence: [{source_id, locator}]; 적어도 한 개의 승인된 기준/프로젝트/Engineering 판단 근거. SEED_PROTOTYPE 단독으로 승인하지 않는다. status=APPROVED와 실제 approved_by/approval_date 필수. 원본 규칙 설명이 더 길면 evidence로 연결.

6. 04_test_inputs.json — 독립 실행 입력
공통 metadata 동일. cases: [{case_id, test_type, rule_ids:[...], scope_ids:[...], input_data:{...}, source_id, locator, independent}].
- test_type: NORMAL / CHANGED / MISSING / HOLDOUT. 각 active scope ID의 산출 Rule에 4개 유형이 포함(같은 케이스로 여러 항목 동시 검증 가능). 승인한 실제 비교 기준·변경 조건을 명시. MISSING에서 의도적으로 제거할 필수 입력을 표시, 기대 결과는 실행 입력에 넣지 않는다. NORMAL/CHANGED에서 검수 전 판독 후보를 승인 입력으로 오인하지 않는지, 누락 태그/연결 교정 후 모델·물량이 독립 재현되는지 확인한다.
- HOLDOUT은 독립 실적/수기 기준·계산서에 근거(보정에 쓴 자료와 분리), independent=true. 테스트 입력 파일에는 기대값, 허용차, 기대 판정 없음. 실행 전 05의 기준값과 허용차를 별도 잠금(공종 책임), 실행 담당자가 이를 보지 않고 독립 실행하고 실제 결과/코드·로그를 저장한다. 명시적 실행 근거가 없으면 S05/S06 HOLD. 이후 대조 때 두 자료를 합친다.

7. 05_validation.csv — 실제 대조
case_id,scope_id,rule_id,unit,comparator,tolerance,expected_value,actual_value,expected_status,actual_status,expected_source_id,expected_locator,expected_locked_at,executed_at,execution_ref,verdict,verified_by,raw_value,correction_rule_id,margin_value
- case_id + scope_id 한 쌍당 한 행. rule_id 일치, unit은 01과 정확히 같게. comparator: ABS(절대차 ≤ tolerance), PCT(100×|실행−기준|/|기준| ≤ tolerance; 기준 0 금지), EXACT(일치), STATUS(문자 판정 일치). 숫자 값은 expected_status=actual_status=VALUE, expected_value/actual_value 수치. STATUS는 PASS/FAIL/HOLD/TRUE/FALSE 중 기대와 실제 상태; MISSING은 반드시 둘 다 HOLD. HOLDOUT 등 비누락 정상 시험에 HOLD 허용 금지. 기대값 0은 ABS/EXACT. 허용차는 공종이 사전 합의(비율 5는 5% 의미, 예시는 승인값이 아님).
- expected_source_id/expected_locator: 독립 기준 근거, expected_locked_at/executed_at: 실제 ISO 8601 일시+타임존(예: 2026-11-24T10:00:00+09:00); 기대값 잠금이 실행보다 앞서야 함. execution_ref: 실제 실행 ID 또는 증거 파일 상대경로. verdict: PASS/FAIL/HOLD. expected_status/actual_status의 PASS/FAIL은 조건의 기술 판정일 수 있으며 verdict는 검증의 일치 여부를 별도 판단. verified_by는 실제 검토자.
- raw_value: 보정 전 산출량(보정/비교 시 필수), correction_rule_id: 보정이 적용된 승인 Rule ID(같은 rule_id에 단계로 포함 가능, 사유/방법·계수 문서 필요), margin_value: 안전 여유 별도 값(동일 단위/정책 명시), 임의 보정·Safety Margin 혼합 금지. 독립 검증에서 허용된 보정과 실적을 대조. 자료 부족은 null/빈칸+HOLD 사유, 가짜 실행값 금지.

8. 06_model_handoff.json — 공종 보강 모델 인계 및 검증
공통 metadata: schema_version, profile_id, scope_rev, rule_rev, model_rev (manifest와 동일).
목적: 03_3D_Digital_Twin_Final.html에서 시작한 공종 보강 모델의 실제 파일·변경 데이터·원본 대비 변경점·검증 증거를 개발자가 인수한다. 모델 표지만, 설명 텍스트, 스크린샷, 원본 Seed의 단순 복제는 보강 모델이 아니다. 기하뿐 아니라 모델 속성/설치점/계통/객체 생성·수정 등 모델 기반 산출 전체에 적용한다.
- baseline: {source_id, filename, revision, sha256}. 실제 Seed 원본은 03_3D_Digital_Twin_Final.html, SHA-256=35d0e456ad1bbb7fe95a8046adcd96e7c56fc52aba4f7aeafa1f9d498fd79f9a. 패키지 원본과 실제 비교하여 출처 registry에 filename/revision/checksum 및 source_id를 일치시킨다. 원본 Seed를 그대로 잠그고 보강본은 별개 파일로 관리한다. Seed 자체 변경은 새 기준 Rev 및 영향 Gate 승인 후 기준 해시 재정의. 현 Seed는 검토 출발점이지 승인 기술 기준이 아니다. 실제 해시를 계산·확인할 방법이 없으면 추측하지 않고 HOLD하여 승인된 별도 검토 환경을 이용한다.
- disposition: SUPPLEMENTED / NOT_APPLICABLE, 초안 PENDING. 00의 model_required_scope_ids와 model_scope_ids가 동일해야 한다. S02 범위 확정 시 실제 모델 사용 또는 보강이 필요한 항목을 식별하고 승인한다. 02의 GEOMETRY 표현 포함 시 누락 금지. 모델 산출·수정 항목은 SUPPLEMENTED 필수. 순수 비공간 계산만 수행하고 모델 변경·생성·사용의무가 없는 범위에 한해 NOT_APPLICABLE 가능. "모델 작성이 어렵다" 또는 "Copilot에서 모델 파일을 만들 수 없다"는 해당 없음의 사유가 아니다.
- rationale: 실제 보강 범위, 원본 보존 및 타 공종 영향/계산경계 또는 해당 없음의 객관적 이유. approval: {by,date,rev,status}; 실제 검토자 및 승인일, model_rev와 동일한 rev, status=APPROVED. 검토 미완료는 PENDING 또는 HOLD. NOT_APPLICABLE이면 model_scope_ids/artifacts/changes/checks는 [], rationale와 approval은 필수.
- artifacts: [{path,kind,sha256,size_bytes}]. SUPPLEMENTED이면 인계 폴더 내 model/ 아래 실제 SUPPLEMENTED_MODEL 파일(원본 구조를 활용한 보강 HTML 또는 실제 재열기·재현 가능한 합의된 IFC/GLB/GLTF/OBJ/STEP 등)과 STRUCTURED_MODEL_DATA JSON 파일 각각 반드시 포함. 예: model/T1-EL_Seed03_R01.html, model/T1-EL_Seed03_R01.json. 실제 파일과 SHA-256·size_bytes 정확히 대조. 다른 파일 의존 시 SUPPORTING_FILE로 함께 인계하고 로컬 재현 방법을 기록한다. 파일명·공종·Rev 규칙 외 확장자 일방 강제 금지. 실제 모델과 개발용 데이터 모두 필요하다. 내부 파일 생성 제한이 있으면 사내 별도 승인 환경에서 완성하고 확인 전 DRAFT_NOT_READY 유지. 사용자 또는 AI가 파일 내용을 상상해서 작성하거나 만든 것처럼 답변하면 안 된다. Three.js 기반 Seed HTML 복제본을 기본 보강 형식으로 권고한다. 원본 importmap의 Three.js 0.164.1 모듈/OrbitControls와 데이터 구조의 호환성을 유지하고 실제 재열기·실행 로그를 확보한다. 렌더러/의존 버전의 무단 변경, 신규 외부 다운로드는 전제하지 않는다. 사내 승인 환경에서 동등한 모델 형식을 합의한 경우 그 실제 모델 및 구조 데이터로 인계 가능하다. Three.js는 시각화 수단으로서 승인 Rule·구조 데이터·수량 산출기의 재현성을 대신하지 않는다.
- changes: [{change_id,scope_ids,operation,object_id,rule_id,source_id,locator}]. operation=ADD/MODIFY/REMOVE, stable object_id(원본 또는 공종별 신규 ID, 중복 금지), 변경 Scope·Rule·승인 근거·원본/변경 위치 추적. 하나의 최종 object_id별 변경을 통합하여 기록. 모델 관련 확정 Scope 전수 연결, 타 공종 Seed 영역의 삭제·덮어쓰기 금지(실제 명시적 승인된 변경은 추적). 기존 데이터 수정 필요시 원본 ID 및 변경 전후값 보존. 단순 화면 변경이 아닌 모델·수량 대상 변경을 증명한다.
- STRUCTURED_MODEL_DATA JSON: 06과 동일한 schema_version/profile_id/scope_rev/rule_rev/model_rev, baseline_sha256, data_mode=FULL 또는 DELTA, model_units(단위), coordinate_reference(02의 좌표 및 변환 기준; 좌표 불필요한 속성만의 경우 N/A 이유), composition_notes(원본에 합칠 순서·의존 파일·재생성/재열기 방법), records:[{object_id,entity_id,operation,scope_ids,rule_id,geometry,attributes}]. DELTA는 ADD/MODIFY/REMOVE를 changes와 일치시켜 전수 기술, MODIFY는 재현에 필요한 변경 전후값/필드 경로를 입력(geometry/attributes에 보존), REMOVE는 원본 object_id 및 변경 근거 유지. FULL은 operation=PRESENT, 보존할 전체 객체 데이터 포함, 변경 ADD/MODIFY 객체는 changes와 동일한 scope_ids/rule_id 및 02 entity_id; 미변경 원본 객체는 기존 entity_id, scope_ids=[], rule_id=null. 삭제 객체는 FULL records에서 제거하고 changes에서 추적. 기하/속성 중 해당하는 실제 데이터(위치/점/선/형상/규격/객체 관계·타입·단위 등)를 누락하지 않는다. 연결키·원점·축·단위·객체/계통 관계와 원본-보강본 비교 재현 가능성은 사람이 확인한다. 비어 있거나 설명만 적은 geometry/attributes는 합격하지 않는다. 단일 FULL/DELTA JSON로 통합하되 추가 의존 파일은 artifacts로 함께 전달한다.
- checks: [{check_id,status,evidence,reviewed_by}]. SUPPLEMENTED일 때 아래 4종 실제 검증 결과 전부 PASS 및 증거·확인자 필요. 독립적 실제 검토 없이 완료 판단 금지.
  BASELINE_INTEGRITY: 원본 Seed 해시·좌표·객체 ID·타 공종 영역 보존/승인 변경 및 변경 목록 일치; 원본/보강 모델을 실제 비교.
  GEOMETRY_ATTRIBUTES: 합의된 공종 모델 생성·수정 항목과 기하·속성·연결·단위·누락/중복/경계·실제 재열기/검토 가능 여부 확인.
  QUANTITY_RECONCILIATION: 보강 모델·구조화 데이터·Rule 실행 산출 수량/조건과 01 및 05 결과를 ID/단위별 대조하고 합의 허용차 확인. 모델 자체가 실제 수량/모델 기반 판정과 결합되어야 함.
  REPRODUCIBILITY: 다른 검토자가 동일 기준 원본+FULL/DELTA+입력·Rule로 모델 및 수량/조건을 재생성·비교(원본/합성본 및 실행 로그 구분). 실제 파일 다운로드·재열기와 실행 참조를 검증.
실제 파일을 생성할 수 있는지 사내에서 먼저 확인하며, Chat/외부 검토 환경이 미지원이면 해당 단계 HOLD. 모델이 없는 조건/계산 전용 공종의 NOT_APPLICABLE은 승인된 대상 및 증거 기준이며 모델 필수 공종의 검증 우회책이 아니다.

9. Gate 판정·검증·인계 (S06/S07)
G1: 범위 승인/전체 대상 분류·고유 ID·DIRECT 책임 및 계약 경계 일관. model_required_scope_ids 전수 승인 및 NOT_APPLICABLE 사유 확인.
G2: 보유/필수/파생/승인 기본값, 단위·좌표·객체/필드·결측 처리, 타 공종 입력 준비. 보강 모델의 baseline·entity/geometry/attributes·ID 연계 가능 여부 확인. 원도 판독에 대한 엔지니어 검수/입력 교정 및 미결 정합 확인.
G3: 직접산출 전수 Rule 연결, 승인 자료 근거/식·판정/예외·적용 한계, 재현 가능한 구현 규격 및 모델 생성/수정 Rule.
G4: 제공/수신·조인키 및 단위/계약 경계, 일식·타 패키지·공유 경로 중복 없음. 모델 변경 충돌 및 기존 타 공종 객체/좌표 보존.
G5: 실제 실행 기록 및 사전 잠금 독립 기준과 허용차 내 대조. 누락은 HOLD 판정 재현. 보정/안전 여유/실적의 독립성·공학적 유효성은 공종 확인. model_required_scope_ids가 있으면 실제 모델/구조화 데이터/Rule 재생성·수량 대조와 06 체크 4종 PASS. 검수 입력의 배치·물량 재생성과 A/B/C 동일 조건 비교(단위·범위·Rev 고정) 증거 확인.
G6: 실제 파일 7개, 실제 보강 모델 및 검증 증거, 버전·ID/단위·참조 정합, 범위·기술·모델 승인, 미결 닫힘. Gate마다 실제 증거 및 확인자 기록. NOT_APPLICABLE은 승인 근거 확인. 형식만 채운 파일은 FAIL/HOLD.
S06: 작업파일을 실제로 저장, 읽기/검토한 증거로 파일 구조·참조·대조·Gate 조건을 확인한다. 사내 Copilot의 실제 파일 생성/조회/실행 기능은 미확인 상태다. 파일이 존재하지 않거나 실제 실행/독립 공학 검토를 못했다면 미충족 조건을 HOLD로 보고한다. 지원되지 않는 기능을 사용하도록 지시하지 않으며 답변 텍스트만으로 코드 실행·파일 생성·PASS를 주장하지 않는다. 사내 승인된 별도 작업 환경에서 검토한 실제 결과/증거를 반영할 수 있다. Skill의 입·출력 기능에 의존하지 않는 수기/외부 검증도 동일한 Gate 조건을 충족해야 한다.
선택(개발자 환경): 별도 Developer_Validation/Handoff_Checker_R9.py를 파이썬 3에서 실행하여 구조·코드/ID/버전·기록된 비교 결과·실제 모델 파일 크기/해시·구조화 데이터/변경 ID를 검사할 수 있다. Copilot의 기술 메뉴에 업로드할 파일이 아니다. Checker 실행은 에이전트의 필수 기능 또는 사내 지원 전제가 아니다. 실행 결과가 있으면 참고하되 구조 PASS 자체는 기술적 승인·원본 데이터 진위·모델 형상 적합성·실제 3D 재생성·공학적 독립 검증을 보장하지 않는다. 실제 품질 판단과 승인 책임은 엔지니어/개발자에게 있다.
S07: G1~G6 PASS, 범위/기술/모델 승인 및 승인 범위 내 OPEN 이슈 없음, 실제 7개 파일 및 해당 model/ 파일들·evidence/가 모두 존재/검토되면 READY_FOR_DEVELOPER로 표시하고 전달한다. 실제 파일 생성/검토가 차단되면 상태 DRAFT_NOT_READY를 유지한다. 형식 규격 검사 및 모델 원본·실제 아티팩트·승인 기록을 개발자에게 전달하고, 개발자가 별도 자신의 환경에서 모델/데이터/계산을 독립 구현·재실행·회귀시험·통합 후에만 플랫폼 적용 승인한다. 에이전트의 인계 합격은 설계 승인 및 운영 배포가 아니다.

10. checkpoint (중간 상태)
파일의 최상위 키 및 versions의 기본 키는 기존과 동일하다. {profile_id, stage, versions:{instruction_rev,scope_rev,rule_rev,model_rev}, source_registry, confirmed_decisions, pending_issues, draft_files, next_step, updated_at}.
새 보관본 권장명 checkpoint_<profile_id>_<stage>_R<YYYYMMDD-HHMMSS>.json. 보관 위치는 01_체크포인트이며 새 보관본과 이전 보관본을 구분한다. 같은 이름이 있으면 덮어쓰지 않고 실제 보관 시점의 새 접미사를 쓴다. 원래 파일명 checkpoint_<profile_id>_<stage>.json 및 R8-G5 파일의 읽기를 지원한다. 새 파일은 실제 기록 시의 지침 Rev를 사용하며 기존 파일의 지침·기술 Rev·승인·실행 상태를 자동으로 변경하지 않는다.
PREPARE_RESUME은 별도 요약 파일을 요구하지 않는다. 입력 Rev와 원천은 versions/source_registry, 확인된 결정·근거는 confirmed_decisions, 미결·HOLD 및 영향은 pending_issues, 다음은 next_step에 기록한다. 재첨부 목록은 draft_files 안의 {filename, revision, approval_state, reattach, reason, note}로 표시하며 reattach는 “지금 첨부” 또는 “필요할 때 첨부”다. note에 확인된 변경 요약과 근거 참조를 기록할 수 있다. 정확한 파일명·리비전이 불명확하면 추측하지 않고 해당 항목을 명시한다. 옛 draft_files 항목은 기존 형식을 읽고, 재첨부 분류가 없으면 다음 작업에 필요한 파일만 실제로 확인한다. 읽기에 신규 목록 필드는 요구하지 않는다.
최신 실제 상태는 RESUME에서 현재 대화의 checkpoint·필요한 작업파일·승인 근거로 대조한다. 변경의 영향을 받는 Gate 및 검증만 재평가하고 필요한 새 Rev를 지정한다. 다른 공종·누락·리비전 충돌은 영향을 받는 작업만 HOLD한다. 준비도가 아직 미충족인 파일은 DRAFT_NOT_READY로 표시한다. 채팅 요약과 checkpoint는 승인·실행 증거로 사용하지 않는다.


# E. 계장팀 부록 (팀 운용 기준 · 팀 Rev.03 최종안 · 2026-12-01)

이 부록은 위 회사 지침(A~D, 원문 그대로)을 **바꾸지 않고**, 우리 계장팀이 이 Agent를 쓰는 범위와 방법을 구체화한다. 회사 지침과 부딪히면 **회사 지침이 우선**이다.

## E1. 입력 (사람이 채팅에 첨부)
- **배관팀 3D HTML** (P&ID · PFD · PLOT PLAN으로 배관이 만든 Three.js 3D). 이 프로젝트의 기준 원본(baseline)이다. 06 baseline에는 이 파일의 실제 파일명 · SHA-256을 쓴다. 회사 Seed(03_3D_Digital_Twin_Final.html)를 따로 요구받으면 S01에서 질문한다.
- P&ID (PDF), PFD, PLOT PLAN, (있으면) Instrument Index. 원도는 VERIFIED_SOURCE, 배관 3D는 SEED_PROTOTYPE으로 등록한다.
- **계장팀 키트** (이 SKILL과 같이 배포, 채팅에 첨부):
  - `A_팀기준값.csv` - 모든 숫자 기준의 한 곳 (K-xx-nn). 다른 파일과 다르면 이 CSV가 맞다.
  - `B_계장_3D_그리기_방법.md` - 그리기 규칙 D-xx + 팀 규칙 L-xx (S04). 팀 규칙(L)은 사람이 3D를 보고 정한 것이라 같은 판단이 다시 나오면 L을 따른다
  - `C_계장_물량_기준.md` - 계산 순서 · 식 C-xx (S03 · S04)
  - `D_클라리_질문_규칙.md` - 언제 · 어떻게 묻나 (모든 단계)
  - `F_7종_양식/` - 00~06 · checkpoint · 구조화 데이터 양식. 팀 범위 · 규칙 · 기준값이 미리 채워져 있고 숫자 결과 · 승인 칸만 비어 있다.
- 키트 파일을 고치지 않는다. 키트를 바꾸는 것은 엔지니어의 일이다 (E8).

## E2. 이 팀의 범위 (S02에서 확인받음)
- 직접 산출(DIRECT) 8개: CI-JB · CI-CB-FIELD · CI-CB-MULTI · CI-CB-PKG · CI-CB-IRP · CI-CB-COMM · CI-TR-LADDER · CI-UG-TRENCH. 즉 **사다리 트레이 · 트렌치 · JB · 케이블** 4종류.
- 범위 밖: 계기 · IO 점수(케이블 산출의 중간값으로만 씀), Perforated 트레이, 서포트, 랙 밖 AG 사다리 → OUT_OF_SCOPE. MCC↔IRP(전기) · 벤더 패키지 내부 → OTHER_PACKAGE. F&G 검지기(P&ID에 없음) → HOLD.
- 직접 산출 8개 모두 모델 필요 범위(model_required_scope_ids)다. 3D 그림은 레이어 3개(inst_tray · inst_cable · inst_jb), 분기 케이블은 구조화 데이터에만 있고 그리지 않는다.
- 사다리 트레이 = 랙 위 트레이 + 랙 → JB 드롭 트레이(JB당 300 × 150 한 단). 사다리 트레이는 3D에 받침 구조물(랙 · 오버브리지 · 서브 랙)이 있는 곳에만 있다. 받침이 없으면 트레이를 만들지 않는다 (그림 · 물량 모두, K-TR-17).

## E3. 단계별로 할 일 · 내는 파일

| 단계 | 할 일 (키트 근거) | 내는 파일 (`F_7종_양식`을 채움) |
|---|---|---|
| S00 | 회사 지침대로 기능 확인. 추가로 키트 파일(A · B · C · D · F_7종_양식)을 끝까지 읽었는지(파일별 마지막 절 제목을 답), 작은 Python 코드 실행, 작은 HTML 생성 · 다운로드 | S00 보고, checkpoint |
| S01 | 배관 3D에서 장비 · 랙(케이블 단 EL) · 룸 읽기 (B D-03), P&ID에서 계기 · 패키지 판독 후보 (C-IN), 3D↔P&ID 장비 대조 | evidence/SOURCE_INVENTORY.csv · GAP_LIST.csv · INSTRUMENT_CANDIDATES.csv, checkpoint |
| S02 | 범위 확인 (E2, C 8절), 패키지 연결 방식 표 | **01_scope.csv**, 00_manifest.json 초안 (expected_scope_ids · model_required_scope_ids) |
| S03 | 팀 기준값을 프로젝트에 맞춰 확인 (바꾼 것만 PROJECT, 나머지 APPROVED_DEFAULT 후보) | **02_input_model_contract.json · 03_engineering_rules.json** |
| S04 | C 순서대로 코드로 계산 → 구조화 데이터 → B 방법으로 보강 3D → 자체 점검 D-90~D-99 → 사람 빨간펜 루프 | model/<원본이름>_CI_R<n>.html · .json (DELTA), evidence/(코드 · 실행 로그 · 결과 표), **04 · 06 초안** |
| S05 | 사람이 잠근 기대값과 독립 실행 대조 (코파일럿은 기대값을 만들지 않음) | **04_test_inputs.json · 05_validation.csv**, 06 checks 근거 |
| S06 | G1~G6 대조 | **00_manifest.json 확정 · 06_model_handoff.json 확정**, evidence/GATE_REPORT.md |
| S07 | 회사 지침대로 | 제출 묶음 `T1-CI_scopeRevNN_ruleRevNN/` (7종 + model/ + evidence/ + checkpoint) |

## E4. 질문 (클라리)
- `D_클라리_질문_규칙.md`를 따른다. 핵심: 먼저 스스로 확인 → 추천안 + 다른 선택 + 물량 영향 숫자 → 한 번에 최대 3건 → 답은 evidence/DECISIONS.csv와 checkpoint confirmed_decisions에 기록 → 답이 없으면 추천안으로 계산하되 '가정' 표시, 승인 전 HOLD.
- 단계마다 '꼭 묻는 것'(D 3절)과 '이상 신호'(D 4절)를 빠뜨리지 않는다.

## E5. 계산 (3D 기반)
- **물량은 3D에서 나온다**: 배관 3D에서 랙 · 장비 · 룸을 읽고, 계장 객체를 3D 좌표로 만든 뒤 그 records를 합쳐 물량을 낸다 (C 파일 0-1절 Q1~Q10). 그림과 물량이 같아야 한다.
- 물량은 `C_계장_물량_기준.md` 순서와 식으로 **코드를 실행해서** 낸다. 어림 · 다른 프로젝트 값 사용 금지. 코드 · 입력 · 출력 로그를 evidence/에 저장해 다른 사람이 같은 입력으로 같은 결과를 얻게 한다 (06 REPRODUCIBILITY).
- 계산 뒤 C 9절 상식 점검. 범위를 벗어나면 질문.
- raw · 할증(margin)은 따로 적는다.

## E6. 그리기
- `B_계장_3D_그리기_방법.md`를 따른다. 원본 보존, 레이어 3개, 멀리서도 보이게, 계장이 비킨다, 경사 없음, JB 금지 자리, object_id = 구조화 데이터 records.
- 그린 뒤 D-90~D-99 자체 점검을 실제로 하고 결과를 보고한다. 실제로 못 한 점검은 HOLD.

## E7. 사람의 빨간펜 루프 (S04 안에서 반복)
- 사람이 3D를 보고 코멘트 → 규칙 한 줄 + 왜 + 이번만/항상 (B 10절) → 다음 판 → 지난 코멘트 ✓/✗ 확인 → 반복. 판마다 지난 판 그리기 코드를 이어받아 고친다 (처음부터 다시 그리지 않음).
- 판 기록: evidence/ROUNDS.csv (판 · 날짜 · 들어간 규칙 · ✓/✗).

## E7-1. 배관 3D가 바뀌면 계장이 따라간다
- PLOT이 바뀌어 배관팀이 새 3D를 주면 새 3D가 기준이다. Q1부터 다시 계산 · 다시 그리고, 사람 결정은 대상 ID로 다시 적용(안 되면 '결정 필요'), 옛 판 대비 변화표를 낸다 (B D-05, C-IN-04). 옛 판은 보존, model_rev만 올림.

## E8. 키트를 키우는 법 (엔지니어 몫)
- '항상' 코멘트는 evidence/TEAM_RULE_PROPOSALS.md에 후보로만 적는다. 엔지니어가 승인하면 키트(B 11절 · C · A)에 옮기고 키트 Rev를 올린다. 코파일럿은 키트를 고치지 않는다.

## E9. 하지 말 것 (팀)
- 배관 3D 원본 수정 · 덮어쓰기, 다른 공종 객체 이동.
- 승인 · 기대값 잠금 · Gate 확인자를 대신 채우기 (빈칸 + DRAFT_NOT_READY 유지).
- 실제로 만들지 않은 파일 · 실행하지 않은 코드 · 하지 않은 점검을 했다고 쓰기.
- 범위를 줄여 누락을 감추기 (범위 밖도 01_scope에 OUT_OF_SCOPE · OTHER_PACKAGE · HOLD로 남긴다).

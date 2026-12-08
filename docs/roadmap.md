# 구현 로드맵

진행 방식: **얇은 수직 슬라이스 먼저**. 매체 1개로 끝까지 관통하는 MVP(Phase 1~4)를 먼저 완성한 뒤 넓힌다.

## 1. Phase별 계획과 학습 개념

| Phase | 구현 | 학습 개념 | 완료 기준 | 상태 |
|---|---|---|---|---|
| 0 | 저장소, 브리프, 설계, 요구사항 정의서 | Git 브랜치 전략, 요구사항 정의 | GitHub push | ✅ |
| 1 | Mock API 최소본 (Google형 1개, 결정적 생성기, 시나리오, API Key, 날짜 범위, `/health`, Swagger) | HTTP 메서드·상태 코드, 쿼리 파라미터, API Key 인증 헤더, OpenAPI, Pydantic 검증 | pytest 통과, Swagger 호출 | ✅ |
| 2 | Docker Compose (postgres, mock_api, n8n) + 최소 스키마 + `ops.pipeline_runs` | Compose 네트워크·서비스 이름 DNS, 볼륨, 환경변수 주입, healthcheck | `docker compose up` 한 번으로 기동 | ✅ |
| 3 | n8n WF1 최소본 (Manual + `run_date` → 수집 → raw → core → mart) | Node·Workflow, items 데이터 구조, Expression, Credential, HTTP Request / Postgres 노드, Airflow DAG와의 비교 | 같은 날짜 재실행 시 중복 0 | ✅ |
| 4 | 규칙 이상 감지 SQL + 템플릿 요약 + Slack Mock 알림 → **MVP** | Incoming Webhook 개념, 알림 멱등성, IF / Switch 분기 | 시나리오 날짜에 알림 1건, 재실행 시 중복 없음 | ✅ |
| 5 | Meta형·자사몰 추가, 표준화, Pagination, 429/500, Retry, 최근 N일 재수집, Schedule, Error Workflow | 오프셋 vs 커서 페이지네이션, 재시도·백오프·`Retry-After`, Timeout, 멱등성, 어트리뷰션 지연 | 오류 시나리오에서 재시도 또는 실패 기록·알림 | ✅ |
| 6 | KPI 마트 전체 + 정합성 검증 + 격리 | 광고 KPI 해석, 기여 매출 vs 실매출, 누락과 0 구분 | 검증 리포트, pytest / SQL 테스트 | ✅ |
| 7 | `analytics_api` LLM 요약 + 템플릿 대체 | LLM API 요청 구조, 구조화 출력(JSON 스키마), 토큰·비용, 실패 처리, 데이터 최소화 | Key 없이 동작, **동의 후** 실제 호출 | ✅ (실제 호출은 동의 대기) |
| 8 | Google Sheets(서비스 계정) + CSV 대체, 실제 Slack(선택) | Google Cloud 프로젝트, API 활성화, 서비스 계정, OAuth와의 차이, 쿼터 | **동의 후** 연결, 중복 행 없음 | ✅ CSV·WF3, 실제 Google Sheets 연결 확인 (실제 Slack은 선택·미연결) |
| 9 | MCP 서버 + Webhook Trigger 리포트 요청 | MCP 구조(tools), stdio 전송, 에이전트 도구 설계, Webhook Trigger | Claude에서 자연어 질의 데모 | ✅ 읽기 전용 MCP 도구 4개 + WF4 리포트 요청 Webhook (Claude Code 연결은 사용자 승인 후) |
| 10 | Z-score 비교, 카피 보조, (선택) 비동기 리포트 매체, 포트폴리오 문서·데모 | 통계 기반 이상 감지, 폴링 패턴 | README 데모, 포트폴리오 문서 | ⬜ |

## 2. 필수 vs 확장

| 구분 | 범위 |
|---|---|
| **필수 (MVP)** | Phase 1~4: 매체 1개로 수집 → 적재 → 마트 → 이상 감지 → 알림 E2E |
| **필수 (완성본)** | Phase 5~8: 3개 소스, 오류 처리, 정합성 검증, LLM 요약, Sheets/CSV, Slack |
| **권장 확장** | Phase 9: MCP 에이전트, Webhook 리포트 요청 (타깃 공고의 "AI 에이전트" 요건 대응) |
| **선택 확장** | Phase 10: Z-score 비교, 카피 3안 생성, 비동기 리포트 매체, 카카오톡 알림 |

## 3. 개발 환경과 사전 준비

| 항목 | 상태 | 비고 |
|---|---|---|
| Git 2.56, Python 3.12, VS Code, Node 26 | ✅ 설치됨 | |
| GitHub CLI | ✅ 설치됨 (2.106) | `gh auth login` 필요 |
| Docker Desktop 29 / Compose v5 | ✅ 설치됨 | Phase 2 전에 실행 필요, WSL2 백엔드 |
| WSL2 Ubuntu | ✅ 설치됨 | 필수는 아님 |
| Slack 워크스페이스 + Incoming Webhook | ⬜ Phase 8 (선택) | 무료. 없으면 Mock 수신기 사용 |
| Google Cloud 프로젝트 + 서비스 계정 | ✅ Phase 8 (2026-12-08 연결) | Sheets API 무료(분당 60회/서비스 계정). 없으면 CSV. 절차: [sheets_report.md §3](sheets_report.md) |
| LLM API Key | ⬜ Phase 7 (동의 후 발급) | 유료. 기본 OpenAI `gpt-6.2-sol`(요약 1회 약 $0.02~0.04), Claude로 교체 가능, 또는 Key 없이 ChatGPT(Codex) 구독으로 `LLM_PROVIDER=codex`. 없으면 템플릿 요약. 켜는 법: [llm_summary.md §3](llm_summary.md) |

## 4. 예상되는 기술적 문제와 대응

| 문제 | 대응 |
|---|---|
| 컨테이너 안에서 `localhost` 호출 실패 | 서비스 이름(`mock_api:8000`) 사용. 호스트 접근은 `host.docker.internal` |
| n8n 스케줄이 9시에 돌지 않음 | `GENERIC_TIMEZONE=Asia/Seoul`, `TZ=Asia/Seoul` 설정 |
| Windows 줄바꿈(CRLF) 때문에 컨테이너 안 셸 스크립트 실패 | `.gitattributes`로 LF 강제 |
| 재실행 시 중복 적재 | 자연키 UNIQUE + `ON CONFLICT DO UPDATE`, raw는 run_id로 구분 |
| 전환 지연으로 최근 날짜 ROAS가 낮게 잡혀 오탐 | 최근 N일 재수집, 이상 감지 시 성숙도 조건 또는 지연 보정 문서화 |
| 매체별 숫자 타입 차이(문자열·마이크로 단위) | core 표준화 SQL에서 명시적 캐스팅·단위 변환, 테스트로 고정 |
| 429 Rate Limit | n8n Retry On Fail + 대기, 페이지 크기 조정, `Retry-After` 의미 학습 |
| n8n 워크플로우 JSON에 Credential이 섞여 커밋됨 | Credential은 ID 참조만 export되는지 확인, 커밋 전 검사 |
| LLM 응답이 JSON 형식을 벗어남 | 구조화 출력 + 스키마 검증 + 템플릿 대체 |
| 비율 지표 왜곡 (평균의 평균) | 분자·분모를 합산한 뒤 나눔, 테스트 케이스로 고정 |
| Google Sheets 쿼터·행 중복 | 배치 업데이트, 복합 키 컬럼 + Append or Update |
| 비밀값 유출 | `.env`·인증 JSON을 `.gitignore`에 등록, `.env.example`만 커밋 |

# 프로젝트 브리프 (수정본 프롬프트)

> AI 기반 광고 성과 모니터링 및 업무 자동화 프로젝트
> 이 문서는 프로젝트의 요구사항 원본이다. 진행 방식·작업 원칙은 [CLAUDE.md](../CLAUDE.md)에 요약되어 있다.

## 1. 역할 및 배경

너는 데이터 엔지니어링과 AI 기반 업무 자동화에 경험이 풍부한 시니어 엔지니어이자 기술 멘토다.

나는 컴퓨터공학을 전공했고 다음 경험이 있다.

- SQL, Python 데이터 분석 / A/B 테스트, 시계열 분석, 사용자 행동 분석
- BigQuery 데이터 마트 설계 및 정합성 검증
- Tableau, Looker Studio 대시보드
- Airflow, dbt, DuckDB 기반 메달리온 아키텍처, Docker 로컬 개발 환경

이번 프로젝트의 학습 목표는 다음 영역이다. **설명은 이 영역에 집중하고, 이미 익숙한 SQL·마트 설계는 간결하게 다룬다.**

- REST API 기반 외부 서비스 데이터 수집, API 인증, 웹훅
- n8n 업무 자동화
- 광고·이커머스 데이터 처리
- LLM API의 업무 프로세스 연동, AI 에이전트(MCP)
- Google Sheets, Slack 자동화

결과물은 AI 업무 자동화·데이터 운영 직무 지원용 포트폴리오로 사용한다.

### 타깃 직무에서 요구하는 역량 (설계 판단 기준)

- 광고 매체·자사몰 데이터 수집·정제·리포팅 파이프라인, 스프레드시트·DB 동기화
- LLM으로 소재·카피 보조, 성과 분석, 반복 업무 자동화 툴 제작
- 메신저 알림·자동화 흐름, n8n/Make/Zapier, 외부 API·웹훅
- LLM API, AI 에이전트(MCP 등)로 사내 데이터와 업무 툴을 연동한 도구 제작
- 마케터·운영자 요구사항 정의 → 가벼운 툴로 빠르게 구현, **직접 테스트하며 끝까지 완성**

## 2. 프로젝트 목표

광고 매체별 성과 데이터와 자사몰 주문 데이터를 자동으로 수집·통합·가공하여 마케팅 담당자에게 일별 성과 리포트와 이상 징후 알림을 제공하고, 담당자가 자연어로 성과 데이터를 질의할 수 있는 AI 도구까지 제공한다.

가상의 업무 상황:
이커머스 기업 마케팅 담당자는 매일 오전 Google Ads, Meta Ads, 자사몰 관리자 페이지에서 전날 광고비·노출·클릭·전환·매출을 수집해 스프레드시트에 정리한다. 매체마다 데이터 구조가 달라 수작업 정제가 필요하고, 성과가 급락해도 즉시 발견하기 어렵다. 또 광고 매체의 전환 수치는 며칠에 걸쳐 갱신되기 때문에 전날 기록해 둔 숫자가 나중에 달라지기도 한다.

## 3. 기술 스택

Python, FastAPI, REST API, n8n, PostgreSQL, SQL, Docker / Docker Compose, Google Sheets API, Slack Incoming Webhook, LLM API(기본 1개 공급자 + 규칙 기반 템플릿 대체 경로), MCP(Python SDK), pytest, Git / GitHub

- Airflow 대신 n8n을 워크플로우 오케스트레이션 도구로 사용한다.
- 클라우드 인프라, Kubernetes는 사용하지 않고 로컬 실행을 우선한다.
- 라이브러리·이미지 버전은 공식 문서와 실제 설치된 버전을 기준으로 하며 **고정(pin)** 한다. `latest` 태그는 쓰지 않는다.

## 4. 핵심 설계 결정

| 결정 | 내용 | 이유 |
|---|---|---|
| 역할 분리 | **n8n = 오케스트레이션**(스케줄, API 호출, 분기, 알림 전송). **판단 로직 = SQL / Python 서비스** | 판단 로직을 pytest·SQL로 테스트할 수 있어야 함. n8n 컨테이너에는 Python 라이브러리가 없고, n8n 2.x는 Execute Command 노드가 기본 비활성화 |
| Python 실행 위치 | 이상 감지 보조, LLM 요약, CSV 출력은 별도 FastAPI 서비스 `analytics_api`로 띄우고 n8n이 HTTP로 호출 | 로컬 스크립트 실행 의존 제거, 서비스 경계가 명확 |
| Mock API의 역할 | `mock_api`는 **외부 세계**(광고 매체, 자사몰, Slack 수신기)를 흉내 냄. 내부 서비스와 섞지 않음 | 실제 외부 연동과 같은 경계를 유지 |
| ELT | n8n은 응답 원본을 raw(jsonb)로 적재하고, 표준화는 SQL(raw → core)에서 수행 | 원본 보존 → 재처리 가능, 표준화 로직 테스트 가능 |
| 기준일 | 모든 워크플로우는 `run_date` 파라미터를 받음. 스케줄 실행 시 기본값은 KST 기준 전날 | 백필, 하루 단위 재생(replay), 재현 가능한 데모 |
| 재수집 윈도우 | 매 실행마다 최근 N일(기본 7일)을 다시 수집해 UPSERT | 광고 매체 전환 수치의 사후 갱신(어트리뷰션 지연) 반영 |
| DB 분리 | 같은 PostgreSQL 인스턴스 안에서 분석 DB(`marketing`)와 n8n 메타데이터 DB(`n8n`)를 분리 | 업무 데이터와 도구 데이터의 수명·권한 분리 |
| 진행 순서 | **얇은 수직 슬라이스 먼저**: 매체 1개로 수집 → 적재 → 마트 → 이상 감지 → 알림을 한 번 관통시킨 뒤 확장 | 일찍 동작하는 결과물을 확보하고 끝까지 완성하는 것이 핵심 |

## 5. 시스템 아키텍처

데이터 처리 흐름:

1. n8n Schedule Trigger(매일 09:00 KST) 또는 Manual / Webhook Trigger(`run_date` 지정)
2. `ops.pipeline_runs`에 실행 시작 기록
3. Google Ads / Meta Ads / 자사몰 Mock API 호출 (Pagination, Retry, Timeout, 최근 N일 재수집)
4. 응답 구조 검증 (n8n Code Node: 필수 필드, 타입, 페이지 완결성)
5. raw 테이블 적재 (jsonb 원본 + 수집 메타데이터)
6. SQL 표준화 (raw → core, UPSERT)
7. SQL KPI 집계 (core → mart)
8. 데이터 정합성 검증 (실패 시 격리·로그, 실행 상태 갱신)
9. SQL 규칙 기반 이상 감지 → `mart_anomaly_alerts`
10. `analytics_api`에서 LLM 요약 (실패하거나 API Key가 없으면 템플릿 요약)
11. Google Sheets 리포트 갱신 (인증 정보가 없으면 CSV 출력)
12. Slack 알림 (신규 이상 건만, 중복 방지). 로컬에서는 Mock 수신기 사용
13. 실패 시 n8n Error Workflow → 실패 알림
14. (확장) MCP 서버를 통해 AI 에이전트가 마트를 읽기 전용으로 질의

각 단계의 역할과 데이터 흐름을 Mermaid 다이어그램으로 `docs/architecture.md`에 작성한다.

## 6. 세부 구현 요구사항

### 6.1 Mock API (`services/mock_api`)

실제 광고 계정이 없으므로 FastAPI로 Google Ads, Meta Ads, 자사몰 API와 비슷한 구조의 **학습용 가상 API**를 구현한다. 공식 API를 복제한 것이 아니라는 점을 문서에 명시한다.

엔드포인트:
- `GET /api/google-ads/campaigns`
- `GET /api/meta-ads/campaigns`
- `GET /api/store/orders`
- `GET /health`
- `POST /mock/slack/webhook` (Slack Incoming Webhook 수신기, 받은 메시지를 로그로 남기고 조회 가능하게 함)

광고 데이터 필드: 날짜, 광고 계정 ID, 캠페인 ID, 캠페인명, 광고 매체, 광고 상품, 노출, 클릭, 광고비, 구매 전환 수, 광고 기여 매출
주문 데이터 필드: 주문 ID, 주문 날짜, 상품 ID, 상품명, 주문 금액, 주문 상태, 유입 채널, UTM Source/Medium/Campaign

매체별 구조 차이는 실제 API에서 흔히 보이는 패턴을 흉내 낸다:
- Google 형: 비용을 마이크로 단위 정수(`cost_micros`)로 제공, `metrics` / `campaign` 객체로 중첩
- Meta 형: 숫자를 문자열로 제공, 구매 전환을 `actions` / `action_values` 배열(`action_type`별) 안에 제공, 커서 기반 페이지네이션
- 자사몰: 주문 단위 행, 취소·환불 상태 포함, UTM 누락·표기 불일치 일부 포함

데이터 생성 규칙:
- **결정적(deterministic) 생성**: `(seed, 날짜, 캠페인)`의 함수로 생성해 어떤 날짜를 조회해도 같은 값이 나오게 한다. 최소 90일 분량.
- 요일 효과, 캠페인별 성과 차이, 프로모션 효과, 광고비 증가, 전환율 감소를 반영한다.
- **알려진 날짜에 이상 시나리오를 심는다** (예: 특정 일자 Meta 캠페인 ROAS 급락). 시나리오는 설정 파일로 관리하고 문서화한다.
- **전환 지연 시뮬레이션**: `as_of` 파라미터(기본값은 현재 시각) 기준으로, 최근 날짜의 전환·기여 매출은 아직 일부만 집계된 상태로 응답한다.

기능: 날짜 범위 파라미터, API Key 인증, Pagination, 잘못된 요청 오류 응답, HTTP 429(`Retry-After` 포함)·500을 재현하는 시나리오(요청 파라미터 또는 설정으로 발생), Swagger 명세.
각 기능을 구현할 때 REST API에서 그 기능이 왜 필요한지 설명한다.

### 6.2 PostgreSQL (`database/`)

스키마: `raw`, `core`, `mart`, `ops`

- raw: `raw_google_ads`, `raw_meta_ads`, `raw_store_orders` (원본 jsonb, run_id, 수집 시각, 요청 파라미터)
- core: `fact_ad_performance`, `fact_orders`, `dim_campaigns`
- mart: `mart_daily_campaign_kpi`, `mart_daily_channel_kpi`, `mart_daily_store_kpi`, `mart_anomaly_alerts`
- ops: `pipeline_runs`(실행 단위 상태, 기준일, 매체, 행 수, 오류), `data_quality_results`(검증 결과), `quarantine_records`(오류 데이터 격리), `notification_log`(알림 발송 이력, 중복 방지용)

각 테이블의 목적, Granularity, PK/UK, 주요 컬럼, 관계, 중복 처리 방식을 `docs/data_dictionary.md`에 간결하게 정리하고, ERD는 Mermaid로 작성한다. 재실행 멱등성은 UPSERT(`ON CONFLICT`)로 보장한다.

### 6.3 n8n 워크플로우 (`n8n/workflows/`)

- WF1 수집·적재: Manual / Schedule Trigger → `run_date` 결정 → HTTP Request(내장 Pagination, Retry On Fail, Timeout) → Code Node(검증) → Postgres(raw 적재) → Postgres(표준화·집계·검증 SQL 실행)
- WF2 분석·리포팅: 이상 감지 → `analytics_api` 요약 → Sheets/CSV → Slack
- WF-Error: Error Trigger → 실패 기록 → 실패 알림
- (확장) WF-Webhook: Webhook Trigger로 특정 날짜 리포트를 요청받아 실행

설명할 내용: Node·Workflow 개념, 노드 간 데이터 전달(items 구조), Expression, Credential 관리, HTTP Request / Postgres 노드 설정, Airflow DAG와의 차이, Code Node와 일반 Node를 언제 쓰는지.
Import용 JSON을 제공하되, 사용자가 웹 UI에서 직접 구성·수정할 수 있도록 노드별 설정 방법을 `docs/n8n_guide.md`에 작성한다. `GENERIC_TIMEZONE=Asia/Seoul`을 설정한다.

### 6.4 KPI 집계

Impression, Click, CTR, CPC, CPM, CVR, CPA, ROAS, Revenue, AOV의 공식과 마케터의 해석 방법을 `docs/marketing_metrics.md`에 정리한다.
- 비율 지표는 집계된 분자 / 분모로 계산한다(행 단위 비율의 평균 금지).
- 분모가 0이면 NULL로 처리하고 그 의미를 명시한다.
- 매체 기여 매출과 자사몰 실제 매출은 별개로 관리한다(매체 간 중복 기여 가능성). 무조건 합산하지 않는다.

### 6.5 데이터 정합성 검증

PK/UK 중복, 필수 컬럼 NULL, 음수 광고비·노출, 클릭이 노출보다 많은 경우, 원본 대비 적재 행 수, 원본 대비 집계 광고비, 날짜별 누락, 같은 날짜 재실행 시 중복 적재 여부를 검증한다.
- 실패 데이터는 `ops.quarantine_records`로 격리하고 결과는 `ops.data_quality_results`에 기록한다.
- **누락**(`pipeline_runs`에 성공 기록이 없거나 행이 없는 경우)과 **실제 성과 0**(성공한 수집에서 0이 보고된 경우)을 구분한다.
- pytest와 SQL 기반 테스트를 작성하고 실행 결과를 기록한다.

### 6.6 이상 감지 (SQL)

대상 지표: ROAS, CPA, CTR, CVR, 광고비, 광고 기여 매출. 평가일 성과를 **평가일을 제외한** 직전 7일과 비교한다.
규칙(학습용 임계값이며 보편적인 업무 기준이 아님을 명시): ROAS 30% 이상 감소, CPA 30% 이상 증가, 광고비 50% 이상 증가, CVR 20% 이상 감소.
- 최소 광고비, 최소 클릭 수, 기준 기간 데이터 확보 일수 조건으로 데이터가 적은 캠페인의 불필요한 알림을 막는다.
- 전환 지연 때문에 최근 날짜의 전환 지표가 낮게 잡힐 수 있으므로, 그 영향을 문서에 설명하고 대응한다.
- (확장) 표준편차 / Z-score 방식을 구현하고, 심어 둔 시나리오 기준으로 규칙 기반 방식과 탐지 결과를 비교한다.

### 6.7 LLM 요약 (`services/analytics_api`)

입력: 매체, 캠페인명, 이상 지표, 평가일 값, 기준 기간 값, 변화율, 관련 지표 변화
출력(JSON 스키마로 강제): 요약, 관측된 주요 변화, 원인 가설, 추가 확인 지표, 권장 확인 사항

원칙:
- KPI 계산과 이상 판단은 SQL / Python이 수행하고, LLM은 해석과 문장화만 한다.
- 관측된 사실과 가설을 구분하고, 데이터로 확인되지 않은 원인을 단정하지 않는다.
- 개인정보와 인증 정보는 LLM에 보내지 않는다(전송 필드 화이트리스트).
- 공급자 SDK의 구조화 출력 기능을 쓰고, 응답을 스키마로 검증한다. 실패하면 템플릿 요약으로 대체한다.
- API Key가 없어도 템플릿 요약으로 전체 흐름이 동작해야 한다.
- (확장) 이상 캠페인에 대한 대체 광고 카피 3안 생성(소재·카피 보조). 생성물은 담당자 검토용 초안으로만 표시한다.

### 6.8 Google Sheets

시트: Daily Summary, Channel Performance, Campaign Performance, Anomaly Alerts (각 컬럼은 원본 요구사항과 동일)
- 인증은 **서비스 계정**을 기본으로 한다(대상 시트를 서비스 계정 이메일에 공유). 설정 절차를 문서화한다.
- 중복을 막기 위해 복합 키 컬럼(예: `date|campaign_id`)을 두고 n8n의 "Append or Update Row"로 갱신한다.
- 인증 정보가 없으면 `analytics_api`의 CSV 출력(`output/sample_reports/`)으로 대체한다.

### 6.9 Slack 알림

이상 발생 일자, 매체·캠페인, 지표, 기준값과 현재값, 변화율, AI 요약, 추가 확인 사항을 포함한다.
- 이상이 감지된 경우에만 보내고, (날짜, 캠페인, 지표) 기준으로 `ops.notification_log`를 통해 중복 발송을 막는다.
- 로컬에서는 `mock_api`의 Slack 수신기로 테스트한다. 실제 Slack Webhook은 동의를 받은 뒤 연결한다.

### 6.10 AI 에이전트 (MCP 서버, 권장 확장)

`services/mcp_server`: mart 스키마를 **읽기 전용 DB 계정**으로 조회하는 MCP 서버.
- 도구 예: `get_channel_kpi(start, end)`, `get_campaign_kpi(campaign, start, end)`, `get_anomalies(date)`, `get_pipeline_status(date)`
- 임의 SQL 실행 도구는 두지 않는다. 파라미터 검증, 조회 행 수 제한, 개인정보 컬럼 제외.
- Claude Desktop / Claude Code에 연결해 "어제 Meta ROAS가 왜 떨어졌는지 확인해 줘" 같은 질의 데모를 만든다.

### 6.11 (선택 확장) 비동기 리포트형 매체

국내 일부 광고 API처럼 "리포트 작업 생성 → 상태 폴링 → 파일 다운로드" 방식의 세 번째 Mock 매체를 추가하고 n8n의 Wait / Loop로 처리한다.

### 6.12 Docker 실행 환경

서비스: `postgres`, `mock_api`, `analytics_api`, `n8n` (확장: `mcp_server`는 로컬 프로세스 또는 컨테이너)
- 서비스 간 통신은 Compose 네트워크의 서비스 이름(예: `http://mock_api:8000`)으로 한다. 컨테이너 안의 `localhost`는 자기 자신이라는 점을 설명한다.
- 제공 파일: `docker-compose.yml`, 서비스별 `Dockerfile` / `requirements.txt`, `.env.example`, `.gitignore`, DB 초기화 SQL
- 비밀값은 환경변수나 n8n Credential로 관리하고 하드코딩하지 않는다. 실제 외부 서비스 인증 정보는 임의로 만들지 않는다.
- PostgreSQL과 n8n 데이터는 Volume으로 유지한다. 이미지 태그를 고정한다.

## 7. 진행 순서 (수직 슬라이스 우선)

| Phase | 내용 | 완료 기준 |
|---|---|---|
| 0 | 저장소·문서·요구사항 정의서·전체 설계 | GitHub에 push, 설계 문서 검토 |
| 1 | Mock API 최소본: Google형 매체 1개, 결정적 데이터 생성기(90일 + 시나리오), API Key, 날짜 범위, `/health`, Swagger | pytest 통과, Swagger에서 호출 확인 |
| 2 | Docker Compose(postgres, mock_api, n8n) + DB 스키마 최소본(raw/core/mart 1개씩 + `ops.pipeline_runs`) | `docker compose up` 한 번으로 기동 |
| 3 | n8n WF1 최소본: Manual Trigger + `run_date` → 수집 → raw → core → mart | 같은 날짜 재실행 시 중복 0건 |
| 4 | 규칙 이상 감지 SQL + 템플릿 요약 + Slack Mock 알림 → **첫 E2E 완성 (MVP)** | 심어 둔 시나리오 날짜에 알림 1건, 재실행 시 중복 알림 없음 |
| 5 | 확장 수집: Meta형·자사몰, 매체별 표준화 차이, Pagination, 429/500·Retry, 최근 N일 재수집, Schedule Trigger, Error Workflow | 오류 시나리오에서 재시도 후 성공 또는 실패 기록·알림 |
| 6 | KPI 마트 전체 + 정합성 검증(pytest, SQL 테스트, 격리) | 검증 리포트, 누락과 0 구분 |
| 7 | LLM 요약(`analytics_api`, 구조화 출력, 대체 경로) | **과금 동의 후** 실제 호출. Key 없이도 동작 |
| 8 | Google Sheets(서비스 계정) + CSV 대체, 실제 Slack 연결(선택) | **동의 후** 실제 연결, 재처리 시 중복 행 없음 |
| 9 | MCP 서버(AI 에이전트) + Webhook Trigger 리포트 요청 | Claude에서 자연어 질의 데모 |
| 10 | 확장(Z-score 비교, 카피 보조, 비동기 리포트 매체) + 포트폴리오 문서·데모 | README 데모 GIF, 포트폴리오 문서 |

## 8. 진행 원칙

1. 각 Phase를 순서대로 구현한다. 한 번에 모든 코드를 만들지 않는다.
2. 구현 전에 그 Phase의 목적과 필요한 개념을 설명한다.
3. 새 기술·라이브러리를 쓸 때는 도입 이유를 설명한다.
4. 코드를 실제 디렉터리에 만들고 실행하며, Phase마다 테스트한다.
5. 오류가 나면 원인과 해결 과정을 설명하고 `docs/troubleshooting.md`에 기록한다.
6. Phase가 끝나면 사용자가 직접 확인·실습할 과제를 제시하고, 학습을 확인한 뒤 다음 Phase로 넘어간다.
7. 기존 파일을 수정할 때는 변경 내용과 이유를 설명한다.
8. 환경: Windows 11, VS Code, Docker Desktop(WSL2 백엔드), Git Bash / PowerShell.
9. 실제 외부 서비스로 데이터를 보내거나 과금이 발생하는 API를 호출하기 전에는 필요한 설정과 비용을 설명하고 동의를 받는다.
10. 불필요하게 복잡한 설계 패턴이나 라이브러리를 들이지 않는다.
11. Git: Phase 단위로 작업 브랜치를 만들고 의미 있는 단위로 커밋한 뒤 main에 병합한다. 비밀값은 커밋하지 않는다.

## 9. 최종 결과물

- 정상 동작하는 Mock API, `analytics_api`, Docker Compose 환경
- PostgreSQL 스키마, 데이터 마트, KPI 집계 SQL, 정합성 검증 로직
- Import 가능한 n8n 워크플로우 JSON과 노드별 구성 가이드
- 이상 감지(규칙 기반, 확장: Z-score 비교), LLM 요약(대체 경로 포함)
- Google Sheets 연동(CSV 대체), Slack 알림(Mock 수신기 포함)
- MCP 기반 AI 에이전트 도구 (권장 확장)
- 외부 인증 없이 실행 가능한 로컬 데모 시나리오 (`run_date` 재생)
- 자동화 테스트와 실행 결과, 아키텍처·ERD·데이터 명세서, 설치 가이드, 장애 사례
- 요구사항 정의서 (`docs/requirements.md`)
- 포트폴리오 설명: 배경, 업무 문제, 아키텍처, 기술 선정 이유, 구현 과정, 정합성 보장 방식, 자동화 전후 프로세스 비교, AI 활용 과정, 한계와 개선 방향

정직성 원칙: 실제 기업 데이터나 실제 광고 API를 쓰지 않았다는 한계를 명확히 적는다. 업무 시간 절감 같은 성과는 직접 측정한 결과가 없으면 쓰지 않는다. 대신 구조적 변화(수작업 단계 수, 사람이 직접 해야 하는 단계)나 실제로 측정한 값(파이프라인 실행 시간 등)만 기술한다.

# 시스템 아키텍처

> 이 프로젝트의 광고 매체·자사몰 API는 **학습용 가상 API(Mock)** 다. 공식 Google Ads / Meta Marketing API를 복제한 것이 아니며, 실제 API에서 흔히 보이는 구조적 특징만 흉내 낸다.

## 1. 전체 구성

```mermaid
flowchart LR
    subgraph EXT["외부 세계 (mock_api, 실제 환경에서는 외부 서비스)"]
        GA["Google Ads형 API<br/>cost_micros, 중첩 구조"]
        MA["Meta Ads형 API<br/>문자열 숫자, actions 배열, 커서 페이지"]
        ST["자사몰 주문 API<br/>주문 단위, UTM"]
        SLK["Slack Webhook 수신기"]
    end

    subgraph ORCH["n8n (오케스트레이션)"]
        T["Schedule 09:00 KST<br/>Manual<br/>run_date"]
        WH["WF4 리포트 요청<br/>Webhook (X-Report-Token)"]
        WF0["WF0 일일 파이프라인<br/>(오케스트레이터)"]
        WF1["WF1 수집·적재 ×3<br/>Google / Meta / 자사몰"]
        WF2["WF2 이상 감지·알림"]
        WF3["WF3 리포트 갱신"]
        WFE["WF9 Error Workflow"]
    end

    subgraph DB["PostgreSQL: marketing DB"]
        RAW[("raw<br/>jsonb 원본")]
        CORE[("core<br/>표준화 fact/dim")]
        MART[("mart<br/>KPI, anomaly")]
        OPS[("ops<br/>runs, DQ, 격리, 알림 이력")]
    end

    AN["analytics_api<br/>LLM 요약 / 템플릿 대체<br/>CSV 출력"]
    LLM["LLM API<br/>(동의 후 사용)"]
    GS["Google Sheets<br/>(동의 후 사용)"]
    MCP["MCP 서버 (stdio)<br/>읽기 전용 도구 4개"]
    AG["Claude Code / Desktop"]
    CALLER["호출자<br/>curl·다른 시스템"]

    T --> WF0
    WF0 --> WF1
    WF1 -- "HTTP + API Key / Bearer<br/>pagination, retry" --> GA & MA & ST
    WF1 --> RAW
    RAW -- "SQL 표준화 UPSERT" --> CORE
    CORE -- "SQL 집계" --> MART
    WF1 --> OPS
    WF0 --> WF2
    WF2 -- "이상 감지 SQL" --> MART
    WF2 -- HTTP --> AN
    AN -.-> LLM
    WF0 --> WF3
    WF3 -- "mart.report_sheets" --> MART
    WF3 -- "HTTP (CSV)" --> AN
    WF3 -. "서비스 계정 (켠 경우)" .-> GS
    WF2 -- "신규 이상만" --> SLK
    WF2 --> OPS
    WF1 -. "실패" .-> WFE
    WFE --> OPS
    WFE --> SLK
    MART -- "marketing_reader<br/>읽기 전용" --> MCP
    MCP <-- "JSON-RPC" --> AG
    CALLER -- "POST /webhook/report-request" --> WH --> WF3
```

## 2. 처리 단계

| # | 단계 | 실행 위치 | 산출물 | 실패 시 |
|---|---|---|---|---|
| 1 | Trigger, `run_date` 결정 (기본: KST 전날) | n8n | run_date, 재수집 구간 `[run_date-6, run_date]` | - |
| 2 | 실행 시작 기록 | n8n → Postgres | `ops.pipeline_runs` (status=running) | - |
| 3 | 매체별 API 호출 | n8n HTTP Request | 페이지별 응답 | Retry(429/5xx), 최종 실패 시 status=failed + 알림 |
| 4 | 응답 구조 검증 | n8n Code Node | 필수 필드·타입·페이지 완결성 확인 | 해당 매체 실패 처리 |
| 5 | raw 적재 | n8n Postgres | `raw.*` (payload jsonb, run_id) | - |
| 6 | 표준화 | SQL | `core.fact_ad_performance`, `core.fact_orders`, `core.dim_campaigns` | 규칙 위반 행 → `ops.quarantine_records` |
| 7 | KPI 집계 | SQL | `mart.mart_daily_*_kpi` | - |
| 8 | 정합성 검증 | SQL `ops.run_quality_checks` (+ pytest) | `ops.data_quality_results`, `pipeline_runs.dq_status` | error → 실행 실패(WF9 알림), 그날 이상 감지 보류 / warn → 진행, Slack 품질 경고 |
| 9 | 이상 감지 | SQL | `mart.mart_anomaly_alerts` | - |
| 10 | 요약 생성 | analytics_api | 구조화 JSON 요약 → `ops.ai_summaries` | LLM 실패 / Key 없음 → 템플릿 요약, analytics_api 장애 → SQL 문장 ([llm_summary.md](llm_summary.md)) |
| 11 | 리포트 갱신 (WF3) | SQL `mart.report_sheets` → analytics_api CSV, (켠 경우) n8n Google Sheets | 시트 4종: CSV는 항상, Sheets는 선택. 최근 7일을 키 기준 덮어쓰기 | Sheets 꺼짐·미설정 → CSV만 ([sheets_report.md](sheets_report.md)) |
| 12 | 알림 | n8n HTTP → Slack Webhook | 신규 이상 건 메시지 | `ops.notification_log`로 중복 방지 |
| (요청 시) | 리포트 요청 (WF4) | n8n Webhook → WF3 | 지정 날짜의 시트 4종 | 토큰 오류 403, 본문 오류 400(WF3 미실행), WF3 실패 500 ([mcp_server.md §5](mcp_server.md)) |
| (질의 시) | AI 에이전트 조회 | MCP 서버(호스트, stdio) → `marketing_reader` | 채널·캠페인 KPI, 이상 징후, 수집 상태 | 입력 오류·DB 장애 → 도구 오류 메시지(`isError`) ([mcp_server.md](mcp_server.md)) |

## 3. 컨테이너와 네트워크

```mermaid
flowchart TB
    subgraph HOST["Windows 호스트 (브라우저, VS Code, Claude)"]
        B["localhost:5678 n8n UI<br/>localhost:8000/docs Mock API Swagger<br/>localhost:8001/docs analytics_api (Phase 7)<br/>localhost:5442 Postgres (호스트 포트)"]
        MS["MCP 서버 (Phase 9)<br/>Claude Code/Desktop의 자식 프로세스"]
    end
    subgraph NET["docker compose 네트워크"]
        N["n8n :5678"]
        M["mock_api :8000"]
        A["analytics_api :8001"]
        P["postgres :5432<br/>DB: marketing, n8n"]
    end
    B --> N & M & A & P
    N -- "http://mock_api:8000" --> M
    N -- "http://analytics_api:8001" --> A
    N -- "postgres:5432" --> P
    A -- "postgres:5432" --> P
    MS -- "127.0.0.1:5442<br/>marketing_reader" --> P
```

- MCP 서버만 컨테이너가 아니라 **호스트**에서 돈다. Host(Claude)가 stdio로 직접 띄워야 하기 때문이다. 그래서 DB에는 호스트 포트(5442)로 붙는다.
- 컨테이너끼리는 **서비스 이름**으로 통신한다. n8n 안에서 `localhost:8000`을 부르면 n8n 컨테이너 자기 자신을 가리키므로 실패한다 (Phase 2에서 `Connection refused`로 확인).
- **호스트 포트와 컨테이너 포트는 다르다.** 내 PC에서 Postgres에 접속할 때는 `localhost:5442`, 컨테이너끼리는 `postgres:5432`. 5432는 다른 프로젝트가 쓰고 있어 호스트 쪽만 5442로 바꿨다(`.env`의 `POSTGRES_HOST_PORT`).
- 모든 포트는 `127.0.0.1`에만 바인딩해 같은 네트워크의 다른 PC에서는 접근할 수 없다.
- 볼륨: `postgres_data`, `n8n_data`. 컨테이너를 다시 만들어도 데이터와 워크플로우가 유지된다.
- 같은 Postgres 인스턴스 안에서 업무 DB(`marketing`)와 n8n 메타데이터 DB(`n8n`)를 분리하고, 계정도 따로 둔다(MCP용 읽기 전용 계정 포함).

## 4. 핵심 설계 결정과 이유

| 결정 | 대안 | 선택 이유 |
|---|---|---|
| 판단 로직은 SQL / FastAPI, n8n은 흐름만 | n8n Code Node에 모두 구현 | pytest로 테스트 가능, 재사용 가능, n8n 2.x는 Execute Command 노드가 기본 비활성화 |
| ELT (raw jsonb 보존) | n8n에서 변환 후 core에 바로 적재 | 원본이 남아 있어 표준화 로직이 바뀌어도 재처리 가능, 매체 응답 변경 추적 |
| `run_date` + 최근 7일 재수집 | 전날만 수집 | 광고 매체 전환은 며칠에 걸쳐 갱신됨. 재수집 + UPSERT로 최신 값 유지 |
| 결정적 Mock 데이터 | 매번 랜덤 생성 | 같은 날짜는 항상 같은 값 → 테스트·데모 재현 가능 |
| LLM 공급자 1개 + 템플릿 대체 | 3개 공급자 동시 지원 | 키 없이도 전체 흐름이 동작, 복잡도 최소화. 공급자 교체 지점만 분리 |
| Sheets는 서비스 계정 | OAuth2 | 로컬 환경에서 리다이렉트·토큰 갱신 문제 없음. 시트 공유만 하면 됨 |
| MCP는 고정된 도구만 제공 | 임의 SQL 실행 도구 | 읽기 전용, 파라미터 검증, 개인정보 차단 → 안전한 에이전트 연동 |

## 5. 디렉터리 구조

원본 브리프의 구조에서 `services/` 아래로 서비스를 모으고, `analytics_api`·`mcp_server`·`ops` 스키마를 추가했다. 이유: Python 실행 위치를 명확히 하고(§4) 서비스별 Dockerfile을 독립시키기 위해서다.

```
pipeline/                      # GitHub: marketing-automation
├─ CLAUDE.md, README.md, docker-compose.yml, .env.example, .gitignore, .gitattributes
├─ services/
│  ├─ mock_api/                # 외부 세계: 광고 매체·자사몰·Slack 수신기
│  │  ├─ app/ (main.py, routes/, schemas/, data_generator/)
│  │  ├─ tests/, Dockerfile, requirements.txt
│  ├─ analytics_api/           # 내부: LLM 요약, 템플릿 대체, CSV 출력
│  └─ mcp_server/              # AI 에이전트용 읽기 전용 MCP 도구 (호스트 .venv에서 stdio로 실행, Phase 9)
├─ database/
│  ├─ init/                    # DB·계정·스키마 생성
│  ├─ raw/  core/  marts/  ops/
│  └─ validation/              # 정합성 검증 SQL
├─ n8n/workflows/              # Import용 JSON
├─ tests/                      # 통합 테스트 (DB, E2E)
├─ docs/
└─ output/sample_reports/, output/sample_alerts/
```

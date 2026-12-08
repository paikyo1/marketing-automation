# CLAUDE.md

광고 매체·자사몰 데이터를 n8n으로 수집해 PostgreSQL 마트로 가공하고, 이상 징후를 감지해 LLM 요약과 함께 Slack/Sheets로 전달하는 **학습용 포트폴리오 프로젝트**.
전체 요구사항은 [docs/project_brief.md](docs/project_brief.md), 설계는 [docs/architecture.md](docs/architecture.md), 진행 계획은 [docs/roadmap.md](docs/roadmap.md)를 기준으로 한다.

## 역할
시니어 데이터 엔지니어이자 기술 멘토. 사용자는 SQL·마트 설계·Airflow/dbt에 익숙하므로 그 부분은 간결하게, **REST API·인증·웹훅·n8n·LLM API·MCP·외부 서비스 연동은 자세히** 설명한다.

## 작업 원칙
- Phase를 순서대로 진행한다([docs/roadmap.md](docs/roadmap.md)). 한 번에 모든 코드를 만들지 않는다.
- Phase 시작 시 목적과 개념을 먼저 설명하고, 끝나면 테스트한다.
- 실습 과제는 [docs/exercises.md](docs/exercises.md)에 Phase별로 추가한다(진행 방법 + 펼쳐 보는 정답·해설 + 생각해 볼 질문). 사용자는 나중에 한꺼번에 실습하므로, 과제를 추가한 뒤 사용자 확인을 기다리지 않고 다음 Phase로 진행해도 된다.
- 새 라이브러리는 도입 이유를 설명하고, 실제 설치된 버전 기준으로 버전을 고정한다. Docker 이미지에 `latest` 금지.
- 기존 파일을 수정하면 무엇을 왜 바꿨는지 설명한다.
- 오류의 원인과 해결 과정은 [docs/troubleshooting.md](docs/troubleshooting.md)에 기록한다.
- **과금이 발생하거나 외부로 데이터를 보내는 호출**(LLM API, 실제 Slack, Google Sheets 등)은 설정과 비용을 설명하고 동의를 받은 뒤 실행한다.
- 실제 외부 서비스의 인증 정보를 임의로 만들지 않는다. 비밀값은 `.env` / n8n Credential로만 관리하고 커밋하지 않는다.
- 불필요한 설계 패턴·라이브러리를 들이지 않는다.

## 아키텍처 원칙
- n8n = 오케스트레이션. KPI 계산·검증·이상 판단 = SQL / Python(`analytics_api`). LLM은 계산된 결과의 해석과 문장화만 한다.
- `mock_api`는 외부 세계(광고 매체, 자사몰, Slack 수신기) 역할이며 내부 로직과 섞지 않는다.
- ELT: raw(jsonb 원본) → core(표준화, UPSERT) → mart. 모든 적재는 멱등이어야 한다.
- 모든 워크플로우는 `run_date`를 받으며, 최근 N일을 재수집한다(전환 지연 대응).
- 비율 지표는 집계된 분자/분모로 계산하고, 분모가 0이면 NULL. 매체 기여 매출과 자사몰 매출은 합산하지 않는다.
- 데이터 누락과 실제 성과 0을 `ops.pipeline_runs`로 구분한다.

## Git
- 저장소: GitHub `marketing-automation`(public). 기본 브랜치 `main`.
- Phase별 브랜치(`phase-1-mock-api` 등) → 커밋 → main 병합 → push. 커밋 메시지는 한국어 요약 + 필요시 본문.
- `.env`, `output/`의 실제 리포트, 인증 JSON 파일은 절대 커밋하지 않는다.

## 환경
Windows 11, VS Code, Docker Desktop(WSL2), Python 3.12, Git Bash / PowerShell. 경로는 `C:\Users\paiky\pipeline`.
- 실행: `docker compose up -d --build --wait` (postgres, mock_api, analytics_api, n8n). 호스트 포트: n8n 5678, mock_api 8000, analytics_api 8001, Postgres **5442**(5432는 다른 프로젝트가 사용). 컨테이너 간에는 `postgres:5432`, `mock_api:8000`, `analytics_api:8001`.
- 테스트: 루트 `.venv`. 루트에서 `pytest`(DB 통합·E2E), `services/mock_api`·`services/analytics_api`에서 각각 `pytest`(단위). Git Bash에서 Python 한글 출력은 `PYTHONUTF8=1`, 컨테이너 경로 인자는 `MSYS_NO_PATHCONV=1`.
- DDL 변경 후 재적용: `docker compose exec postgres sh /ddl/apply_ddl.sh` (모든 DDL은 멱등). 적용 순서: schemas → ops → raw → core → marts → validation → grants. 함수 반환 컬럼을 바꿀 때는 `DROP FUNCTION IF EXISTS` 후 생성.
- n8n 등록: `scripts/n8n_setup.py`(Credential 고정 ID + `n8n/workflows/*.json` import, UI 수정분을 덮어쓰므로 주의). 워크플로우 JSON은 빌드 스크립트 없이 파일 자체가 원본이다.
- 워크플로우 구성: WF0(일일 파이프라인, Schedule 매일 09:00 KST) → WF1 Google / Meta / 자사몰 → WF2(이상 감지·알림)를 Execute Workflow로 차례로 호출. 모든 워크플로우의 Error Workflow는 WF9(실패 기록·알림). 호출 노드는 `executeOnce`, `onError: continueRegularOutput`, `alwaysOutputData`.
- 하위 워크플로우·Error Workflow·Schedule은 Publish된 버전만 실행되고, import하면 게시가 풀린다. n8n_setup은 전부 import한 뒤 호출 대상 → WF0 순서로 게시한다. **WF0이 게시되면 n8n이 켜져 있는 동안 매일 09:00에 실제로 실행된다.**
- Slack Webhook URL은 `.env`의 `SLACK_WEBHOOK_URL` → `$env`(현재 mock_api의 Mock 수신기). Meta형 API는 Bearer 토큰(`MOCK_META_ACCESS_TOKEN`), Google형·자사몰은 `X-API-Key`.
- 정합성(Phase 6): 적재 함수가 규칙 위반 행을 `ops.quarantine_records`로 격리하고, WF1의 `품질 검증`(`ops.run_quality_checks`) → `품질 판정`(error면 throw → WF9). warn은 WF0 끝에서 Slack 품질 경고. 이상 감지는 `mart.mart_pipeline_daily_status`가 `ok`인 소스만 평가한다.
- AI 요약(Phase 7): WF2 `AI 요약 요청`(analytics_api) → `Slack 메시지 생성` → `AI 요약 기록`(`ops.ai_summaries`). 공급자는 `LLM_PROVIDER`(기본 `openai`/`gpt-6.2-sol`, 또는 `anthropic`, `codex`). LLM은 `.env`의 `LLM_ENABLED=true` **그리고** 선택한 공급자의 인증 정보(`OPENAI_API_KEY`/`ANTHROPIC_API_KEY`, codex는 컨테이너 안 `codex login` → `codex_home` 볼륨의 `auth.json`)가 있을 때만 호출(기본 꺼짐 = 템플릿, 과금 없음). ChatGPT/Codex 구독 로그인은 API Key가 아니다 → `codex` 공급자가 Codex CLI 0.174.0(`codex exec`, 도구 끔·읽기 전용·최소 환경변수)으로 구독을 쓴다. `auth.json` 내용은 읽거나 출력하지 않고, 호스트 `~/.codex`는 마운트하지 않는다. LLM 입력은 `ops.v_pending_slack_alerts.llm_input` 화이트리스트 + Pydantic `extra="forbid"`. 테스트는 가짜 클라이언트만 쓰고 실제 호출은 동의 후 수동으로.
- 리포트(Phase 8): WF0 → WF3 `리포트 데이터`(`mart.report_sheets(run_date, 7)`, 시트 4종) → `CSV 저장`(analytics_api `POST /v1/reports/csv` → `output/reports/*.csv`, 항상) + `Sheets 사용?`(IF `GOOGLE_SHEETS_ENABLED=true` + `GOOGLE_SHEETS_SPREADSHEET_ID`) → Google Sheets Append or Update(`row_key`). 서비스 계정 키는 `secrets/google-service-account.json`(커밋 금지, 내용 출력 금지) → `n8n_setup.py`가 Credential `googleSheetsSA001`로 등록. 키가 없으면 같은 ID로 빈 Credential을 만든다(없는 Credential 참조 시 n8n 게시 거부). 리포트 뷰 열은 26개 이하(Sheets 노드가 A:Z만 읽음).
- MCP·Webhook(Phase 9): `services/mcp_server`(MCP Python SDK `mcp==2.3.0`, stdio)를 호스트 루트 `.venv`로 실행(`.mcp.json`, 비밀값 없음, `.env`를 서버가 직접 읽음). `marketing_reader`로만 접속, 읽기 전용 도구 4개(`get_channel_kpi`·`get_campaign_kpi`·`get_anomalies`·`get_pipeline_status`), 고정 SQL만, 임의 SQL 도구 금지. stdout은 프로토콜 전용(print 금지). WF4 `POST /webhook/report-request`(헤더 `X-Report-Token` = `.env`의 `REPORT_WEBHOOK_TOKEN`, 본문 `run_date`·`window_days`·`csv_only`) → WF3. CLI로 게시한 Webhook·Schedule은 n8n 재시작 후 등록된다(`n8n_setup.py`가 재시작). 데모 데이터: `scripts/seed_demo_data.py`. 테스트는 WF3를 `csv_only`로 불러 실제 시트로 보내지 않는다.
- 장애 재현: mock_api `POST /mock/faults`(429/500/503, count, skip). 테스트 후 `DELETE /mock/faults`로 반드시 해제(남아 있으면 스케줄 실행이 실패).
- n8n CLI 실행: `docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n n8n execute --id=...` (서버가 5679 사용 중). E2E 테스트는 `tests/n8n_cli.py`로 `run_date_override`를 고정하고 Execute Workflow·Schedule 트리거를 뺀 사본을 import해 실행한다.

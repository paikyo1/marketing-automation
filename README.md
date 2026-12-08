# Marketing Automation Pipeline

광고 매체(Google Ads형, Meta Ads형)와 자사몰 주문 데이터를 **n8n**으로 매일 자동 수집하고, **PostgreSQL** 마트에서 KPI를 집계·검증한 뒤, 이상 징후가 감지되면 **LLM 요약**과 함께 **Slack**과 **Google Sheets**로 전달하는 업무 자동화 프로젝트입니다.

> ⚠️ 이 프로젝트는 학습·포트폴리오용입니다. 광고 매체·자사몰 API는 실제 API를 복제한 것이 아닌 **가상(Mock) API**이며, 모든 데이터는 결정적으로 생성된 가상 데이터입니다.

## 해결하려는 업무 문제

마케팅 담당자가 매일 아침 매체별 관리자 화면에서 전날 성과를 내려받아 스프레드시트로 정리하는 작업은
- 매체마다 데이터 구조와 단위가 달라 수작업 정제가 필요하고,
- 성과 급락을 사람이 눈으로 찾아야 하며,
- 광고 매체 전환 수치가 며칠에 걸쳐 바뀌는 것을 반영하기 어렵습니다.

자세한 내용: [요구사항 정의서](docs/requirements.md)

## 아키텍처

```mermaid
flowchart LR
    S["n8n Schedule<br/>09:00 KST"] --> C["수집<br/>Mock API 3종"]
    C --> R[("raw")] --> K[("core")] --> M[("mart")]
    M --> V["정합성 검증"] --> A["이상 감지 SQL"]
    A --> L["LLM 요약<br/>(템플릿 대체)"]
    L --> G["Google Sheets / CSV"]
    L --> SL["Slack 알림"]
    M --> MCP["MCP 서버 → AI 에이전트"]
```

상세: [architecture.md](docs/architecture.md)

## 진행 상황

| Phase | 내용 | 상태 |
|---|---|---|
| 0 | 저장소, 설계, 요구사항 정의 | ✅ |
| 1 | Mock API (Google Ads형) | ✅ |
| 2 | Docker Compose + DB 스키마 | ✅ |
| 3 | n8n 수집·적재 워크플로우 | ✅ |
| 4 | 이상 감지 + Slack 알림 (MVP) | ✅ |
| 5 | Meta형·자사몰 추가, 페이지네이션, 재시도, 스케줄, Error Workflow | ✅ |
| 6 | KPI 마트(채널·자사몰), 정합성 검증·격리, 누락과 0 구분 | ✅ |
| 7 | analytics_api LLM 요약(구조화 출력) + 템플릿 대체, 입력 화이트리스트, 토큰·비용 기록 | ✅ (실제 LLM은 동의 후) |
| 8 | 리포트 시트 4종: CSV(항상) + Google Sheets(서비스 계정, 선택), 키 기준 덮어쓰기 | ✅ (실제 Google Sheets 연결 확인) |
| 9 | 읽기 전용 MCP 서버(도구 4개, Claude Code·Desktop 연결) + 리포트 요청 Webhook(WF4) | ✅ |
| 10 | 확장 | ⬜ |

전체 계획: [roadmap.md](docs/roadmap.md)

## 빠른 시작

필요: Docker Desktop, Python 3.12 (테스트용)

```powershell
git clone https://github.com/paikyo1/marketing-automation.git
cd marketing-automation
Copy-Item .env.example .env        # change-me 값을 모두 임의 문자열로 바꾼다
docker compose up -d --build --wait
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe scripts\n8n_setup.py   # n8n Credential·워크플로우 등록·게시
```

> LLM 요약은 기본으로 꺼져 있다. 켜려면 `.env`에 API Key와 `LLM_ENABLED=true`를 넣는다(유료, [llm_summary.md §3](docs/llm_summary.md)). ChatGPT(Codex) 구독이 있으면 `LLM_PROVIDER=codex`로 API Key 없이 쓸 수 있다(구독 한도 차감, [§3-1](docs/llm_summary.md)).

> 리포트는 기본으로 `output/reports/*.csv`에 쓴다(예시: [output/sample_reports](output/sample_reports/)). Google Sheets는 서비스 계정을 설정하고 `GOOGLE_SHEETS_ENABLED=true`로 켠다([sheets_report.md §3](docs/sheets_report.md)).

> AI 에이전트 조회(Phase 9): 데모 데이터를 채우고(`.\.venv\Scripts\python.exe scripts\seed_demo_data.py`) 이 폴더에서 Claude Code를 열면 `.mcp.json`의 읽기 전용 MCP 서버 연결 승인을 묻는다. 승인 후 "2026-11-05에 Meta ROAS가 왜 떨어졌어?"처럼 묻는다([mcp_server.md](docs/mcp_server.md)). 원하는 날짜의 리포트는 `POST http://localhost:5678/webhook/report-request`(헤더 `X-Report-Token`)로 요청한다.

> `n8n_setup.py`가 WF0(일일 파이프라인)을 게시하므로, n8n 컨테이너가 켜져 있으면 **매일 09:00(KST)에 자동으로 실행**된다(Mock API만 호출). 원하지 않으면 n8n UI에서 WF0을 Unpublish한다.

| 서비스 | 주소 (내 PC에서) |
|---|---|
| n8n 편집기 | http://localhost:5678 (최초 접속 시 소유자 계정 생성) |
| Mock API Swagger | http://localhost:8000/docs |
| PostgreSQL | `localhost:5442` / DB `marketing` |
| Mock Slack 수신함 | http://localhost:8000/mock/slack/messages (WF2 이상 알림, WF9 실패 알림) |
| Mock 장애 주입 | http://localhost:8000/mock/faults (429·500·503 재현) |
| analytics_api Swagger | http://localhost:8001/docs (AI 요약. 기본은 LLM 꺼짐 → 템플릿 요약, 과금 없음) |

테스트:

```powershell
.\.venv\Scripts\python.exe -m pytest                            # DB 통합 + n8n E2E (compose 기동 필요)
cd services\mock_api; ..\..\.venv\Scripts\python.exe -m pytest  # Mock API 단위 테스트
cd ..\analytics_api; ..\..\.venv\Scripts\python.exe -m pytest  # analytics_api 단위 테스트 (LLM 호출 없음)
cd ..\mcp_server; ..\..\.venv\Scripts\python.exe -m pytest     # MCP 서버 단위 테스트 (가짜 DB)
```

## 기술 스택

Python · FastAPI · n8n · PostgreSQL · Docker Compose · Google Sheets API · Slack Incoming Webhook · LLM API · MCP · pytest

## 문서

- [프로젝트 브리프](docs/project_brief.md) · [아키텍처](docs/architecture.md) · [API 명세](docs/api_specification.md) · [데이터 명세](docs/data_dictionary.md) · [지표 정의](docs/marketing_metrics.md) · [정합성 검증](docs/data_quality.md) · [n8n 가이드](docs/n8n_guide.md) · [이상 감지](docs/anomaly_detection.md) · [LLM 요약](docs/llm_summary.md) · [리포트(Sheets·CSV)](docs/sheets_report.md) · [MCP 서버·Webhook](docs/mcp_server.md) · [로드맵](docs/roadmap.md) · [요구사항](docs/requirements.md) · [트러블슈팅](docs/troubleshooting.md) · [실습 과제](docs/exercises.md)

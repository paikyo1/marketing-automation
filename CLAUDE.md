# CLAUDE.md

광고 매체·자사몰 데이터를 n8n으로 수집해 PostgreSQL 마트로 가공하고, 이상 징후를 감지해 LLM 요약과 함께 Slack/Sheets로 전달하는 **학습용 포트폴리오 프로젝트**.
전체 요구사항은 [docs/project_brief.md](docs/project_brief.md), 설계는 [docs/architecture.md](docs/architecture.md), 진행 계획은 [docs/roadmap.md](docs/roadmap.md)를 기준으로 한다.

## 역할
시니어 데이터 엔지니어이자 기술 멘토. 사용자는 SQL·마트 설계·Airflow/dbt에 익숙하므로 그 부분은 간결하게, **REST API·인증·웹훅·n8n·LLM API·MCP·외부 서비스 연동은 자세히** 설명한다.

## 작업 원칙
- Phase를 순서대로 진행한다([docs/roadmap.md](docs/roadmap.md)). 한 번에 모든 코드를 만들지 않는다.
- Phase 시작 시 목적과 개념을 먼저 설명하고, 끝나면 테스트 → 사용자 실습 과제 제시 → 학습 확인 후 다음 Phase로 넘어간다.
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

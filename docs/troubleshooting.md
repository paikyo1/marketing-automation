# 트러블슈팅 기록

진행 중 발생한 오류와 해결 과정을 기록한다. 형식: 증상 → 원인 → 해결 → 배운 점.

| # | Phase | 증상 | 원인 | 해결 |
|---|---|---|---|---|
| 1 | 0 | 경로에 한글이 있는 작업 폴더(`자동화파이프라인`) | Docker 바인드 마운트, 일부 Python 도구의 인코딩 문제 가능성 | 영문 경로 `C:\Users\paiky\pipeline`으로 프로젝트 생성 |
| 2 | 1 | Git Bash에서 Python이 출력한 한글이 `�귣��` 형태로 깨짐 | Windows의 Python은 콘솔 출력 인코딩으로 시스템 코드페이지(cp949)를 쓰는데, Git Bash 터미널은 UTF-8로 해석 | `PYTHONUTF8=1` 환경변수로 Python UTF-8 모드 사용. 파일 자체는 UTF-8이라 문제없음 |
| 3 | 1 | pytest 경고: `Using httpx with starlette.testclient is deprecated; install httpx2` | 설치된 Starlette 1.10이 TestClient의 HTTP 클라이언트로 `httpx2`를 권장 | `httpx` 대신 `httpx2==2.18.1`을 설치·고정 → 경고 사라짐. 배운 점: 블로그 예제보다 실제 설치된 버전의 경고 메시지를 따른다 |
| 4 | 1 | 시나리오 S3(PMax CVR ×0.5)를 12/3에 심었더니 CVR이 -72%로 계산됨 | 직전 7일 기준 기간에 블랙프라이데이(CVR ×1.35)가 포함돼 기준값이 부풀려짐 | S3를 기준 기간이 깨끗한 10/14로 이동. 프로모션 직후 오탐은 실무에서도 생기는 현상이라 S1 설명에 학습 포인트로 남김 |
| 5 | 2 | `Start-Process "C:\Program Files\Docker\..."` 실패 (파일 없음) | Docker Desktop이 사용자 단위로 설치되어 경로가 `%LOCALAPPDATA%\Programs\DockerDesktop` | `(Get-Command docker).Source`로 실제 설치 위치 확인 후 실행 |
| 6 | 2 | 호스트 포트 5432가 이미 사용 중 | 다른 프로젝트(Airflow 등)의 Postgres 컨테이너가 5432 점유 | 호스트 포트만 5442로 변경(`POSTGRES_HOST_PORT`). 컨테이너 간 통신은 여전히 `postgres:5432` |
| 7 | 2 | n8n 경고: `WEBHOOK_URL -> Use N8N_WEBHOOK_URL instead` | n8n 3.x에서 환경변수 이름이 바뀜 | `N8N_WEBHOOK_URL`로 변경 → 경고 사라짐 |
| 8 | 2 | n8n 경고: `N8N_RUNNERS_MODE` internal 모드 deprecated, Python runner 없음 | n8n은 Code Node 실행을 별도 task runner 프로세스로 분리하는 방향. 기본 이미지에는 Python이 없음 | **의도적으로 유지**. JS Code Node는 정상 동작하고, Python 로직은 설계상 n8n 밖(`analytics_api`)에 둔다. 제거되는 버전이 오면 `n8nio/runners` 컨테이너를 external 모드로 추가 |
| 9 | 2 | Git Bash에서 `docker compose exec postgres sh /ddl/apply_ddl.sh` → `can't open 'C:/Program Files/Git/ddl/...'` | Git Bash(MSYS)가 `/`로 시작하는 인자를 Windows 경로로 자동 변환 | Git Bash에서는 `MSYS_NO_PATHCONV=1`을 앞에 붙인다. PowerShell에서는 발생하지 않음 |
| 10 | 3 | `n8n execute --id=...` 실패: `n8n Task Broker's port 5679 is already in use` | CLI `execute`는 실행 중인 서버와 별개로 새 n8n 프로세스를 띄우고, Code 노드를 위한 Task Broker를 같은 기본 포트(5679)로 열려고 함 | CLI 실행에만 `-e N8N_RUNNERS_BROKER_PORT=5690`을 지정. 배운 점: CLI 명령도 서버와 같은 설정(포트·DB)을 공유하는 독립 프로세스다 |

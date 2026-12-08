# 트러블슈팅 기록

진행 중 발생한 오류와 해결 과정을 기록한다. 형식: 증상 → 원인 → 해결 → 배운 점.

| # | Phase | 증상 | 원인 | 해결 |
|---|---|---|---|---|
| 1 | 0 | 경로에 한글이 있는 작업 폴더(`자동화파이프라인`) | Docker 바인드 마운트, 일부 Python 도구의 인코딩 문제 가능성 | 영문 경로 `C:\Users\paiky\pipeline`으로 프로젝트 생성 |
| 2 | 1 | Git Bash에서 Python이 출력한 한글이 `�귣��` 형태로 깨짐 | Windows의 Python은 콘솔 출력 인코딩으로 시스템 코드페이지(cp949)를 쓰는데, Git Bash 터미널은 UTF-8로 해석 | `PYTHONUTF8=1` 환경변수로 Python UTF-8 모드 사용. 파일 자체는 UTF-8이라 문제없음 |
| 3 | 1 | pytest 경고: `Using httpx with starlette.testclient is deprecated; install httpx2` | 설치된 Starlette 1.10이 TestClient의 HTTP 클라이언트로 `httpx2`를 권장 | `httpx` 대신 `httpx2==2.18.1`을 설치·고정 → 경고 사라짐. 배운 점: 블로그 예제보다 실제 설치된 버전의 경고 메시지를 따른다 |
| 4 | 1 | 시나리오 S3(PMax CVR ×0.5)를 12/3에 심었더니 CVR이 -72%로 계산됨 | 직전 7일 기준 기간에 블랙프라이데이(CVR ×1.35)가 포함돼 기준값이 부풀려짐 | S3를 기준 기간이 깨끗한 10/14로 이동. 프로모션 직후 오탐은 실무에서도 생기는 현상이라 S1 설명에 학습 포인트로 남김 |

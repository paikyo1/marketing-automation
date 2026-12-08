# 실습 과제 모음

각 Phase에서 직접 해 볼 과제를 모아 둔다. 과제마다 **진행 방법**과 **정답·해설**(펼쳐 보기)이 있다.
먼저 스스로 해 본 뒤 정답을 펼쳐 확인한다.

## 공통 준비

### 터미널 사용법
- VS Code에서 `Ctrl + `` ` (백틱)으로 터미널을 연다. 기본은 PowerShell이다.
- **PowerShell 5.1에서 `curl`은 진짜 curl이 아니다.** `Invoke-WebRequest`의 별칭이라 옵션이 다르다. 반드시 **`curl.exe`**로 입력한다.
- 저장소 루트(`C:\Users\paiky\pipeline`)에서 시작한다고 가정한다.

### API Key를 변수에 담기 (PowerShell)
매번 키를 복사하지 않도록 `.env`에서 읽어 변수에 넣는다.

```powershell
$KEY = (Select-String -Path .env -Pattern '^MOCK_API_KEY=(.*)$').Matches[0].Groups[1].Value
$KEY   # 값이 출력되면 성공
```

### Mock API 실행 방법
- **Phase 1 방식(로컬 Python)**:
  ```powershell
  cd services\mock_api
  ..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --reload --env-file ..\..\.env
  ```
- **Phase 2 이후(Docker)**: 저장소 루트에서 `docker compose up -d` 실행 → 이 방법을 쓰면 위 로컬 실행은 필요 없다. 두 방법을 동시에 쓰면 8000 포트가 충돌한다.

---

## Phase 1. Mock API

### 과제 1-1. Swagger UI로 API 호출하기
**목표**: API 문서(OpenAPI)를 보고 인증이 필요한 API를 직접 호출해 본다.

**진행 방법**
1. 브라우저에서 http://localhost:8000/docs 를 연다.
2. `GET /api/google-ads/campaigns`를 펼치고 **Try it out** → `date_from`, `date_to`에 `2026-11-10` 입력 → **Execute**.
3. 응답 코드가 **401**이고 본문이 `{"error": {"code": "UNAUTHENTICATED", ...}}`인지 확인한다.
4. 페이지 상단 오른쪽 **Authorize** 버튼 → `.env`의 `MOCK_API_KEY` 값을 붙여 넣고 **Authorize** → **Close**.
5. 다시 **Execute** → 200 응답과 7개 행을 확인한다.
6. 화면의 **Curl** 칸을 본다. Swagger가 실제로 어떤 HTTP 요청을 보냈는지(`-H 'X-API-Key: ...'`) 보여 준다.

**확인할 점**: 자물쇠 아이콘은 인증이 필요한 엔드포인트라는 뜻이다. `/health`, `/mock/scenarios`에는 자물쇠가 없다.

### 과제 1-2. 응답 표준화 손계산
**목표**: 매체 응답의 타입·단위 차이를 직접 다뤄 보고, Phase 3에서 SQL로 옮길 계산을 미리 손으로 해 본다.

**진행 방법**
1. 과제 1-1의 응답(또는 아래 명령)에서 `일반키워드_검색` 행을 찾는다.
   ```powershell
   curl.exe -s -H "X-API-Key: $KEY" "http://localhost:8000/api/google-ads/campaigns?date_from=2026-11-10&date_to=2026-11-10"
   ```
2. 아래 지표를 계산한다. `impressions`, `clicks`, `costMicros`는 **문자열**이고, 비용은 **micros(× 1,000,000)** 단위라는 점에 주의한다.
   - 광고비(원) = costMicros ÷ 1,000,000
   - CTR = clicks ÷ impressions
   - CPC = 광고비 ÷ clicks
   - CVR = conversions ÷ clicks
   - CPA = 광고비 ÷ conversions
   - ROAS = conversionsValue ÷ 광고비

<details>
<summary>정답·해설</summary>

시드 42 기준 값: impressions `"17096"`, clicks `"556"`, costMicros `"737637000000"`, conversions `11.0`, conversionsValue `760838.42`

| 지표 | 계산 | 값 |
|---|---|---|
| 광고비 | 737,637,000,000 ÷ 1,000,000 | **737,637원** |
| CTR | 556 ÷ 17,096 | **3.25%** |
| CPC | 737,637 ÷ 556 | **약 1,327원** |
| CVR | 11 ÷ 556 | **1.98%** |
| CPA | 737,637 ÷ 11 | **약 67,058원** |
| ROAS | 760,838.42 ÷ 737,637 | **1.03 (103%)** |

이날은 시나리오 S2(입찰가 급등)가 적용된 날이다. 이 캠페인의 평소 CPC는 약 714원, ROAS는 약 2.1이다. CPC가 거의 두 배가 되면서 ROAS가 절반 가까이 떨어졌다. Phase 4의 이상 감지가 잡아야 할 장면이다.

흔한 실수: 문자열을 그대로 나누거나(타입 오류), micros를 변환하지 않아 CPC가 13억 원처럼 나오는 경우.
</details>

### 과제 1-3. 상태 코드별 재시도 판단
**목표**: 응답 상태 코드를 보고 자동화 도구가 **재시도할지 포기할지** 판단하는 기준을 익힌다. Phase 5에서 n8n Retry를 설정할 때 이 기준을 쓴다.

**진행 방법**: 아래 세 요청을 보내고, 상태 코드와 `error.code`를 기록한 뒤 "n8n이 재시도해야 하는가?"에 답한다. `-w`는 응답 끝에 상태 코드를 출력하는 옵션이다.

```powershell
# (a) 오늘 날짜 포함
curl.exe -s -w " [%{http_code}]" -H "X-API-Key: $KEY" "http://localhost:8000/api/google-ads/campaigns?date_from=2026-12-01&date_to=2026-12-08"
# (b) 다른 광고 계정
curl.exe -s -w " [%{http_code}]" -H "X-API-Key: $KEY" "http://localhost:8000/api/google-ads/campaigns?date_from=2026-11-10&date_to=2026-11-10&customer_id=9999999999"
# (c) 틀린 API Key
curl.exe -s -w " [%{http_code}]" -H "X-API-Key: wrong" "http://localhost:8000/api/google-ads/campaigns?date_from=2026-11-10&date_to=2026-11-10"
```

> (a)의 날짜는 과제를 하는 날 기준 '오늘'로 바꾼다. 서버의 오늘 날짜는 `/health`의 `today_kst`로 확인할 수 있다.

<details>
<summary>정답·해설</summary>

| 요청 | 상태 | code | 재시도? | 올바른 대응 |
|---|---|---|---|---|
| (a) 오늘 포함 | 400 | `INVALID_ARGUMENT` | ❌ | 요청을 고친다(`date_to`를 어제로). 같은 요청을 반복해도 결과가 같다 |
| (b) 다른 계정 | 403 | `PERMISSION_DENIED` | ❌ | 계정 권한을 받거나 `customer_id`를 고친다 |
| (c) 틀린 키 | 401 | `UNAUTHENTICATED` | ❌ | n8n Credential을 확인·갱신한다 |

원칙: **4xx는 "요청 쪽 문제"** → 재시도해도 같은 결과이므로 즉시 실패 처리하고 사람에게 알린다. **429, 5xx는 "서버 쪽 일시적 문제"** → 기다렸다가 횟수 제한을 두고 재시도한다.
401을 재시도하면 오히려 해롭다. 실제 서비스는 인증 실패가 반복되는 IP나 키를 일시 차단하는 경우가 많다.
</details>

### 생각해 볼 질문 1-4. 데이터가 나중에 바뀌는 문제
**질문**: 실제 광고 API가 '오늘' 조회를 허용하고, 전환 수치도 며칠에 걸쳐 갱신된다고 하자. 오전 9시에 수집한 전날 데이터와 사흘 뒤에 다시 조회한 같은 날짜의 데이터가 다를 수 있다. 이 프로젝트는 어떤 설계로 대응하는가?

**진행 방법**: [CLAUDE.md](../CLAUDE.md)의 "아키텍처 원칙"과 [architecture.md](architecture.md)의 "핵심 설계 결정"을 읽고 2~3문장으로 답을 써 본다.

<details>
<summary>정답·해설</summary>

1. **미확정 데이터 차단**: Mock API는 오늘 날짜 조회를 400으로 거부한다. 하루가 끝나지 않은 값은 적재하지 않는다.
2. **최근 N일 재수집 + UPSERT**: 매 실행마다 `run_date` 기준 최근 7일을 다시 받아 `(날짜, 캠페인)` 키로 덮어쓴다. 사후에 갱신된 전환이 반영되고, 행이 중복되지도 않는다.
3. **raw에 실행 단위 원본 보존**: raw 테이블은 `run_id`별로 응답 원본(jsonb)을 남긴다. "언제 수집한 값이 얼마였는지" 추적할 수 있다.

추가로 생각해 볼 점: 이상 감지가 아직 전환이 덜 집계된 최근 날짜를 평가하면 ROAS가 낮게 잡혀 오탐이 날 수 있다. 실무에서는 평가를 하루 늦추거나, 성숙도 보정을 하거나, 재수집 후 다시 평가한다. Phase 5~6에서 다룬다.
</details>

---

## Phase 2. Docker Compose와 데이터베이스

> 준비: Docker Desktop 실행 → 저장소 루트에서 `docker compose up -d --build`

### 과제 2-1. 컨테이너 상태와 로그 읽기
**목표**: 여러 컨테이너로 이뤄진 환경을 조작하는 기본 명령을 익힌다.

**진행 방법**
```powershell
docker compose ps                    # 세 서비스가 모두 (healthy)인지
docker compose logs postgres         # 최초 기동 시 init 스크립트 실행 기록 (apply: ...)
docker compose logs -f n8n           # 실시간 로그. Ctrl+C로 빠져나온다
docker compose exec mock_api env     # 컨테이너 안의 환경변수 (MOCK_API_KEY가 주입됐는지)
```
**확인할 점**: Docker Desktop 화면의 Containers 탭에서 `marketing-automation` 그룹을 펼쳐 같은 정보를 GUI로도 본다.

<details>
<summary>해설</summary>

- `(healthy)`는 컨테이너가 떠 있다는 뜻이 아니라 **healthcheck 명령이 성공했다**는 뜻이다. Postgres는 `pg_isready`, mock_api는 `/health` 호출, n8n은 `/healthz` 호출로 판단한다.
- n8n은 `depends_on: condition: service_healthy` 때문에 Postgres와 mock_api가 healthy가 된 뒤에야 시작된다. `docker compose up` 출력의 `Waiting → Healthy → Starting` 순서로 확인할 수 있다.
- `exec ... env`에 비밀값이 그대로 보인다. 컨테이너에 접근할 수 있는 사람은 비밀값도 볼 수 있다는 뜻이므로, 운영 환경에서는 Docker 접근 권한 자체를 관리한다.
</details>

### 과제 2-2. n8n 소유자 계정 만들기 (Phase 3 필수 준비)
**진행 방법**
1. http://localhost:5678 접속 → **Set up owner account** 화면.
2. 이메일·이름·비밀번호를 입력한다. 이 계정은 **내 PC의 n8n에만 저장**되며 외부로 가입되지 않는다. 비밀번호는 8자 이상, 숫자·대문자 포함.
3. "I want to receive security and product updates"는 체크하지 않아도 된다.
4. 이후 설문(Customize n8n) 화면은 Skip 해도 된다.
5. 왼쪽 메뉴에서 **Overview / Workflows / Credentials / Executions**를 둘러본다.

**확인할 점**: 방금 만든 계정 정보는 어디에 저장될까? 과제 2-3에서 `n8n` DB의 `"user"` 테이블을 조회해 본다.

### 과제 2-3. DB에 직접 접속해 구조 확인하기
**목표**: 계정별 권한 분리와 스키마 구성을 직접 확인한다.

**진행 방법 A: 컨테이너 안의 psql (설치 불필요)**
```powershell
docker compose exec postgres psql -U marketing_etl -d marketing
```
psql 안에서:
```sql
\dn                                   -- 스키마 목록 (raw, core, mart, ops)
\dt ops.*                             -- ops 스키마 테이블
\d core.fact_ad_performance           -- 컬럼, PK, CHECK, FK
\dv mart.*                            -- 뷰 목록
SHOW timezone;                        -- Asia/Seoul
\q                                    -- 종료
```

**진행 방법 B: VS Code에서 GUI로 (선택)**
- 확장 프로그램 "PostgreSQL"(Microsoft) 또는 "SQLTools + PostgreSQL driver"를 설치한다.
- 접속 정보: Host `localhost`, Port **`5442`**, Database `marketing`, User `marketing_etl`, Password는 `.env`의 `MARKETING_ETL_PASSWORD`.

**권한 실험**: 읽기 전용 계정으로 접속해 무엇이 되고 안 되는지 확인한다.
```powershell
docker compose exec postgres psql -U marketing_reader -d marketing
```
```sql
SELECT count(*) FROM mart.mart_daily_campaign_kpi;   -- 성공
SELECT * FROM core.fact_ad_performance LIMIT 1;      -- permission denied
CREATE TABLE mart.test (id int);                     -- permission denied
```

<details>
<summary>해설</summary>

- 컨테이너 **내부**에서 psql로 접속할 때는 비밀번호를 묻지 않는다. 내부 소켓 접속이 `trust` 인증이라서다. 호스트(VS Code)에서 5442 포트로 TCP 접속할 때는 비밀번호(scram-sha-256)가 필요하다.
- reader가 뷰(`mart.mart_daily_campaign_kpi`)는 읽지만 뷰가 참조하는 `core` 테이블은 직접 못 읽는다. 뷰는 **소유자(marketing_etl) 권한으로 실행**되기 때문이다. 필요한 결과만 노출하는 권한 설계 방식이다.
- n8n 계정 정보는 `n8n` DB의 `"user"` 테이블에 있다(`docker compose exec postgres psql -U n8n -d n8n -c 'SELECT email FROM "user"'`). 비밀번호는 해시로 저장된다.
</details>

### 과제 2-4. 컨테이너 네트워크 실험
**목표**: "컨테이너 안의 localhost는 자기 자신"이라는 점을 직접 확인한다. Phase 3에서 n8n HTTP Request 노드 URL을 정할 때 이 원리를 쓴다.

**진행 방법**
```powershell
# n8n 컨테이너 안에서 실행
docker compose exec n8n wget -qO- http://mock_api:8000/health     # 성공
docker compose exec n8n wget -qO- http://localhost:8000/health    # 실패
# 내 PC(호스트)에서 실행
curl.exe -s http://localhost:8000/health                          # 성공
curl.exe -s http://mock_api:8000/health                           # 실패
```

<details>
<summary>정답·해설</summary>

| 어디서 | 주소 | 결과 | 이유 |
|---|---|---|---|
| n8n 컨테이너 | `mock_api:8000` | ✅ | Compose 네트워크의 내장 DNS가 서비스 이름을 컨테이너 IP로 바꿔 준다 |
| n8n 컨테이너 | `localhost:8000` | ❌ Connection refused | localhost = n8n 컨테이너 자신. 거기엔 8000 포트가 없다 |
| 내 PC | `localhost:8000` | ✅ | `ports: 127.0.0.1:8000:8000` 매핑으로 호스트 → 컨테이너 전달 |
| 내 PC | `mock_api:8000` | ❌ | 서비스 이름 DNS는 Compose 네트워크 안에서만 동작 |

따라서 n8n에서 Mock API를 호출할 때 URL은 `http://mock_api:8000/...`, n8n의 Postgres Credential의 Host는 `postgres`, Port는 `5432`다(5442가 아님).
</details>

### 과제 2-5. 데이터 유지 확인 (볼륨)
**진행 방법**
```powershell
docker compose down          # 컨테이너 삭제 (볼륨은 남는다)
docker compose ps -a         # 아무것도 없음
docker volume ls             # marketing-automation_postgres_data, _n8n_data는 남아 있음
docker compose up -d --wait  # 다시 기동
```
http://localhost:5678 에 다시 접속해 과제 2-2에서 만든 계정으로 로그인되는지 확인한다.

> ⚠️ `docker compose down -v`는 **볼륨까지 삭제**한다. DB 데이터, n8n 계정·워크플로우·Credential이 모두 사라지므로 초기화가 목적일 때만 쓴다.

### 생각해 볼 질문 2-6
1. `.env`에서 `MARKETING_ETL_PASSWORD`를 바꾸고 `docker compose up -d`를 다시 하면 새 비밀번호가 적용될까?
2. n8n 메타데이터를 업무 데이터와 같은 `marketing` DB에 두지 않고 별도 DB로 나눈 이유는?
3. `mart.mart_daily_campaign_kpi`를 테이블이 아닌 VIEW로 만든 장단점은?
4. `ports`를 `"8000:8000"`이 아니라 `"127.0.0.1:8000:8000"`으로 쓴 이유는?

<details>
<summary>정답·해설</summary>

1. **적용되지 않는다.** `database/init/` 스크립트는 볼륨이 비어 있는 **최초 기동 때만** 실행된다. 이미 만들어진 계정의 비밀번호를 바꾸려면 `ALTER ROLE marketing_etl PASSWORD '...'`를 실행하거나, 데이터를 버려도 되면 `down -v` 후 다시 기동한다. "설정 파일을 바꿨는데 왜 반영이 안 되지?"는 DB 컨테이너에서 가장 흔한 혼란이다.
2. 수명과 권한이 다르다. 업무 데이터는 재처리·백업 정책이 다르고, n8n DB에는 암호화된 Credential이 들어 있다. 분리하면 ETL·reader 계정이 n8n Credential 테이블에 접근할 수 없고, n8n 버전 업그레이드 마이그레이션이 업무 테이블에 영향을 주지 않는다.
3. 장점: 갱신 단계가 없어 항상 core와 일치하고, 재실행 멱등성을 따로 신경 쓸 필요가 없다. 단점: 조회할 때마다 계산하므로 데이터가 커지면 느려지고, "어제 리포트에 나간 값"을 따로 보존하지 않는다. 규모가 커지면 테이블이나 MATERIALIZED VIEW + 갱신 단계로 바꾼다.
4. `"8000:8000"`은 모든 네트워크 인터페이스(0.0.0.0)에 포트를 연다. 카페 와이파이 같은 같은 네트워크의 다른 기기에서 내 Mock API·DB·n8n에 접근할 수 있게 된다. 실제로 이 PC의 다른 컨테이너 일부(`0.0.0.0:3306`, `0.0.0.0:9000`)가 그렇게 열려 있다.
</details>

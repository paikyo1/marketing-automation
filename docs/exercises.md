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

---

## Phase 3. n8n 수집·적재 워크플로우

> 준비: 과제 2-2의 n8n 소유자 계정 생성, `docker compose up -d --wait`, `.\.venv\Scripts\python.exe scripts\n8n_setup.py`
> 참고 문서: [n8n_guide.md](n8n_guide.md)

### 과제 3-1. WF1 실행하고 items 따라가기
**목표**: 노드 사이에서 데이터(items)가 어떻게 흐르는지 눈으로 확인한다.

**진행 방법**
1. http://localhost:5678 → **Workflows** → `WF1 수집·적재 (Google Ads)` 열기.
2. 아래 **Execute workflow** 클릭. 모든 노드에 초록 체크가 뜨면 성공.
3. 노드를 하나씩 더블클릭해 왼쪽 **INPUT**, 오른쪽 **OUTPUT**을 본다. 출력 형식을 **Table / JSON / Schema**로 바꿔 본다.
4. 각 노드의 item 개수(노드 사이 선 위의 `1 item`, `7 items`)를 기록한다.
5. 왼쪽 메뉴 **Executions**에서 방금 실행 기록을 열어 본다.

**확인할 점**: `Google Ads 조회`의 출력은 item이 몇 개이고, `mart 확인`은 왜 7개인가?

<details>
<summary>정답·해설</summary>

- `Google Ads 조회`는 **1 item**이다. HTTP 응답 본문(JSON 객체) 전체가 item 하나가 되고, 49개 행은 그 안의 `results` 배열에 들어 있다.
- `mart 확인`이 **7 items**인 이유: Postgres 노드는 SQL 결과 1행을 item 1개로 만든다. 기준일 하루치 캠페인이 7개이기 때문이다.
- 만약 `mart 확인` 뒤에 HTTP 노드를 붙이면 그 노드는 7번 실행된다. "item마다 한 번씩 실행"이 n8n의 기본 동작이다.
</details>

### 과제 3-2. 같은 날짜 재처리로 멱등성 확인
**목표**: 같은 날짜를 다시 실행해도 데이터가 중복되지 않는지 직접 확인한다.

**진행 방법**
1. `실행 파라미터` 노드를 열고 `run_date_override`에 `2026-11-10` 입력 → 워크플로우 실행 → 한 번 더 실행.
2. DB에서 확인한다.
   ```powershell
   docker compose exec postgres psql -U marketing_etl -d marketing
   ```
   ```sql
   -- 실행 기록: 같은 run_date로 success 행이 2개 이상
   SELECT run_id, status, run_date, window_start, rows_fetched, rows_loaded, started_at
   FROM ops.pipeline_runs WHERE run_date = '2026-11-10' ORDER BY run_id;

   -- core: 7일 × 7캠페인 = 49행에서 늘지 않는다
   SELECT count(*), count(DISTINCT (campaign_id, stat_date)), array_agg(DISTINCT last_run_id)
   FROM core.fact_ad_performance WHERE stat_date BETWEEN '2026-11-04' AND '2026-11-10';

   -- raw: 실행마다 1행씩 쌓인다
   SELECT raw_id, run_id, fetched_at, jsonb_array_length(payload->'results') AS n_rows
   FROM raw.raw_google_ads ORDER BY raw_id DESC LIMIT 5;
   ```
3. 실습이 끝나면 `run_date_override`를 다시 비워 둔다(비우면 어제 날짜).

<details>
<summary>정답·해설</summary>

- `pipeline_runs`, `raw`는 실행할 때마다 **행이 늘어난다**(이력). `core.fact_ad_performance`는 **49행 그대로**이고 `last_run_id`만 최신 실행으로 바뀐다.
- raw는 "언제 무엇을 받았는가"의 기록이고, core는 "지금 기준의 정답"이다. 그래서 중복 처리 방식이 다르다. Airflow + dbt로 치면 raw는 append 적재, core는 `unique_key`가 있는 incremental model(merge)에 해당한다.
</details>

### 과제 3-3. Expression 실험
**목표**: Expression 편집기에서 식을 바로 검증하는 방법을 익힌다.

**진행 방법**
1. `기준일 계산` 노드를 열고 `window_start` 값 칸을 클릭해 Expression 편집기를 연다.
2. 아래 식을 하나씩 넣어 보고 미리보기 결과를 확인한다(확인 후에는 원래 식으로 되돌린다).
   - `{{ $today }}`
   - `{{ $now.toISO() }}`
   - `{{ $today.minus({ days: 1 }).toISODate() }}`
   - `{{ $today.weekdayLong }}`
   - `{{ $json.window_days * 2 }}`
3. 왼쪽 INPUT 패널의 필드를 Expression 칸으로 **드래그**하면 `{{ $json.필드명 }}`이 자동으로 입력되는 것도 확인한다.

<details>
<summary>해설</summary>

- `$today`는 KST 0시를 가리키는 Luxon DateTime이다. `$now`는 현재 시각이다.
- 워크플로우 시간대가 UTC였다면 한국 시간 오전 0~9시에 실행할 때 "어제"가 하루 어긋난다. 그래서 `GENERIC_TIMEZONE=Asia/Seoul`과 워크플로우 설정의 timezone이 중요하다.
</details>

### 과제 3-4. 실패를 일부러 만들어 보기
**목표**: 실패가 어떻게 보이는지, 그리고 현재 WF1의 한계를 확인한다.

**진행 방법**
1. **Credentials** → `Mock API Key`를 열어 Value를 `wrong`으로 바꾸고 저장 → WF1 실행.
2. 어느 노드에서 어떤 오류로 멈추는지 확인한다(노드를 열면 오류 메시지가 보인다).
3. DB에서 마지막 실행 기록을 본다.
   ```sql
   SELECT run_id, status, finished_at, error_message FROM ops.pipeline_runs ORDER BY run_id DESC LIMIT 3;
   ```
4. 복구: Value를 원래 키로 되돌리거나 `scripts\n8n_setup.py`를 다시 실행한다.

<details>
<summary>정답·해설</summary>

- `Google Ads 조회` 노드가 **401 UNAUTHENTICATED**로 실패하고 이후 노드는 실행되지 않는다.
- `pipeline_runs`의 마지막 행은 `status = running`, `finished_at = NULL`로 **남아 있다**. 실행은 실패했는데 기록상으로는 "진행 중"이다. 이것이 Phase 5에서 Error Workflow로 `failed` 처리와 실패 알림을 붙여야 하는 이유다.
- 401은 재시도해도 소용없는 오류다(과제 1-3). Phase 5의 Retry 설정은 429·5xx에만 의미가 있다.
</details>

### 과제 3-5. UI에서 노드 하나 직접 추가하기
**목표**: JSON을 import하지 않고 UI에서 노드를 만들어 본다.

**진행 방법**
1. `mart 확인` 노드 뒤에 **+** → **Postgres** → Execute a SQL query.
2. Credential `Postgres marketing (ETL)` 선택, Query:
   ```sql
   SELECT sum(cost) AS total_cost, sum(conversion_value) / NULLIF(sum(cost), 0) AS roas
   FROM mart.mart_daily_campaign_kpi WHERE stat_date = $1::date;
   ```
3. Options → Query Parameters: `{{ [ $('실행 기록 완료').first().json.run_date ] }}`
4. 실행해 본다. **이 노드는 몇 번 실행되는가?** 결과 item은 몇 개인가?
5. 확인이 끝나면 노드를 삭제한다(또는 저장하지 않고 닫는다).

<details>
<summary>정답·해설</summary>

- 입력이 7 items(`mart 확인`의 출력)이므로 **이 노드도 7번 실행되어 같은 결과가 7개** 나온다.
- 해결 방법:
  - 노드 설정(⚙ Settings)에서 **Execute Once**를 켠다.
  - 또는 이 노드를 `실행 기록 완료` 뒤에 따로 연결한다.
- ROAS를 `sum(conversion_value) / sum(cost)`로 계산한 점에 주의한다. 캠페인별 roas 컬럼을 `avg()` 하면 광고비 규모를 무시한 잘못된 값이 된다.
</details>

### 생각해 볼 질문 3-6
1. 표준화 SQL을 Postgres 노드의 Query 칸에 직접 쓰지 않고 DB 함수로 만든 이유는? 단점은 없을까?
2. raw에 응답을 **행 단위로 쪼개지 않고** 응답 본문 그대로 저장한 이유는?
3. WF1을 매일 실행하면 같은 날짜가 7번 수집된다. 낭비가 아닌가?
4. `응답 검증`에서 실패하면 raw에도 아무것도 들어가지 않는다. 검증 실패한 응답도 raw에 남겨야 할까?

<details>
<summary>정답·해설</summary>

1. 장점: SQL이 git에서 독립 파일로 관리되어 diff·리뷰가 쉽고, pytest로 직접 테스트할 수 있으며(`tests/test_load_google_ads.py`), 워크플로우는 흐름만 남아 읽기 쉽다. 단점: 로직이 n8n 밖에 있어 UI만 보는 사람은 내용을 모르고, DB 함수 배포(`apply_ddl.sh`)와 워크플로우 배포를 함께 관리해야 한다.
2. 응답을 받은 그대로 보존해야 표준화 규칙이 바뀌거나 버그가 있을 때 API를 다시 호출하지 않고 재처리할 수 있다. 페이지 단위 저장은 "그 요청에 대한 그 응답"이라는 단위가 분명해 감사(audit)에도 좋다.
3. 의도된 설계다. 광고 매체의 전환 수치는 며칠에 걸쳐 갱신되므로(어트리뷰션 지연) 최근 7일을 다시 받아 덮어써야 최신 값이 유지된다. 하루 49행 수준이라 비용도 작다. 매체 API에 호출 한도가 빡빡하다면 재수집 구간을 줄이거나 최근 3일만 매일 받고 7일은 주 1회 받는 식으로 조정한다.
4. 실무에서는 남기는 편이 좋다. "API가 이상한 응답을 줬다"는 증거가 되고, 원인 분석에 쓸 수 있다. Phase 6에서 검증 실패 데이터를 `ops.quarantine_records`에 격리하는 방식으로 다룬다.
</details>

---

## Phase 4. 이상 감지와 Slack 알림 (MVP)

> 준비: `docker compose up -d --wait`, `.\.venv\Scripts\python.exe scripts\n8n_setup.py --workflows`
> 참고 문서: [anomaly_detection.md](anomaly_detection.md), [n8n_guide.md §2-1, §2-2](n8n_guide.md)
> 아래 SQL은 `docker compose exec postgres psql -U marketing_etl -d marketing`에서 실행한다.

### 과제 4-1. Mock Slack으로 Webhook 직접 보내 보기
**목표**: Incoming Webhook이 "URL로 JSON을 POST하는 것"뿐이라는 것과, 응답 형식(JSON이 아닌 `ok`)을 확인한다.

**진행 방법** (PowerShell)
```powershell
$token = (Select-String -Path .env -Pattern '^MOCK_SLACK_WEBHOOK_TOKEN=(.*)$').Matches[0].Groups[1].Value
$url = "http://localhost:8000/mock/slack/webhook/$token"

# (a) 정상
Invoke-WebRequest -Method Post -Uri $url -ContentType 'application/json; charset=utf-8' `
  -Body ([Text.Encoding]::UTF8.GetBytes('{"text":"테스트 메시지"}')) | Select-Object StatusCode, Content
# (b) 토큰 틀림
try { Invoke-WebRequest -Method Post -Uri "http://localhost:8000/mock/slack/webhook/wrong" -ContentType 'application/json' -Body '{"text":"x"}' } catch { $_.Exception.Response.StatusCode.value__; $_.ErrorDetails.Message }
# (c) 내용 없음
try { Invoke-WebRequest -Method Post -Uri $url -ContentType 'application/json' -Body '{}' } catch { $_.Exception.Response.StatusCode.value__; $_.ErrorDetails.Message }

# 받은 메시지 보기
Invoke-RestMethod http://localhost:8000/mock/slack/messages | ConvertTo-Json -Depth 10
```

**확인할 점**: 세 요청의 상태 코드와 본문은? (b)와 (c) 중 재시도해서 해결될 수 있는 것이 있는가?

<details>
<summary>정답·해설</summary>

| 요청 | 상태 코드 | 본문 |
|---|---|---|
| (a) | 200 | `ok` |
| (b) | 403 | `invalid_token` |
| (c) | 400 | `no_text` |

- 본문이 JSON이 아니라 평문이다. HTTP 노드의 응답 형식을 `Text`로 둔 이유다. JSON으로 파싱하려 하면 오류가 난다.
- (b)와 (c) 모두 **재시도해도 결과가 같다**. 요청 자체가 틀렸기 때문이다. 재시도가 의미 있는 것은 429(속도 제한)와 5xx(일시 장애)뿐이다. Phase 1의 과제 1-3과 같은 판단이다.
- `$token`을 화면에 출력하지 않은 점에 주의한다. Webhook URL은 그 자체로 비밀번호다.
</details>

### 과제 4-2. WF2를 시나리오 날짜로 실행하고 중복 방지 확인
**목표**: 완료 기준(알림 1건, 재실행 시 중복 없음)을 UI에서 직접 확인한다.

**진행 방법**
1. 기존 알림과 수신함을 비운다.
   ```sql
   DELETE FROM mart.mart_anomaly_alerts WHERE stat_date = '2026-11-10';  -- notification_log는 CASCADE로 함께 삭제
   ```
   ```powershell
   Invoke-RestMethod -Method Delete http://localhost:8000/mock/slack/messages
   ```
2. n8n에서 `WF2 이상 감지·알림` 열기 → `실행 파라미터`의 `run_date_override`에 `2026-11-10` → **Execute workflow**.
3. 각 노드의 item 수를 확인하고, `Invoke-RestMethod http://localhost:8000/mock/slack/messages`로 메시지를 본다.
4. 한 번 더 실행한다. 이번에는 어느 노드까지 실행되는가?
5. DB에서 확인한다.
   ```sql
   SELECT alert_id, campaign_id, metric, round(change_rate * 100) AS pct, status, summary_text
     FROM mart.mart_anomaly_alerts WHERE stat_date = '2026-11-10';
   SELECT * FROM ops.notification_log ORDER BY notification_id DESC LIMIT 5;
   ```

<details>
<summary>정답·해설</summary>

- 첫 실행: `이상 감지` 1 item(`new_alerts` 1) → `미발송 알림 조회` 1 item → 메시지 1건(일반키워드_검색, 광고비 +90%) → `발송 기록` 1 item.
- 두 번째 실행: `이상 감지`는 `new_alerts` 0, `open_alerts` 1. `미발송 알림 조회`는 0행이고, 그 뒤 노드는 실행되지 않는다(회색). 메시지는 1건 그대로다.
- 중복을 막는 장치는 두 겹이다.
  1. `mart_anomaly_alerts`의 UNIQUE(날짜, 캠페인, 지표) + UPSERT: 재평가해도 알림 행이 늘지 않는다.
  2. `notification_log`의 UNIQUE(alert_id, channel) + 뷰의 `NOT EXISTS`: 이미 보낸 알림은 다시 조회되지 않는다.
- 1만 있으면 매번 같은 알림을 다시 보내고, 2만 있으면 재평가 때마다 새 alert_id가 생겨 새 알림으로 착각한다.
</details>

### 과제 4-3. 임계값을 바꿔 보고 알림 해제(cleared) 관찰하기
**목표**: 규칙이 데이터(테이블)로 관리된다는 것과, 재평가 시 알림 상태가 어떻게 변하는지 본다.

**진행 방법**
1. 광고비 규칙을 +100%로 올리고 같은 날짜를 다시 평가한다.
   ```sql
   UPDATE ops.anomaly_rules SET threshold = 1.0 WHERE metric = 'spend';
   SELECT * FROM mart.detect_anomalies('2026-11-10');
   SELECT metric, status, last_evaluated_at FROM mart.mart_anomaly_alerts WHERE stat_date = '2026-11-10';
   ```
2. 원래대로 되돌린다. **DDL 재적용이 파일 값으로 덮어쓴다**는 것도 같이 확인한다.
   ```powershell
   docker compose exec postgres sh /ddl/apply_ddl.sh
   ```
   ```sql
   SELECT metric, threshold FROM ops.anomaly_rules WHERE metric = 'spend';
   SELECT * FROM mart.detect_anomalies('2026-11-10');
   ```

**확인할 점**: 다시 `open`이 된 알림은 Slack으로 또 나가는가?

<details>
<summary>정답·해설</summary>

- 기준을 올리면 `cleared_alerts` 1, 상태가 `cleared`로 바뀐다. 행은 지우지 않는다(이력).
- 되돌리면 같은 행(같은 alert_id)이 다시 `open`이 된다. `notification_log`에 이미 그 alert_id가 있으므로 **다시 보내지 않는다**.
- 이것이 바람직한지는 상황에 따라 다르다. "해제됐다가 다시 발생"을 새 사건으로 보고 싶다면 해제 시 행을 남기고 재발생 시 새 행을 만드는 설계가 필요하다(예: UNIQUE에 `episode` 번호 추가).
- 규칙의 원본은 SQL 파일이다(`ON CONFLICT DO UPDATE`). DB에서 직접 바꾼 값은 다음 배포 때 사라지므로, 실험이 끝나면 파일을 고치고 커밋하는 것이 정식 경로다.
</details>

### 과제 4-4. 유의성 조건이 없으면 어떻게 되나
**목표**: 변화율만으로 판정할 때의 오탐을 직접 세어 본다.

**진행 방법**
1. 9/8~12/7 전체 데이터가 core에 있어야 한다. WF1을 여러 날짜로 실행하는 대신 SQL로 평가만 반복한다(데이터가 부족하면 결과가 적게 나온다. 그래도 경향은 보인다).
   ```sql
   BEGIN;
   UPDATE ops.anomaly_rules SET significance_z = NULL;        -- 유의성 조건 끄기
   DELETE FROM mart.mart_anomaly_alerts;
   SELECT d::date, r.*
     FROM generate_series((SELECT min(stat_date) + 7 FROM core.fact_ad_performance),
                          (SELECT max(stat_date) FROM core.fact_ad_performance), interval '1 day') d,
          LATERAL mart.detect_anomalies(d::date) r;   -- (함수(...)).* 는 함수가 컬럼 수만큼 호출될 수 있다
   SELECT count(*) AS alerts, count(DISTINCT (stat_date, campaign_id)) AS messages
     FROM mart.mart_anomaly_alerts WHERE status = 'open';
   ROLLBACK;   -- 실험이므로 되돌린다
   ```
2. `UPDATE` 줄을 빼고(유의성 조건 켠 상태) 한 번 더 실행해 비교한다.

<details>
<summary>정답·해설</summary>

- 9/1~12/7이 모두 적재된 상태라면 유의성 조건 없이 메시지 약 120건, 켜면 6건이 나온다([anomaly_detection.md §4](anomaly_detection.md)).
- 핵심은 **같은 -30%라도 근거가 되는 건수가 다르다**는 것이다. 전환 300건 중 -30%는 거의 확실한 변화지만, 20건 중 -30%(14건)는 흔한 우연이다. 변화율 규칙은 이 차이를 모른다.
- `BEGIN … ROLLBACK`으로 감싼 이유: 규칙 테이블과 알림 테이블을 바꾸는 실험을 해도 실제 상태에는 남기지 않기 위해서다. 함수 안의 temp 테이블도 트랜잭션과 함께 사라진다.
</details>

### 과제 4-5. Slack 메시지 모양 바꾸기
**목표**: Code 노드와 Block Kit을 수정해 보고, 수정한 워크플로우를 git에 반영하는 흐름을 익힌다.

**진행 방법**
1. `Slack 메시지 생성` 노드를 열고, 헤더 앞에 지표 수에 따라 이모지를 붙인다(예: 지표 2개 이상이면 `:rotating_light:`, 아니면 `:warning:`).
2. 노드 위의 **Execute step**으로 이 노드만 실행해 OUTPUT의 `payload`를 확인한다(앞 노드 출력이 남아 있어야 함. 없으면 과제 4-2의 1번부터).
3. 만족스러우면 편집기 ⋯ → **Download**로 JSON을 받아 `n8n/workflows/wf2_detect_alert.json`과 `git diff`로 비교한다.
4. 변경을 버릴 거라면 `scripts\n8n_setup.py --workflows`로 파일 버전을 다시 import한다.

<details>
<summary>정답·해설</summary>

```javascript
const icon = a.alerts.length >= 2 ? ':rotating_light:' : ':warning:';
// header의 text를 `${icon} 광고 이상 감지 | ${a.campaign_name}` 으로
```
- Slack 이모지 코드(`:warning:`)는 `plain_text`에서도 `emoji: true`(기본값)이면 그림으로 바뀐다. Mock 수신기는 문자열 그대로 저장한다.
- WF2는 하위 워크플로우라 **Publish해야** WF1에서 호출할 때 반영된다. 편집기에서 수동 실행하면 초안이 실행되므로 "수동으로는 되는데 WF1에서 호출하면 예전 모양"이라는 혼란이 생길 수 있다.
- Download한 JSON은 노드 id, 위치, `versionId` 같은 필드가 달라 diff가 커질 수 있다. 실제로 바뀐 것은 `jsCode` 한 줄인지 확인하고 커밋한다.
</details>

### 생각해 볼 질문 4-6
1. 이상 감지를 n8n Code 노드가 아니라 SQL 함수로 만든 이유는?
2. "전송 → 기록" 순서(at-least-once)를 택했다. 반대로 "기록 → 전송"(at-most-once)이 나은 알림은 어떤 것일까?
3. S3 2일차(10/15)는 탐지되지 않았다. 연속된 이상을 잡으려면 기준 기간을 어떻게 바꿀 수 있을까? 그 대가는?
4. WF1이 7일을 재수집한 뒤 같은 날짜를 다시 평가하면, 이미 보낸 알림이 `cleared`가 될 수 있다. 사용자에게 무엇을 알려야 할까?
5. 광고비 0원(S5)을 이상 감지에서 제외했다. 이 사건은 누가, 어떻게 알려야 할까?

<details>
<summary>정답·해설</summary>

1. 판정은 숫자 계산이고 같은 데이터에 대해 항상 같은 답이 나와야 한다. SQL 함수는 pytest로 시나리오별 결과를 고정해 검증할 수 있고(`tests/test_detect_anomalies.py`), 전체 기간 재평가 같은 실험도 쿼리 한 줄로 된다. n8n은 "언제, 무엇을 순서대로"만 맡는다(아키텍처 원칙).
2. 같은 알림이 두 번 가면 피해가 큰 경우다. 예: 고객에게 가는 SMS·이메일, 결제 요청, 다른 시스템의 주문 생성. 이런 곳은 at-most-once로 하거나, 받는 쪽이 멱등 키(요청 ID)로 중복을 걸러 내게 한다. 내부 운영 알림은 한 번 더 가는 것이 놓치는 것보다 낫다.
3. 기준 기간을 평가일 직전이 아니라 며칠 띄운다(예: `run_date-10 ~ run_date-4`). 직전 이상이 기준에 섞이지 않지만, 최근의 정상적인 변화(시즌, 예산 증액)를 늦게 반영해 다른 오탐이 생긴다. 또는 이미 open인 알림이 있는 날을 기준 기간에서 제외하는 방법도 있다.
4. "어제 보낸 알림이 재수집 후 해소됐다"는 후속 메시지(스레드 답글)를 보내거나, 일일 요약에 해제 목록을 넣는다. 근본적으로는 전환이 충분히 집계된 뒤(예: 3일 후)에 평가하는 것이 낫다. 대신 알림이 늦어진다. Phase 5~6에서 다룬다.
5. "집행이 멈췄다"는 운영 사건이다. 성과 이상과 다른 채널·담당자에게, 다른 규칙(예: 활성 캠페인인데 광고비 0원 또는 행 없음)으로 알린다. 그리고 "수집 실패로 행이 없음"과 "수집은 됐는데 실제로 0원"을 `ops.pipeline_runs`로 구분해야 한다(Phase 5~6).
</details>

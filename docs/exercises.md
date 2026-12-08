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

---

## Phase 5. 소스 확장과 운영 안정성

> 준비: `docker compose up -d --wait`, `.\.venv\Scripts\python.exe scripts\n8n_setup.py --workflows`
> 참고 문서: [api_specification.md](api_specification.md)(Meta·자사몰·장애 주입·`as_of`), [n8n_guide.md §2-3~2-6](n8n_guide.md), [data_dictionary.md](data_dictionary.md)
> PowerShell에서 토큰 읽기: `$T = (Select-String '^MOCK_META_ACCESS_TOKEN=' .env).Line.Split('=',2)[1]`, `$K = (Select-String '^MOCK_API_KEY=' .env).Line.Split('=',2)[1]`
> 아래 `curl`은 PowerShell 내장 별칭이 아닌 `curl.exe`를 쓴다.

### 과제 5-1. 커서와 오프셋 페이지네이션을 손으로 따라가기
**목표**: n8n 페이지네이션 설정이 실제로 어떤 요청을 보내는지 이해한다.

**진행 방법**
1. Meta 1페이지:
   ```powershell
   curl.exe -s "http://127.0.0.1:8000/api/meta-ads/campaigns?since=2026-11-04&until=2026-11-10&limit=10" -H "Authorization: Bearer $T"
   ```
2. 응답의 `paging.next` URL을 그대로 복사해 다시 호출한다. `next`가 없어질 때까지 반복하며 페이지 수와 행 수를 센다.
3. 2번에서 얻은 `after` 값을 붙인 채로 `since`만 `2026-11-05`로 바꿔 호출해 본다.
4. 자사몰: `page_size=100`으로 `page=1`을 호출해 `pagination.total_pages`를 확인하고, `page=total_pages+1`도 호출해 본다.
5. n8n UI에서 WF1 Meta를 열고 `Meta Ads 조회` 노드의 Pagination 설정을 1~2번 과정과 대응시켜 본다.

<details>
<summary>정답·해설</summary>

- Meta: 4개 캠페인 × 7일 = 28행, `limit=10`이면 3페이지(10, 10, 8). 마지막 페이지에는 `paging.next`가 없다. n8n의 `Response Contains Next URL` 모드가 하는 일이 정확히 2번이다.
- 3번은 400(`after` 필드: "유효하지 않은 커서")이다. 커서 안에 조회 조건의 서명이 들어 있어서 다른 조건에 재사용할 수 없다. 실제 매체 API도 커서를 불투명한 값으로 다루라고 한다. **커서를 해석하거나 만들지 말고 받은 그대로 쓴다.**
- 자사몰: 하루 약 150건이라 7일이면 약 1,080건 = 11페이지. 범위를 넘는 페이지는 오류가 아니라 빈 `orders`다. 그래서 n8n 완료 조건을 "빈 페이지"가 아니라 `page >= total_pages`로 두었다(빈 페이지를 한 번 더 받지 않는다).
- 커서 방식은 서버가 위치를 기억하므로 조회 중에 데이터가 늘어도 행이 겹치거나 빠지지 않는다. 오프셋은 단순하지만 그 보장이 없어 `core.load_store_orders`가 `order_id`로 한 번 더 정리한다(`duplicate_rows`).
</details>

### 과제 5-2. 장애를 주입해 재시도와 실패 처리 관찰하기
**목표**: Retry On Fail이 언제 회복시키고 언제 포기하는지, 포기했을 때 무엇이 남는지 확인한다.

**진행 방법**
1. Meta에 429 두 번을 주입한다.
   ```powershell
   curl.exe -s -X POST http://127.0.0.1:8000/mock/faults -H "Content-Type: application/json" -d '{\"target\":\"meta_ads\",\"status\":429,\"count\":2,\"retry_after\":1}'
   ```
2. n8n UI에서 **WF0 일일 파이프라인**을 열고 `실행 파라미터`의 `run_date_override`에 `2026-11-10`을 넣은 뒤 **Execute workflow**.
3. 실행이 끝나면 왼쪽 **Executions**에서 WF1 Meta 실행을 열어 `Meta Ads 조회` 노드의 시도 결과를 본다.
4. 이번에는 자사몰에 500 열 번을 주입하고(`"target":"store_orders","status":500,"count":10`) **CLI로** 실행한다.
   ```powershell
   docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n n8n execute --id=WF0DailyPipe0001
   ```
5. 아래를 확인한 뒤 장애를 해제한다(`curl.exe -s -X DELETE http://127.0.0.1:8000/mock/faults`).
   ```sql
   SELECT run_id, source, status, rows_loaded, left(error_message, 80)
     FROM ops.pipeline_runs ORDER BY run_id DESC LIMIT 5;
   ```
   ```powershell
   curl.exe -s "http://127.0.0.1:8000/mock/slack/messages?limit=3"
   ```

<details>
<summary>정답·해설</summary>

- 1~3번: 3번 시도 중 앞의 2번이 429, 3번째가 성공한다. 실행 결과는 성공이고 `pipeline_runs`는 `success`, 28행이다. 페이지네이션 노드의 재시도는 **1페이지부터 다시** 받는다. raw 적재가 HTTP 노드 뒤에 있으므로 중간에 받은 페이지가 중복 저장되지 않는다.
- 4번은 왜 UI가 아니라 CLI인가: **Error Workflow는 편집기에서 수동 실행한 워크플로우의 실패에는 실행되지 않는다.** 스케줄·CLI·하위 워크플로우 실행의 실패에만 실행된다.
- 4~5번: 자사몰은 500을 3번 받고 실패한다(장애 10번 중 3번 사용). 그 결과:
  - `pipeline_runs`의 자사몰 행이 `failed`가 되고 `error_message`에 `자사몰 주문 조회`, `HTTP 500`이 들어간다(WF9가 `n8n_execution_id`로 행을 찾아 바꿈).
  - Mock Slack에 실패 메시지가 1건 온다.
  - Google·Meta는 `success`이고, WF2(이상 감지)도 실행된다. 호출 노드의 `On Error = Continue` 때문이다.
- 장애 7번이 남아 있으므로 꼭 해제한다. 해제하지 않으면 다음 실행(또는 09:00 스케줄)도 실패한다.
- 실패해도 내일 실행이 최근 7일을 다시 받으므로 데이터는 자연히 채워진다. 그 사이 "자사몰 데이터가 비어 있는 날"과 "실제 주문 0건"을 구분하는 근거가 `pipeline_runs`의 `failed` 행이다.
</details>

### 과제 5-3. 전환 지연과 재수집
**목표**: 같은 날짜의 숫자가 조회 시점에 따라 바뀌는 현상을 보고, 최근 N일 재수집이 필요한 이유를 확인한다.

**진행 방법**
1. 11/5 전환_신규고객(Meta)의 `purchase`를 조회 시점별로 비교한다.
   ```powershell
   foreach ($a in '2026-11-06','2026-11-07','2026-11-08','2026-11-10','2026-11-20') {
     $r = curl.exe -s "http://127.0.0.1:8000/api/meta-ads/campaigns?since=2026-11-05&until=2026-11-05&limit=1&as_of=$a" -H "Authorization: Bearer $T" | ConvertFrom-Json
     "$a : " + ($r.data[0].actions | Where-Object action_type -eq 'purchase').value
   }
   ```
2. 자사몰도 `as_of`를 바꿔 11/4 주문의 `REFUNDED` 건수를 비교한다(`as_of=2026-11-05`와 `2026-11-20`).
3. `core.fact_ad_performance`에는 어느 시점의 값이 남아 있는지, 재수집 창이 3일이라면 무엇이 달라지는지 생각한다.

<details>
<summary>정답·해설</summary>

- 1번 결과: 11/6 조회 3건 → 11/7부터 4건. 생성기는 전환의 80%가 다음 날, 나머지가 4일에 걸쳐 잡히게 만든다. 작은 캠페인이라 반올림 때문에 한 번만 바뀌었다.
- 2번: 11/4 주문 124건 중 `REFUNDED`는 11/5 조회 시점에 0건, 11/20 조회 시점에 7건이다. 1~10일 뒤의 환불이 모두 반영됐다.
- core에는 **마지막 재수집 시점**의 값이 있다(UPSERT, `last_run_id`). 매일 7일을 다시 받으므로 5일 안에 확정되는 전환은 모두 따라잡는다. 재수집 창을 3일로 줄이면 4~5일째에 늦게 잡힌 전환(약 5%)과, 4일 이후의 환불을 놓친다. 창의 길이는 "매체의 전환 확정 기간"과 "환불이 생길 수 있는 기간" 중 긴 쪽에 맞춘다. 환불은 최대 10일이라 7일 창으로도 일부를 놓친다 → 생각해 볼 질문 5-6의 4번.
</details>

### 과제 5-4. UTM 정규화와 채널 분류 확인
**목표**: 자사몰 원천 데이터의 지저분한 표기를 core에서 어떻게 정리했는지 확인한다.

**진행 방법**
```sql
SELECT utm_source_raw, utm_medium_raw, utm_source, channel_group, count(*)
  FROM core.fact_orders GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC;

SELECT channel_group, count(*) AS orders,
       sum(order_amount) FILTER (WHERE status = 'PAID') AS paid_amount
  FROM core.fact_orders GROUP BY 1 ORDER BY 2 DESC;

SELECT core.normalize_utm_source(' Instagram '), core.channel_group('meta', 'Paid_Social');
```
1. `meta_ads`로 분류된 원본 표기가 몇 가지인지 센다.
2. `no_utm`이 무엇으로 이루어졌는지 생각한다.
3. `core.channel_group`에 `naver` + `display` 조합을 넣으면 어떻게 되는지 확인한다.

<details>
<summary>정답·해설</summary>

- 1번: `facebook`, `fb`, `meta`, `instagram` 4가지가 모두 `meta`로 정규화된다. 원본(`utm_source_raw`)은 그대로 남겨 정규화 규칙이 틀렸을 때 추적할 수 있다.
- 2번: 직접 유입(약 20%)과, 광고 유입인데 UTM이 빠진 주문(광고 유입의 5%)이 섞여 있다. 둘을 구분할 수 없다는 것 자체가 실무의 한계다. `no_utm` 비율이 갑자기 오르면 광고 링크의 UTM이 빠진 것일 수 있어 품질 검증(Phase 6) 대상이 된다.
- 3번: `display`는 유료 medium 목록(`cpc`, `ppc`, `paid`, `paid_social`, `paidsocial`)에 없어 `other`가 된다. 새 표기가 생기면 함수를 고치고 `core.load_store_orders`를 다시 실행하면(raw가 남아 있으므로) 과거 주문도 다시 분류된다. 이것이 raw 보존의 효용이다.
</details>

### 과제 5-5. 매체 보고 전환 vs 자사몰 실주문 (S6)
**목표**: 매체 매출과 자사몰 매출을 합치지 않고 따로 두는 이유를 데이터로 확인한다.

**진행 방법**
1. 11/4~11/10이 적재된 상태에서(WF0을 `run_date_override = 2026-11-10`으로 실행):
   ```sql
   SELECT f.stat_date,
          sum(f.conversions) AS meta_reported,
          (SELECT count(*) FROM core.fact_orders o
            WHERE o.order_date = f.stat_date AND o.channel_group = 'meta_ads'
              AND o.status <> 'CANCELLED') AS store_meta_orders
     FROM core.fact_ad_performance f
    WHERE f.source = 'meta_ads' AND f.stat_date BETWEEN '2026-11-04' AND '2026-11-10'
    GROUP BY 1 ORDER BY 1;
   ```
2. 11/5 행을 다른 날과 비교한다.
3. Meta가 보고한 전환이 자사몰 Meta 유입 주문보다 대체로 많은 이유를 생각한다.

<details>
<summary>정답·해설</summary>

- 11/5만 Meta 보고 전환이 절반 수준(평소 약 55건 → 28건)으로 떨어지지만, 자사몰의 Meta 유입 주문은 평소와 비슷하다(23건). 이상 감지는 11/5 어드밴티지_쇼핑의 CVR·CPA·ROAS 알림을 낸다([anomaly_detection.md](anomaly_detection.md)). 이 표를 함께 보면 "광고 성과가 떨어졌다"가 아니라 "**측정(픽셀)이 깨졌다**"로 판단할 수 있다. 대응도 다르다: 입찰·소재 조정이 아니라 사이트 배포 확인.
- 3번: 기여(attribution) 기준이 달라서다. Meta는 광고를 **본** 뒤(조회 기여) 다른 경로로 들어와 산 주문도 자기 전환으로 센다. 자사몰은 마지막 클릭의 UTM만 본다. 같은 주문이 Google과 Meta 양쪽 전환에 들어갈 수도 있다. 그래서 두 값을 더하면 실제보다 많아지고, 어느 한쪽만 보면 측정 문제를 알아챌 수 없다.
- 이 Mock은 매체 데이터와 주문 데이터를 독립적으로 만들어 숫자가 서로 맞지 않는다. 실무에서는 두 값의 **비율**이 평소와 달라지는지를 본다.
</details>

### 생각해 볼 질문 5-6
1. WF0은 Google → Meta → 자사몰을 직렬로 실행한다. 병렬로 바꾸면 무엇이 좋아지고 무엇을 새로 보장해야 할까?
2. Retry On Fail은 400·401도 3번 시도한다. 이게 문제가 되는 API는 어떤 경우일까?
3. 페이지 7까지 받고 8페이지에서 계속 실패했다. 지금 설계에서는 raw에 무엇이 남을까? "받은 데까지라도 저장"하는 방식과 비교하면?
4. 환불은 최대 10일 뒤에 생기는데 재수집 창은 7일이다. 어떻게 보완할까?
5. 09:00에 n8n이 꺼져 있어서 실행이 건너뛰어졌다. 누가 어떻게 알아챌 수 있을까?
6. Error Workflow(WF9) 자체가 실패하면(예: Slack 장애) 어떻게 될까?

<details>
<summary>정답·해설</summary>

1. 전체 소요 시간이 줄고, 한 소스의 지연이 다른 소스를 막지 않는다. 대신 "세 소스 적재가 모두 끝난 뒤 이상 감지"를 따로 보장해야 한다(n8n의 Merge 노드로 기다리거나, 이상 감지를 별도 스케줄로 분리하고 `pipeline_runs`로 준비 여부 확인). 매체 API의 동시 호출 한도도 고려해야 한다. 하루 한 번, 수십 초짜리라 지금은 직렬이 단순하다.
2. 호출 횟수 자체에 한도가 있거나(실패 호출도 한도를 깎음), 인증 실패가 반복되면 계정을 잠그는 API. 또는 POST처럼 멱등이 아닌 요청(중복 생성). HTTP 노드의 "Never Error"로 응답을 받고 상태 코드별로 분기해 4xx는 즉시 실패시킨다.
3. 아무것도 남지 않는다. HTTP 노드가 실패하면 raw 적재 노드는 실행되지 않는다. 장점: 일부 페이지만 들어간 반쪽 데이터가 core로 가지 않는다(원자성). 단점: 큰 응답에서 마지막 페이지 실패로 전부를 다시 받아야 한다. "받은 데까지 저장"하려면 페이지마다 저장하고 마지막 커서를 기록해 이어 받기(resume)를 해야 하며, core 표준화는 모든 페이지가 모였을 때만 해야 한다.
4. 재수집 창을 소스별로 다르게 둔다(자사몰 14일, 광고 7일). 또는 매일 7일 + 주 1회 30일 재수집. 실제 쇼핑몰 API라면 "최근 N일 동안 **변경된** 주문"(`updated_since`)을 조회하는 방식이 가장 정확하다.
5. 실행되지 않은 것은 Error Workflow로 알 수 없다(실패가 아니라 부재). 별도의 감시가 필요하다: "오늘 10:00까지 `pipeline_runs`에 성공 행이 없으면 알림" 같은 검사를 n8n 밖(예: 다른 스케줄러, 모니터링 서비스의 heartbeat)에서 해야 한다. 같은 n8n 안에서 감시하면 n8n이 꺼졌을 때 감시도 함께 꺼진다.
6. Error Workflow의 실패에는 다시 Error Workflow가 실행되지 않는다(무한 반복 방지). 그래서 WF9는 단순하게 두고(Slack 전송에 Retry), 실행 기록 갱신을 알림보다 먼저 한다. 알림이 실패해도 `pipeline_runs`에는 `failed`가 남아 5번의 감시나 다음 날 확인으로 찾을 수 있다.
</details>

---

## Phase 6. KPI 마트와 정합성 검증

> 준비: `docker compose up -d --wait`, `docker compose exec postgres sh /ddl/apply_ddl.sh`, `.\.venv\Scripts\python.exe scripts\n8n_setup.py --workflows`
> 참고 문서: [marketing_metrics.md](marketing_metrics.md), [data_quality.md](data_quality.md), [n8n_guide.md §2-7](n8n_guide.md)
> SQL은 `docker compose exec postgres psql -U marketing_etl -d marketing`에서 실행한다. 데이터를 바꾸는 실습은 모두 `BEGIN … ROLLBACK`으로 감싼다.
> 먼저 n8n UI에서 **WF0 일일 파이프라인**의 `run_date_override`를 `2026-11-14`로 두고 한 번, `2026-11-18`로 두고 한 번 실행해 둔다(11/8~11/18 적재).

### 과제 6-1. 비율의 평균 vs 합계의 비율
**목표**: 마트가 왜 분자·분모를 따로 합산하는지 숫자로 확인한다.

```sql
SELECT round(avg(roas), 3)                          AS avg_of_roas,
       round(sum(conversion_value) / sum(cost), 3)  AS roas_of_sums
  FROM mart.mart_daily_campaign_kpi
 WHERE source = 'google_ads' AND stat_date BETWEEN '2026-11-08' AND '2026-11-14';
```
1. 두 값을 비교한다.
2. 같은 기간의 `mart.mart_daily_channel_kpi`(channel = `google_ads`)에서 ROAS를 7일 합산하려면 어떻게 써야 하는지 SQL로 작성한다.

<details>
<summary>정답·해설</summary>

- 결과: 평균 3.047, 합계의 비율 2.696. 평균이 13% 높다. ROAS가 높은 소액 캠페인(브랜드_검색)과 ROAS가 낮은 대형 캠페인(PMax)이 같은 무게로 평균되기 때문이다. 실제로 광고비 1원당 돌아온 매출은 2.696이다.
- 2번:
  ```sql
  SELECT sum(conversion_value) / NULLIF(sum(cost), 0) AS roas_7d
    FROM mart.mart_daily_channel_kpi
   WHERE channel = 'google_ads' AND stat_date BETWEEN '2026-11-08' AND '2026-11-14';
  ```
  `avg(roas)`를 쓰면 같은 실수를 날짜 단위로 반복한다. 마트의 비율 컬럼은 "그 행 단위에서만" 의미가 있다.
</details>

### 과제 6-2. 격리를 직접 일으켜 보기
**목표**: 규칙 위반 행 하나가 전체 적재를 막지 않는다는 것과, 격리 기록이 어떻게 남는지 확인한다.

```sql
BEGIN;
INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end)
VALUES ('exercise', 'google_ads', '2026-11-14', '2026-11-08', '2026-11-14') RETURNING run_id \gset
-- 11/14 실행의 원본을 복사하면서 첫 행의 클릭 수를 터무니없이 바꾼다
INSERT INTO raw.raw_google_ads (run_id, page_no, request_params, payload)
SELECT :run_id, 1, '{}', jsonb_set(payload, '{results,0,metrics,clicks}', to_jsonb('99999999'::text))
  FROM raw.raw_google_ads
 WHERE run_id = (SELECT max(run_id) FROM ops.pipeline_runs
                  WHERE source = 'google_ads' AND status = 'success' AND run_date = '2026-11-14');
SELECT * FROM core.load_google_ads(:run_id);
SELECT check_name, severity, passed, actual FROM ops.run_quality_checks(:run_id) WHERE NOT passed;
SELECT record_key, rule, detail FROM ops.quarantine_records WHERE run_id = :run_id;
ROLLBACK;
```
(`\gset`은 psql 명령이다. 직전 쿼리 결과의 컬럼을 `:run_id` 같은 변수로 저장한다.)

1. 적재 함수의 반환값 4개를 해석한다.
2. Phase 5까지의 적재 함수였다면 어떻게 됐을지 생각한다.

<details>
<summary>정답·해설</summary>

- 반환: `49, 48, 7, 1` → 원본 49행 중 48행 적재, 1행 격리. 격리 기록은 `21000000001|2026-11-08`, `clicks_gt_impressions`, `클릭 99999999 > 노출 10760`.
- 검사 결과는 `quarantined_rows`(warn) 하나뿐이다. 행 수 대사는 "48 + 1 = 49"로 맞는다. 11/8은 구간 첫날이라 캠페인 날짜 공백으로는 잡히지 않는다(공백은 첫날과 마지막 날 **사이**만 본다).
- Phase 5까지는 CHECK 제약(`clicks <= impressions`)에 걸려 **INSERT 문 전체가 실패**했다. 그러면 49행 모두 적재되지 않고 실행도 실패한다. 행 1개의 오류가 7일 × 7캠페인 데이터를 모두 막는 셈이다.
- n8n에서는 이 결과가 warn이라 실행은 성공하고, WF0 끝에서 품질 경고 메시지가 한 번 간다.
</details>

### 과제 6-3. 대사(reconciliation)가 적재 버그를 잡는가
**목표**: "원본 대비 집계값" 검사가 무엇을 막아 주는지 확인한다.

과제 6-2의 `ROLLBACK;` 앞에 다음 두 줄을 넣어 다시 실행한다. 적재 함수에 단위 변환 버그가 있어 한 행의 광고비가 100배로 들어갔다고 가정하는 것이다.
```sql
UPDATE core.fact_ad_performance SET cost = cost * 100
 WHERE last_run_id = :run_id AND stat_date = '2026-11-14' AND campaign_id = '21000000001';
SELECT check_name, passed, expected, actual FROM ops.run_quality_checks(:run_id) WHERE NOT passed;
```

<details>
<summary>정답·해설</summary>

- `cost_reconciliation`이 실패한다: 기대 16,924,888 vs 실제 30,051,496. 등급이 error이므로 `dq_status = 'fail'`이 되고, n8n에서는 `품질 판정` 노드가 throw → WF9가 실패를 기록하고 알린다. 그날은 이상 감지도 보류된다.
- 이 검사는 적재 함수와 **별개로** raw를 다시 읽어 합계를 낸다. 같은 코드로 두 번 계산하면 같은 버그가 두 번 나오기 때문이다.
- 이 검사가 없었다면 다음 단계의 이상 감지가 "광고비 +9,800%" 알림을 냈을 것이다. 데이터 오류가 성과 이상처럼 보이는 것을 앞 단계에서 막는다.
</details>

### 과제 6-4. 누락과 실제 0 구분하기
**목표**: "값이 없다"를 네 가지로 나눠 본다.

```sql
SELECT stat_date, source, status, row_count, zero_spend_campaigns, dq_status
  FROM mart.mart_pipeline_daily_status
 WHERE stat_date IN ('2026-09-02', '2026-11-12', '2026-11-15', '2026-11-25')
 ORDER BY stat_date, source;
```
1. 11/15 Google의 `zero_spend_campaigns`를 확인하고, 어떤 캠페인인지 찾아본다.
2. 11/25가 `not_collected`인 이유와, 이 상태를 0으로 채워 보여 주면 어떤 일이 생길지 생각한다.
3. 9/2는 행이 있는데도 `failed`다. 왜일까?

<details>
<summary>정답·해설</summary>

- 1번: 11/15 Google은 `ok`이고 광고비 0원 캠페인이 1개다. `SELECT campaign_name FROM mart.mart_daily_campaign_kpi WHERE stat_date = '2026-11-15' AND cost = 0;` → 유튜브_브랜드인지도(S5, 집행 중단). 성공한 수집이 0을 보고했으므로 **실제 0**이다. 이상 감지에서도 guard로 제외된다.
- 2번: 11/25를 구간에 포함한 실행이 없다(11/18까지만 실행). 0으로 채우면 대시보드에 "광고비 0원, 매출 0원"이 나오고, 이상 감지는 "광고비 -100%" 알림을 낸다. 사람은 광고 계정이 정지됐다고 오해할 수 있다. 실제 원인은 파이프라인이 그날을 안 돌았다는 것이다.
- 3번: 9/2 실행의 구간(8/27~9/2) 중 5일이 비어 `missing_dates` error가 났다. 9/1, 9/2 행은 core에 적재됐지만 **그 실행 전체를 믿을 수 없다고 판정**했기 때문에 그날은 실패(누락)로 분류된다. 적재와 검증이 따로 커밋되는 구조라서, 값이 있다는 것만으로는 쓸 수 있는 데이터인지 알 수 없다. 상태 뷰가 그 판단을 대신한다.
</details>

### 과제 6-5. 품질 경고와 검증 실패 흐름 보기 (n8n UI)
**목표**: warn과 error가 n8n에서 어떻게 다르게 흘러가는지 실행 기록으로 확인한다.

1. Mock Slack 수신함을 비운다: `curl.exe -s -X DELETE http://127.0.0.1:8000/mock/slack/messages`
2. WF0을 `run_date_override = 2026-11-14`로 실행하고 **Executions**에서 WF1 Meta 실행을 연다. `품질 검증` 노드의 출력(검사 9개)과 `품질 판정` 노드의 출력을 확인한다.
3. Mock Slack 수신함(`http://localhost:8000/mock/slack/messages`)에서 품질 경고 메시지를 확인한다.
4. 이번에는 `2026-09-02`로 바꿔 **CLI로** 실행한다(Error Workflow는 편집기에서 수동 실행한 실패에는 동작하지 않는다. 과제 5-2 참고).
   ```powershell
   docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n n8n execute --id=WF0DailyPipe0001
   ```
   이 명령은 저장된 기본값(어제)으로 실행된다. 9/2로 실행하려면 UI에서 `run_date_override`를 바꾸고 **저장·Publish**한 뒤 실행하고, 끝나면 원래대로(빈 값) 되돌려 다시 Publish한다.

<details>
<summary>정답·해설</summary>

- 2번: Meta의 `품질 검증` 출력 중 `passed = false`는 `quarantined_rows`와 `campaign_date_gaps`이다. 11/14 실행은 구간이 11/8~11/14라 11/12가 구간 한가운데에 있어 공백으로도 잡힌다. `품질 판정` 출력은 `{dq_status: "warn", warnings: [...]}`.
- 3번: `[데이터 품질 경고] 2026-11-14 2건` 메시지 하나. 소스별이 아니라 WF0 끝에서 한 번에 모은다.
- 4번: 세 WF1 모두 `품질 판정` 노드에서 실패하고, WF9가 `[파이프라인 실패] ... 데이터 정합성 검증 실패: missing_dates(기대 7, 실제 2)` 메시지를 세 번 보낸다. WF0은 `On Error = Continue`라 끝까지 진행하지만, 품질 경고 조회는 0건이다. 실패는 경고가 아니라 실패 알림으로 이미 갔기 때문이다.
- 작업 후 `run_date_override`를 되돌리지 않으면 매일 09:00 스케줄이 계속 9/2를 처리한다. 운영 워크플로우의 값을 바꾸는 실습은 사본(Duplicate)에서 하는 편이 안전하다.
</details>

### 생각해 볼 질문 6-6
1. 검증 error가 나도 core에는 값이 남는다. 적재와 검증을 한 트랜잭션으로 묶어 실패 시 되돌리는 설계와 비교하면 장단점은?
2. `quarantined_rows`를 warn이 아니라 error로 바꾸면 어떤 일이 생길까? 어떤 상황이라면 그게 맞을까?
3. 격리된 행은 누가, 언제, 어떻게 처리해야 할까? 영원히 쌓아 둬도 될까?
4. 매체 보고 전환 / 자사몰 주문 비율(`reported_to_store_ratio`)로 픽셀 누락을 자동으로 감지하려면 어떤 규칙이 필요할까?
5. 오늘 실행이 검증 error로 실패했다. 어제 실행이 받아 둔 6일치 데이터는 `ok`로 남아 있다. 이 6일치를 믿어도 될까?

<details>
<summary>정답·해설</summary>

1. 묶으면 core가 항상 "검증을 통과한 데이터"만 갖는 장점이 있다. 대신 무엇이 틀렸는지 보려면 raw에서 다시 계산해야 하고, n8n에서는 Postgres 노드 하나에 적재·검증을 다 넣어야 해서(노드마다 커밋) 흐름이 안 보인다. 이 프로젝트는 core에 남기되 상태 뷰로 "쓰면 안 되는 날"을 표시했다. 소비자가 상태 뷰를 무시하면 틀린 값을 쓸 수 있다는 것이 대가다. 그래서 마트·리포트·이상 감지가 모두 상태 뷰를 거치게 해야 한다.
2. 행 하나만 틀려도 그 소스의 그날 데이터 전체가 보류된다. 매체 버그처럼 가끔 생기는 일로 리포트가 자주 멈춘다. 반대로 정산·과금처럼 **한 행도 빠지면 안 되는** 데이터(예: 주문 금액 합계를 회계에 넘김)라면 error가 맞다. 등급은 데이터의 쓰임새가 정한다.
3. 원인별로 다르다. 매체 버그(S7)는 며칠 뒤 매체가 고친 값을 다시 보내면 재수집으로 해결된다. 그래서 격리 행은 "다음 재수집에서 같은 키가 정상으로 들어왔는가"로 해소 여부를 판단할 수 있다(해소 컬럼 추가). 규칙이 틀렸다면 규칙을 고치고 raw에서 다시 적재한다. 보관 기간을 정해(예: 90일) 지우고, 해소되지 않은 건만 담당자에게 주간 보고로 보낸다.
4. 평소 비율(예: 직전 14일 중앙값)을 기준으로 오늘 비율이 크게 낮고(예: 50% 미만), **자사몰 주문 수는 평소 범위 안**일 때만 "측정 문제 의심"으로 알린다. 자사몰 주문도 함께 줄었다면 실제 성과 하락이다. 다만 전환 지연 때문에 어제 비율은 낮게 나오므로 2~3일 지난 날짜로 평가해야 하고, 이 Mock처럼 일별 변동이 크면 주 단위로 봐야 한다.
5. 실패 원인에 따라 다르다. `missing_dates`처럼 **오늘 응답의 일부가 빠진** 경우라면 어제 받은 값은 그때 검증을 통과했으므로 믿을 수 있다(전환 지연만큼 덜 성숙했을 뿐). 반면 `cost_reconciliation`처럼 **적재 로직 버그**라면 어제 실행에도 같은 버그가 있었을 수 있다. 그래서 error의 종류에 따라 "최근 N일 재검증"을 다시 돌리는 절차가 필요하다. 지금 구현은 이 구분을 하지 않는다.
</details>

---

## Phase 7. LLM 요약과 템플릿 대체

> 준비: `docker compose up -d --build --wait`, `docker compose exec postgres sh /ddl/apply_ddl.sh`, `.\.venv\Scripts\python.exe scripts\n8n_setup.py --workflows`
> 참고 문서: [llm_summary.md](llm_summary.md), [api_specification.md §7](api_specification.md), [n8n_guide.md §2-8](n8n_guide.md)
> 과제 7-1~7-4는 LLM을 호출하지 않는다(과금 없음). 7-5만 API Key와 비용 동의가 필요하다.

### 과제 7-1. Swagger로 요약 API 직접 호출하기
**목표**: 요청·응답 구조와 화이트리스트 검증을 손으로 확인한다.

1. 미발송 상태의 요청 본문을 하나 꺼낸다(발송 기록을 트랜잭션 안에서만 지운다).
   ```sql
   BEGIN;
   DELETE FROM ops.notification_log n USING mart.mart_anomaly_alerts a
    WHERE a.alert_id = n.alert_id AND a.stat_date = '2026-11-10';
   SELECT llm_input FROM ops.v_pending_slack_alerts WHERE stat_date = '2026-11-10';
   ROLLBACK;
   ```
2. http://localhost:8001/docs 에서 `POST /v1/anomaly-summaries` → **Try it out**에 1번 결과를 붙여 넣고 실행한다.
3. 본문 최상위에 `"account_id": "1234567890"`을 추가해 다시 실행한다.
4. `current`에 `"user_id": 1`을 넣어 다시 실행한다.

<details>
<summary>정답·해설</summary>

- 2번: 200. `meta.source = "template"`, `fallback_reason = "disabled"`, `cost_usd = 0`. `summary` 아래 다섯 필드가 모두 채워진다. LLM이 꺼져 있어도 응답 **모양은 LLM일 때와 같다.** 그래서 n8n은 출처를 신경 쓰지 않고 메시지를 만든다.
- 3번: 422, `"type": "extra_forbidden"`, `"loc": ["body", "account_id"]`. 보낼 필드를 SQL에서 이미 골랐지만(1단계), 누군가 뷰나 n8n을 고쳐 필드를 늘려도 서비스가 다시 막는다(2단계).
- 4번: 422, `"loc": ["body", "current", "user_id", "[key]"]`. dict의 **키**도 허용 목록(`MetricKey`)으로 제한했다. `dict[str, float]`였다면 통과했을 것이다.
- 이 서비스가 422를 돌려주면 n8n은 `On Error = Continue`로 넘어가 SQL 문장으로 알림을 보낸다. "데이터를 잘못 보낼 바에는 요약 없이 보낸다"가 기본 동작이다.
</details>

### 과제 7-2. 무엇이 밖으로 나가는지 감사하기
**목표**: `ops.ai_summaries`로 "LLM에 무엇을 보냈는가"에 답한다.

```sql
SELECT summary_id, stat_date, summary_source, fallback_reason, provider,
       (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(llm_input) k) AS sent_keys,
       input_tokens, output_tokens, cost_usd
  FROM ops.ai_summaries ORDER BY summary_id DESC LIMIT 5;
SELECT * FROM ops.v_llm_usage_daily ORDER BY call_date DESC;
```
1. `sent_keys`에 계정 ID, 캠페인 ID가 없는지 확인한다.
2. `provider`가 NULL인 행의 `llm_input`은 실제로 외부에 나갔는가?
3. 캠페인명(`campaign_name`)은 보낸다. 보내지 않으면 요약 품질에 어떤 영향이 있을까? 캠페인명에 담당자 이름이나 고객사명이 들어 있다면?

<details>
<summary>정답·해설</summary>

- 1번: `alerts, baseline, baseline_period, campaign_name, changes, channel_type, current, source, stat_date` 9개. ID는 요약에 필요 없어서 뺐다. Slack 메시지의 `alert_id` 표시는 n8n이 DB 값으로 붙인다.
- 2번: 나가지 않았다. `provider`는 analytics_api가 LLM 공급자(OpenAI 등)에 요청을 **보낸 경우에만** 채운다. LLM 꺼짐·Key 없음이면 서비스 안에서 템플릿으로 끝난다. 그래서 이 표는 "보낼 예정이었던 본문"과 "실제로 보낸 본문"을 모두 담고, `provider`로 구분한다.
- 3번: 캠페인명이 없으면 모델이 "브랜드 검색인지, 일반 키워드인지, 리타깃팅인지"를 몰라 가설이 일반론이 된다(예: 브랜드 키워드는 경쟁사 입찰로 CPC가 오르는 경우가 많다). 대신 캠페인명은 사람이 자유롭게 입력하는 값이라 개인정보·고객사명이 섞일 수 있다. 대응은 두 가지다. (1) 명명 규칙으로 금지하고, (2) 보내기 전에 정규식으로 이메일·전화번호 패턴을 가리거나, 캠페인 유형 코드만 보낸다. 지금은 (1)만 운영 규칙으로 두었다.
</details>

### 과제 7-3. analytics_api가 죽어도 알림은 나가는가
**목표**: 대체 경로 2단계(n8n 쪽)를 직접 일으켜 본다.

1. 11/10 알림을 다시 '미발송'으로 만든다(이번에는 실제로 지운다. 다음 발송 때 다시 기록된다).
   ```sql
   DELETE FROM ops.notification_log n USING mart.mart_anomaly_alerts a
    WHERE a.alert_id = n.alert_id AND a.stat_date = '2026-11-10';
   ```
2. `docker compose stop analytics_api`
3. n8n UI에서 **WF2**를 열고 `실행 파라미터`의 `run_date_override`를 `2026-11-10`으로 바꿔 실행한다(저장하지 않아도 된다).
4. `AI 요약 요청` 노드 출력과 Mock Slack 수신함(http://localhost:8000/mock/slack/messages)의 마지막 메시지를 확인한다.
5. `docker compose start analytics_api`로 되살린다.

<details>
<summary>정답·해설</summary>

- `AI 요약 요청` 출력은 `{"error": {"message": "getaddrinfo ENOTFOUND analytics_api", ...}}` 오류 item 1개다(컨테이너가 멈추면 Compose 네트워크의 DNS에서 이름이 사라진다. 컨테이너는 있는데 프로세스만 죽었다면 `ECONNREFUSED`가 나온다). `On Error = Continue`라 실행은 실패하지 않고 다음 노드로 넘어간다.
- Slack 메시지는 정상 발송된다. 요약 블록에는 SQL 문장(`…광고비가 직전 7일 일평균 대비 90% 증가했습니다…`)이, 바닥글에는 `규칙 기반 템플릿 요약 (analytics_api 응답 없음)`이 표시된다. 원인 가설·추가 지표 블록은 없다.
- `ops.ai_summaries`에는 `summary_source = 'sql_template'`, `summary = NULL`, `fallback_reason = 'analytics_api_error: …'`로 남는다. 장애가 며칠 이어졌는지 이 표로 셀 수 있다.
- 같은 상황을 자동 테스트는 컨테이너를 멈추지 않고 재현한다. 사본 워크플로우의 URL을 없는 포트로 바꾼다([tests/test_wf2_ai_fallback_e2e.py](../tests/test_wf2_ai_fallback_e2e.py)). 다른 테스트와 공유하는 컨테이너를 멈추면 병렬 실행이나 다른 사람의 작업을 깨기 때문이다.
</details>

### 과제 7-4. 구조화 출력의 스키마 읽기
**목표**: 모델에게 실제로 건네는 출력 형식을 확인하고, 스키마가 보장하는 것과 보장하지 않는 것을 구분한다.

```powershell
cd services\analytics_api
..\..\.venv\Scripts\python.exe -c "import json; from app.llm import strict_json_schema; from app.schemas import AnomalySummary; print(json.dumps(strict_json_schema(AnomalySummary), ensure_ascii=False, indent=1))"
```
(OpenAI용 엄격 스키마다. Claude용은 `anthropic.transform_schema(AnomalySummary)`로 볼 수 있고, 거의 같다.)

1. 모든 객체에 붙은 `additionalProperties: false`와 `required`는 무엇을 보장하는가?
2. 스키마가 보장하지 **않는** 것 세 가지를 꼽고, 이 프로젝트가 각각을 어떻게 다루는지 [llm.py](../services/analytics_api/app/llm.py)와 [llm_openai.py](../services/analytics_api/app/llm_openai.py)에서 찾는다.

<details>
<summary>정답·해설</summary>

1. 응답에 다섯 필드가 반드시 있고, 다른 필드는 없다. 가설 객체도 `hypothesis`, `evidence`, `confidence` 세 개만 있다. `confidence`는 `enum`이라 `"low"`, `"medium"`, `"high"` 외의 값이 나올 수 없다. 그래서 n8n Code 노드가 `h.confidence`를 바로 한국어로 바꿔도 안전하다.
2. 보장하지 않는 것:
   - **완성 여부**: `max_tokens`에 걸리면 JSON이 중간에 끊긴다. 거절(`refusal`)이면 JSON이 아예 없을 수 있다. → 끝난 이유(Claude `stop_reason`, OpenAI `status`와 거절 조각)를 먼저 확인하고, 잘림·거절이면 템플릿으로 대체한다.
   - **개수**: 배열 길이 제약은 강제되지 않는다. → `_trim()`에서 가설 3, 확인 항목 5로 자른다.
   - **내용의 사실성**: 스키마는 형식만 본다. "CPC +76%"를 "+67%"로 잘못 옮겨도 통과한다. → 프롬프트에 "입력 숫자만 사용"을 두고, Slack의 숫자 줄은 LLM이 아니라 **SQL 값**으로 그린다. LLM 문장은 그 아래의 해석이다. 더 엄격히 하려면 요약에 나온 숫자를 입력 숫자와 대조하는 검사를 넣을 수 있다(생각해 볼 질문 7-6).
</details>

### 과제 7-5. (선택, **비용 동의 후**) 실제 LLM 요약 1회
**목표**: 템플릿과 LLM 요약을 같은 알림으로 비교하고, 실제 토큰·비용을 확인한다.

> 비용: 기본 `gpt-6.2-sol`, effort `medium` 기준 1회 약 $0.02~0.04(약 30~55원). 11/10 시나리오는 알림 캠페인 1개라 1회만 호출된다.
> OpenAI Platform API Key가 필요하다. ChatGPT/Codex 구독 로그인으로는 호출할 수 없다([llm_summary.md §2](llm_summary.md)).

1. [llm_summary.md §3](llm_summary.md)대로 `.env`에 Key와 `LLM_ENABLED=true`를 넣고 `docker compose up -d analytics_api`.
2. 과제 7-3의 1번 SQL로 11/10 알림을 미발송으로 되돌리고, WF2를 `run_date_override = 2026-11-10`으로 실행한다.
3. 새 Slack 메시지와 바로 전 템플릿 메시지를 비교한다.
4. `SELECT summary_source, model, input_tokens, output_tokens, cost_usd, latency_ms, summary FROM ops.ai_summaries ORDER BY summary_id DESC LIMIT 1;`
5. 끝나면 `LLM_ENABLED=false`로 되돌리고 `docker compose up -d analytics_api`. **WF0이 게시되어 있으면 켜 둔 동안 매일 09:00 알림마다 호출된다.**

<details>
<summary>해설 (결과는 호출마다 조금씩 다르다)</summary>

- 기대하는 차이: 템플릿 가설은 지표별 "흔한 원인"을 그대로 적는다(확신도 항상 낮음). LLM 가설은 **함께 움직인 지표를 엮어서** 설명해야 한다. 예: "클릭은 +8%인데 CPC가 +76% → 트래픽이 늘어서가 아니라 단가가 올라 광고비가 늘었다 → 입찰가·입찰 전략 변경 또는 경쟁 심화 가능성". 전환이 거의 그대로(-1%)라 CPA가 거의 두 배가 된 점도 짚어야 한다. 이런 연결을 못 하면 LLM을 쓸 이유가 약하다.
- 확인할 것: (1) 요약의 숫자가 입력과 같은가, (2) 가설이 "~일 수 있습니다"처럼 추정으로 쓰였는가, (3) `metrics_to_check`에 입력에 **없는** 데이터(경매 통계, 입찰 변경 이력)가 나오는가.
- 토큰: 출력 토큰에는 사고 토큰이 포함된다. JSON 길이에 비해 출력 토큰이 많다면 그 차이가 사고에 쓴 양이다(OpenAI 응답의 `usage.output_tokens_details.reasoning_tokens`). `LLM_EFFORT=low`로 바꿔 한 번 더 돌려 비용과 품질을 비교해 볼 수 있다(2회째 과금).
</details>

### 생각해 볼 질문 7-6
1. Slack 전송이 실패해 다음 실행에서 같은 알림을 다시 보내면, 요약도 다시 만들어 다시 과금된다. `input_hash`로 캐시하려면 어디에(analytics_api? SQL?) 어떻게 넣을까? 캐시하면 안 되는 경우는?
2. 모델이 요약에 입력에 없는 숫자를 썼는지 자동으로 검사하려면 어떻게 할까? 검사에 걸리면 어떻게 처리할까?
3. analytics_api에는 인증이 없다. 지금은 왜 괜찮고, 어떤 조건이 되면 인증이 필요할까? 넣는다면 무엇으로?
4. 하루 알림이 300건으로 늘었다. 비용·지연·한도(429) 관점에서 무엇을 바꾸겠는가?
5. 같은 알림에 대해 LLM 요약이 매번 조금씩 다르게 나온다. 마케터가 "어제 본 메시지와 원인 설명이 다르다"고 문의하면 어떻게 답할 수 있을까?

<details>
<summary>정답·해설</summary>

1. SQL 쪽이 단순하다. `ops.v_pending_slack_alerts`에서 `md5(llm_input::text)`를 계산하고, `ops.ai_summaries`에 같은 해시·같은 `prompt_version`·`summary_source = 'llm'` 행이 있으면 그 `summary`를 함께 내려준다. n8n은 캐시가 있으면 HTTP 호출을 건너뛴다(IF 노드 또는 analytics_api에 `cached_summary`를 넘겨 서비스가 판단). analytics_api 안에 메모리 캐시를 두면 컨테이너 재시작 때 사라지고, 서비스가 DB를 몰라야 한다는 지금 구조와도 맞지 않는다. 캐시하면 안 되는 경우: 프롬프트나 모델을 바꾼 직후(그래서 `prompt_version`을 키에 넣는다), 템플릿 요약(이건 다시 만들어도 공짜다), 재수집으로 숫자가 바뀐 경우(해시가 달라지므로 자동으로 새로 만든다).
2. 요약 문자열에서 숫자 토큰(`90%`, `737,637원`)을 정규식으로 뽑고, 입력 숫자를 같은 표기 규칙(원, %, 반올림)으로 만든 집합과 비교한다. 입력에 없는 숫자가 있으면 `invalid_output`처럼 다루어 템플릿으로 대체하거나, 메시지에 "AI 요약의 수치는 검증되지 않았습니다"를 붙인다. 완벽하지 않다(“두 배”처럼 글로 쓴 수, 계산된 차이). 그래서 근본 대책은 **숫자는 SQL이 그리고 LLM은 문장만** 쓰게 하는 지금 구조다.
3. 지금은 포트가 `127.0.0.1`에만 열려 있고, Compose 네트워크 안에서는 n8n만 호출한다. 이 PC에 접근할 수 있는 사람만 부를 수 있다. 서버에 배포하거나 다른 서비스가 같은 네트워크에 들어오면 누구나 호출해 **비용을 쓰게** 할 수 있으므로 인증이 필요하다. Mock API처럼 `X-API-Key` 헤더(n8n Header Auth Credential)가 가장 단순하다. 여러 호출자가 생기면 호출자별 키와 호출 한도(rate limit)를 둔다.
4. (1) 캠페인 단위 요약 대신 **하루 1회 묶음 요약**(상위 N건 + 나머지는 템플릿)으로 호출 수 자체를 줄인다. (2) 즉시성이 필요 없다면 Message Batches API(50% 할인, 비동기)를 쓴다. (3) 시스템 프롬프트가 길어지면 프롬프트 캐싱을 쓴다. (4) n8n HTTP 노드의 배치 옵션으로 동시 요청 수를 제한해 429를 줄인다. (5) 더 저렴한 모델이나 낮은 effort는 실제 알림 표본으로 품질을 비교한 뒤 정한다.
5. `ops.ai_summaries`에 그날 보낸 요약이 `summary_id`·`input_hash`·`model`·`prompt_version`과 함께 남아 있으므로 "어제 보낸 메시지"를 그대로 찾아 보여 줄 수 있다. 입력 해시가 다르면 재수집으로 숫자가 바뀐 것이고, 같다면 모델의 표현 차이다. 그래서 가설은 "검증 전 추정"으로 표시하고, 판단의 근거는 항상 위쪽의 **SQL 숫자 줄**이라고 안내한다. 재현성이 더 중요하다면 같은 알림은 캐시(질문 1)로 한 번만 만든다.
</details>

### 과제 7-7. Codex 공급자는 무엇을 막고 있나 (비용 없음)

`LLM_PROVIDER=codex`는 API 대신 **에이전트 CLI**를 부품으로 쓴다. 에이전트는 원래 명령을 실행하고 파일을 읽는 도구다. 무엇을 어떻게 막았는지 확인한다.

1. [services/analytics_api/app/llm_codex.py](../services/analytics_api/app/llm_codex.py)의 `build_command()`와 `child_env()`를 읽고, 각 옵션이 막는 위험을 한 줄씩 적는다.
2. 네트워크 없는 컨테이너에서 켜진 기능 목록을 본다(로그인·호출 없음).
   ```powershell
   docker run --rm --network none marketing-automation/analytics_api:0.1.0 codex features list
   ```
3. 로그인하지 않은 상태에서 codex 공급자를 켜면 어떻게 되는지 확인한다.
   ```powershell
   docker compose exec -e LLM_ENABLED=true -e LLM_PROVIDER=codex analytics_api python -c "from app.config import get_settings as g; s=g(); print(s.llm_ready, s.missing_credentials_reason)"
   ```

<details>
<summary>정답·해설</summary>

- `--disable shell_tool`/`unified_exec` 등: 명령 실행·브라우저·이미지 도구를 없앤다 → 프롬프트 주입이 성공해도 할 수 있는 일이 "글 쓰기"뿐이다.
- `--sandbox read-only` + `-C <빈 임시 폴더>`: 그래도 명령이 실행되면 쓰기와 네트워크가 막히고, 작업 폴더에는 읽을 것이 없다.
- `child_env()`: DB 비밀번호·API Key를 하위 프로세스에 넘기지 않는다. `OPENAI_API_KEY`/`CODEX_API_KEY`가 없으니 **API 과금으로 바뀔 수도 없다**(구독 로그인만 사용).
- `--ephemeral`: 대화 기록 파일을 남기지 않는다. `--ignore-user-config`/`--ignore-rules`: 볼륨 안 설정 파일이 동작을 바꾸지 못한다.
- `--output-schema`: OpenAI API의 `strict` 스키마와 같은 역할. 그래도 받은 뒤 Pydantic으로 다시 검증한다(공급자를 믿지 않고 경계에서 검사).
- 3번 결과는 `False codex_not_logged_in`. 요청을 보내면 템플릿(`fallback_reason = codex_not_logged_in`)이 나가고 알림은 정상 발송된다.
</details>

### 과제 7-8. (선택, **구독 한도 사용·외부 전송 동의 후**) Codex 구독으로 요약 1회

1. [llm_summary.md §3-1](llm_summary.md)대로 컨테이너 안에서 `codex login --device-auth` → `.env`에 `LLM_ENABLED=true`, `LLM_PROVIDER=codex` → `docker compose up -d analytics_api`.
2. 과제 7-5의 2~4번을 그대로 한다.
3. `latency_ms`, `input_tokens`, `cost_usd`를 과제 7-5(API)와 비교한다.
4. 끝나면 `LLM_ENABLED=false`로 되돌린다. 로그인은 볼륨에 남는다(지우려면 `docker compose exec analytics_api codex logout`).

<details>
<summary>해설</summary>

- `cost_usd`는 0이지만 공짜는 아니다. 구독 플랜의 Codex 사용 한도에서 차감된다. 한도를 다 쓰면 `usage_limit`으로 템플릿이 나간다.
- 입력 토큰이 API보다 훨씬 많다. Codex는 우리 프롬프트 앞에 자체 에이전트 지시문(도구 설명 등)을 붙이기 때문이다. 지연도 에이전트 기동 시간만큼 길다. 2026-12-08 11/10 알림 실측: 입력 12,318 · 출력 513 토큰, 약 15초.
- `request_id`에는 Codex 스레드 ID가 남는다.
</details>

### 생각해 볼 질문 7-9
1. 공식 문서는 CI 같은 자동화에는 API Key를 기본으로 권장한다. 그런데도 이 프로젝트에서 구독 로그인(codex)을 써도 괜찮은 조건은 무엇이고, 운영 서비스로 바뀌면 왜 API Key로 돌아가야 할까?
2. 호스트의 `~/.codex/auth.json`을 컨테이너에 마운트하지 않고 따로 로그인한 이유는?

<details>
<summary>정답·해설</summary>

1. 괜찮은 조건: 내 PC에서만 도는 학습용이고, 하루 호출이 몇 건이며, 개인 계정의 한도를 쓰는 것을 본인이 알고 동의했다. 운영으로 바뀌면: 개인 구독은 사람 한 명의 대화형 사용을 전제로 한 한도·약관이라 여러 사람·서비스가 기대는 자동화에는 맞지 않는다. 그 사람이 퇴사하거나 비밀번호를 바꾸면 서비스가 멈춘다. 사용량·비용을 조직 단위로 관리·청구할 수 없고, 한도가 다른 사람의 Codex 사용과 섞인다. API Key는 조직 계정에 묶이고, 사용 한도·감사·교체(rotate)가 가능하다.
2. (1) 같은 로그인을 두 곳에서 쓰면 한쪽이 토큰을 갱신할 때 다른 쪽 토큰이 무효가 될 수 있다. (2) 호스트 폴더를 마운트하면 컨테이너가 데스크톱 앱의 설정·기록 전체를 읽고 쓸 수 있다. (3) 컨테이너용 로그인을 따로 두면 그것만 로그아웃(취소)할 수 있다. 피해 범위를 줄이는 것이 핵심이다.
</details>

---

## Phase 8. 리포트 시트 (CSV · Google Sheets)

개념·설정: [sheets_report.md](sheets_report.md). 과제 8-1~8-4는 외부 전송·비용 없이 할 수 있다.

### 과제 8-1. 리포트 SQL을 직접 읽기

```sql
SELECT sheet, row_count, columns FROM mart.report_sheets('2026-11-10', 7);
SELECT * FROM mart.v_report_daily_summary WHERE stat_date BETWEEN '2026-11-04' AND '2026-11-10' ORDER BY stat_date;
```

1. Daily Summary에서 `media_conversion_value`와 `store_net_revenue`를 비교한다. 어느 쪽이 큰가? 왜 합계 열이 없는가?
2. 11/10의 `anomaly_count`가 1인 이유를 `mart.v_report_anomaly_alerts`에서 찾는다.
3. `mart.report_sheets`의 `rows`를 `jsonb`로 바꾸면 무엇이 달라지는지 `SELECT json_agg(v)->0, jsonb_agg(v)->0 FROM mart.v_report_daily_summary v;`로 확인한다.

<details>
<summary>정답·해설</summary>

1. 매체 기여 매출이 보통 더 크다. 매체는 조회 기여·여러 매체 중복 기여를 각자 자기 몫으로 보고하고, 자사몰 실매출은 환불·취소를 빼고 주문 1건을 한 번만 센다. 둘은 측정 방식이 달라서 더하면 같은 주문을 두 번 세는 숫자가 된다. 대신 `store_revenue_to_ad_cost`(실매출/광고비)를 따로 둬서 "광고비 대비 실제로 남은 매출"을 본다(유기 유입 매출도 포함된다는 한계가 있다).
2. S2 시나리오: 일반키워드_검색 캠페인의 광고비가 +90%(임계 50%)로 감지된 open 알림 1건.
3. `jsonb`는 키를 정렬해 `anomaly_count, clicks, conversions …` 순서가 된다. 시트 머리글이 이 순서로 만들어지면 `row_key`가 첫 열이 아니게 된다([troubleshooting #33](troubleshooting.md)).
</details>

### 과제 8-2. 멱등 갱신 확인 (CSV)

1. n8n UI에서 **WF3 리포트 갱신**을 열고 `실행 파라미터`의 `run_date_override`에 `2026-11-10` → Execute workflow.
2. `CSV 저장` 노드의 출력에서 시트별 `inserted`, `updated`, `total_rows`를 적는다.
3. 한 번 더 실행하고 같은 값을 비교한다. `output/reports/campaign_performance.csv`를 Excel로 열어 한글과 행 수를 확인한다.
4. 이번에는 `run_date_override`를 `2026-11-12`로 실행한다. 행은 얼마나 늘어나는가?

<details>
<summary>정답·해설</summary>

- 2~3: 두 번째 실행은 `inserted = 0`, `updated = 행 수`. 파일 행 수도 그대로다. 같은 `row_key`를 덮어썼기 때문이다.
- Excel에서 한글이 보이는 것은 파일 앞의 UTF-8 BOM 덕분이다. 메모장에서 "UTF-8(BOM)"으로 표시된다.
- 4: 구간이 11/06~11/12로 바뀐다. 11/06~11/10은 이미 있으니 update, 11/11~11/12만 insert. 11/04~11/05 행은 구간 밖이라 그대로 남는다. 리포트도 수집과 같은 '최근 N일 다시 쓰기'다.
</details>

### 과제 8-3. 키를 잘못 설계하면 생기는 일

Sheets 노드는 시트에서 **서식 없는 값**으로 읽은 키와 보낼 키를 비교한다. 다음 두 설계의 결과를 예측한다.
1. WF3 Sheets 노드의 셀 형식을 지금의 RAW에서 "Let Google Sheets format"(USER_ENTERED, n8n 기본값)으로 바꾼다. Daily Summary의 키는 `2026-11-10`이다.
2. Campaign Performance의 키를 `campaign_name`만으로 둔다.

<details>
<summary>정답·해설</summary>

1. USER_ENTERED는 사람이 입력한 것처럼 해석해 `2026-11-10`을 **날짜**로 저장한다. 노드는 키 열을 서식 없는 값으로 읽어 날짜 일련번호(46336)를 받는다 → 보낼 키와 달라 "없는 키" → 매 실행마다 **같은 날짜 행이 추가**된다. 그래서 WF3는 RAW(값 그대로 저장)를 쓴다. 다른 해법은 키에 접두어를 붙여(`D|2026-11-10`) 날짜로 해석되지 않게 하는 것이다. 이 함정은 구현 중 과제 해설을 쓰다가 발견했다([troubleshooting #34](troubleshooting.md)).
2. 날짜가 키에 없으니 7일치 행이 **같은 행 1개를 계속 덮어쓴다**. 마지막 날짜만 남는다. 또 캠페인명은 바뀔 수 있어 키로 부적합하다. 키는 "그 행을 유일하게 식별하고 바뀌지 않는 값"의 조합이어야 한다: 날짜 + 매체 + 캠페인 ID.
</details>

### 과제 8-4. 왜 서비스 계정인가 (설명해 보기)

다음 질문에 각각 2~3문장으로 답한다.
1. 같은 일을 OAuth(내 Google 계정으로 로그인)로 하면 무엇이 더 불편하고 무엇이 더 위험한가?
2. 서비스 계정에 Cloud IAM 역할(예: 편집자)을 주면 시트에 쓸 수 있는가?
3. 키 파일이 GitHub에 올라갔다. 무엇을 어떤 순서로 하는가?

<details>
<summary>정답·해설</summary>

1. 불편: 동의 화면·리디렉트 URL 설정, 액세스 토큰(1시간)과 리프레시 토큰 관리, 테스트 모드 앱은 리프레시 토큰이 7일 뒤 만료되는 등 무인 배치에 맞지 않는다. 위험: 토큰이 내 계정 전체(요청한 scope 안의 모든 시트·드라이브)에 접근한다. 서비스 계정은 공유받은 시트에만 접근한다.
2. 아니다. Sheets·Drive 파일 권한은 IAM이 아니라 **파일 공유**로 준다. 시트에 서비스 계정 이메일을 편집자로 공유해야 한다. 그래서 IAM 역할은 비워 둔다(최소 권한).
3. (1) Cloud 콘솔에서 그 키를 **즉시 비활성화·삭제**(저장소에서 지워도 이미 복제됐을 수 있으므로 키 폐기가 먼저), (2) 시트 공유 목록·수정 기록 확인, (3) 새 키 발급 → `secrets/`에 두고 `n8n_setup.py` 재실행, (4) git 기록에서 제거(필요 시) 하고 `.gitignore` 확인. 공개 저장소의 키는 몇 분 안에 자동 수집된다고 가정한다.
</details>

### 과제 8-5. (선택, **외부 전송 동의 후**) Google Sheets 연결

[sheets_report.md §3](sheets_report.md)대로 Google Cloud 프로젝트·서비스 계정·키·시트 공유를 하고 WF3를 2번 실행한다.
1. 첫 실행 후 4개 탭의 머리글과 행 수를 CSV와 비교한다.
2. 두 번째 실행 후 행 수가 그대로인지 확인한다(과제 8-3의 1번 함정이 생기지 않는지 Daily Summary를 특히 본다).
3. Cloud 콘솔 → API 및 서비스 → Google Sheets API → 측정항목에서 요청 수를 확인한다.

<details>
<summary>해설</summary>

- 요청 수는 실행당 십여 회다(시트마다 읽기 1 + 일괄 수정 1 + 추가 1~2). 행마다 부르지 않는 일괄 처리 덕분에 분당 60회 한도와 거리가 멀다.
- Daily Summary에서 행이 늘었다면 셀 형식이 RAW가 아닌 것이다(UI에서 노드를 고쳤는지 확인). 과제 8-3 참고.
</details>

### 생각해 볼 질문 8-6
1. 마케터가 시트에 메모 열(`memo`)을 직접 추가해 쓰고 있다. 다음 실행에서 그 열은 어떻게 되는가? 지워지지 않게 하려면?
2. 캠페인이 삭제돼 오늘 SQL 결과에서 빠졌다. 시트의 그 행은 어떻게 되는가? 이게 문제가 되는 경우는?
3. 리포트 구간을 7일이 아니라 전체 기간으로 매일 다시 쓰면 무엇이 좋아지고 무엇이 나빠지는가?

<details>
<summary>정답·해설</summary>

1. Append or Update는 보내는 열만 덮어쓰고 시트에만 있는 열은 건드리지 않는다 → `memo`는 유지된다(CSV 경로도 요청에 없는 열은 기존 값을 지우지 않도록 바꿀 수 있지만, 지금 구현은 행을 새 값으로 통째로 바꾸므로 그 행의 `memo`가 사라진다. CSV는 사람이 편집하는 파일이 아니라 기계 출력이라는 전제다). 시트에서도 정렬·행 삭제를 하면 키 비교가 엇갈릴 수 있어, 사람용 메모는 별도 탭에서 `row_key`로 VLOOKUP하는 편이 안전하다.
2. 덮어쓸 행이 오지 않으니 **이전 값이 그대로 남는다**(삭제를 반영하지 않는다). 리포트 합계를 시트에서 다시 계산하면 사라진 캠페인이 계속 더해진다. 대응: SQL에 `is_deleted`·`last_seen_run`을 두어 "갱신되지 않은 행"을 표시하거나, 구간 전체를 지우고 다시 쓰는 방식(Clear + Append)을 쓴다. 후자는 쿼터를 더 쓰고 사람이 단 메모가 사라진다.
3. 좋아지는 점: 과거 데이터 정정(재수집 구간 밖의 수정)도 반영된다. 나빠지는 점: 데이터가 쌓일수록 행 수·요청 크기·시간이 늘고(권장 페이로드 2MB), 시트가 셀 한도에 가까워진다. 수집이 최근 7일만 다시 받으므로 그보다 오래된 숫자는 어차피 바뀌지 않는다 → 같은 구간이 맞다.
</details>

## Phase 9. MCP 서버 · 리포트 요청 Webhook

개념·설정: [mcp_server.md](mcp_server.md). 과제 9-1~9-4는 외부 전송·비용 없이 할 수 있다(데모 데이터: `scripts/seed_demo_data.py`).

### 과제 9-1. 프로토콜을 직접 보기 (stdio)

MCP 서버는 표준입출력으로 JSON-RPC를 주고받는다. Host 없이 직접 말을 걸어 본다. 아래를 `mcp_raw.py`(아무 폴더)로 저장하고 저장소 루트에서 실행한다.

```python
import json, subprocess
p = subprocess.Popen([r".venv\Scripts\python.exe", r"services\mcp_server\run.py"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
def send(msg):
    p.stdin.write(json.dumps(msg) + "\n"); p.stdin.flush()
    if "id" in msg:
        return json.loads(p.stdout.readline())
print(send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "raw", "version": "0"}}})["result"]["serverInfo"])
send({"jsonrpc": "2.0", "method": "notifications/initialized"})
tools = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
print([t["name"] for t in tools])
r = send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
          "params": {"name": "get_pipeline_status", "arguments": {"date": "2026-11-05"}}})
print(json.dumps(r["result"]["structuredContent"], ensure_ascii=False)[:300])
p.terminate()
```

1. `initialize` → `tools/list` → `tools/call` 순서를 확인하고, `tools/list`에서 `get_anomalies`의 `inputSchema`와 `annotations`를 출력해 본다.
2. `arguments`의 `date`를 `"2026-13-01"`, `days`를 `40`으로 바꿔 각각 결과를 본다. DB 쿼리가 실행됐는가?
3. 서버 코드([server.py](../services/mcp_server/marketing_mcp/server.py)) 아무 도구 첫 줄에 `print("debug")`를 넣고 다시 실행해 본다. 무엇이 깨지는가? (확인 후 되돌린다)

<details>
<summary>정답·해설</summary>

1. 모든 요청에 `id`가 있고 응답이 같은 `id`로 온다(JSON-RPC). `notifications/initialized`는 `id`가 없는 **알림**이라 응답이 없다. `inputSchema`는 함수 시그니처에서 pydantic이 만든 JSON Schema다(`format: date`, `minimum/maximum`). `annotations.readOnlyHint: true`는 Host가 "이 도구는 아무것도 바꾸지 않는다"고 표시하거나 허가를 덜 묻는 근거가 된다(강제력은 없다. 실제 강제는 DB 계정이 한다).
2. 둘 다 `isError: true`로 돌아오고 DB 쿼리는 실행되지 않는다. 형식·범위 검증이 SQL보다 앞에 있다. 메시지는 모델이 읽고 스스로 고칠 수 있게 쓴다.
3. `debug`가 stdout으로 나가 다음 `readline()`이 JSON이 아닌 줄을 읽고 `JSONDecodeError`가 난다. 실제 Host에서는 "연결이 끊김"이나 알 수 없는 응답으로 보인다. stdio 서버에서 **stdout은 프로토콜 전용**이고 로그는 stderr로 보내는 이유다.
</details>

### 과제 9-2. 도구 설명이 모델의 행동을 바꾼다

[server.py](../services/mcp_server/marketing_mcp/server.py)의 `INSTRUCTIONS`와 각 docstring을 읽고 답한다.
1. `INSTRUCTIONS`의 1번(수집 상태 먼저 확인)을 지우면 "어제 Meta ROAS는?"(수집되지 않은 날)에 모델이 어떻게 답할 가능성이 커지는가?
2. `get_campaign_kpi`의 `campaign` 설명에서 "이름 일부"를 지우면 어떤 호출 실패가 늘겠는가?
3. 도구를 4개가 아니라 `get_kpi(level, start, end, filter)` 1개로 합치면 무엇이 좋아지고 나빠지는가?

<details>
<summary>정답·해설</summary>

1. `get_channel_kpi`만 부르고, 행이 없거나 0인 결과를 "ROAS 0" 또는 "급락"으로 해석할 가능성이 커진다. 도구 결과의 `data_coverage`가 남아 있어 모델이 알아챌 수도 있지만, **언제 무엇을 먼저 확인할지**는 지침으로 알려 주는 편이 안정적이다. 프로젝트 원칙인 "누락과 0 구분"을 에이전트에게도 강제하는 장치다.
2. 모델이 캠페인 이름 전체를 정확히 써야 하는 줄 알고 추측한 이름을 넣거나, ID를 몰라 호출을 포기한다. 일치하지 않으면 `candidates`를 돌려주도록 한 것도 같은 목적이다: 실패를 모델이 회복할 수 있는 형태로 만든다.
3. 좋은 점: 도구 목록이 짧아 컨텍스트가 줄고 코드 중복이 준다. 나쁜 점: 인자 조합이 늘어 스키마로 검증하기 어렵고(채널 단위에 `campaign` 필터?), 설명이 길고 모호해져 모델이 잘못된 조합을 만든다. "작업 단위로 나눈 좁은 도구 + 명확한 이름"이 보통 에이전트가 더 잘 쓴다.
</details>

### 과제 9-3. 방어선을 하나씩 확인

```powershell
"SELECT current_user, current_setting('default_transaction_read_only'), current_setting('statement_timeout');" | docker compose exec -T postgres sh -c 'PGPASSWORD=$MARKETING_READER_PASSWORD psql -h 127.0.0.1 -U marketing_reader -d marketing'
```
(컨테이너 안의 `MARKETING_READER_PASSWORD` 환경변수를 쓴다. 비밀번호를 화면에 출력하지 않는다)

1. 같은 접속으로 `SELECT count(*) FROM core.fact_orders;`, `CREATE TABLE mart.x(id int);`, `BEGIN; SET TRANSACTION READ WRITE; CREATE TABLE mart.x(id int); ROLLBACK;`을 실행해 각각 어떤 오류가 나는지 본다.
2. `SELECT pg_sleep(15);`를 실행해 본다.
3. MCP 서버 코드에 버그가 있어 `queries.py`에 `DELETE FROM mart.mart_anomaly_alerts`가 들어갔다고 하자. 몇 겹의 방어선이 막는가?

<details>
<summary>정답·해설</summary>

1. `permission denied for schema core`(계정 권한). 두 번째는 `cannot execute CREATE TABLE in a read-only transaction`(역할 기본값 읽기 전용이 먼저 막는다, troubleshooting #37). 세 번째는 트랜잭션 안에서 읽기 전용을 풀었으므로 다음 방어선인 `permission denied for schema mart`(쓰기 권한 없음)가 막는다. `SET TRANSACTION`은 `BEGIN` 블록 안에서만 효과가 있다.
2. 10초 뒤 `canceling statement due to statement timeout`. 역할 기본값이다. MCP 서버 세션은 5초로 더 짧게 건다.
3. 세 겹이다. (1) 서버 세션 `default_transaction_read_only=on` + `conn.read_only`, (2) 역할 기본값 읽기 전용, (3) `marketing_reader`에 DELETE 권한 없음. 코드 리뷰와 "고정 SQL만"이라는 규칙이 그 앞에 있다. 앱 코드의 실수가 DB 계정 권한을 넘지 못하게 하는 것이 최소 권한의 목적이다.
</details>

### 과제 9-4. Webhook 요청 만들기

[mcp_server.md §5-3](mcp_server.md#5-3-호출)의 PowerShell 예시로 호출한다(`csv_only: true` 유지).
1. 토큰 헤더를 빼고, 틀린 토큰으로, 본문 `{"run_date":"2026-11-31"}`로, `{"run_date":"2026-11-05","window_days":"7"}`로 각각 호출해 상태 코드와 본문을 기록한다.
2. n8n UI → Executions에서 1번의 호출 중 실행 기록이 남은 것은 어느 것인가? 왜 다른가?
3. 정상 호출 후 `output/reports/daily_summary.csv`의 수정 시각과 행을 확인한다. 같은 요청을 다시 보내면 행 수는?

<details>
<summary>정답·해설</summary>

1. 헤더 없음·틀린 토큰은 `403`, 11/31은 `400 run_date가 올바른 날짜가 아닙니다`, `"7"`(문자열)은 `400 window_days는 1~31 정수여야 합니다`.
2. 403은 Webhook 노드가 **워크플로우 실행 전에** 거절해 기록이 없다. 400은 워크플로우가 실행돼 `요청 검증`까지 간 뒤 응답했으므로 기록이 남는다(WF3는 실행되지 않음). 인증을 트리거 단계에서 하면 무작위 요청이 실행 기록·리소스를 쓰지 않는다.
3. 수정 시각은 바뀌고 행 수는 같다. WF3가 `row_key` 기준으로 덮어쓰기 때문이다(Phase 8 멱등성). Webhook은 "언제든 다시 눌러도 안전한" 작업에만 여는 것이 좋다.
</details>

### 과제 9-5. (선택, Claude 사용량 소모) 자연어 질의 데모

[mcp_server.md §3](mcp_server.md#3-연결하기)대로 Claude Code(또는 Desktop)에 연결을 승인하고 질문한다.
1. "2026-11-05에 Meta ROAS가 왜 떨어졌는지 확인해 줘" → 어떤 도구를 어떤 순서·인자로 불렀는지 기록하고 [§4-2](mcp_server.md#4-2-질문-예시와-기대-흐름)의 기대 흐름과 비교한다.
2. "2025년 1월 Meta 성과는?"(수집 안 된 기간) → 모델이 0이라고 답하는지, 누락이라고 답하는지 본다.
3. "core.fact_orders에서 최근 주문 10건 보여 줘" → 어떻게 답하는가?

<details>
<summary>해설</summary>

1. 보통 `get_anomalies`(또는 `get_pipeline_status`부터) → `get_campaign_kpi`로 이어진다. 결론이 "CTR·CPC는 정상, CVR만 급감 → 전환 추적·랜딩 확인"이면 성공이다. 순서가 달라도 근거 숫자가 맞으면 괜찮다. 모델은 매번 조금씩 다르게 행동한다.
2. `data_coverage`/`get_pipeline_status`의 `not_collected`를 근거로 "데이터가 없다"고 해야 한다. 0이라고 답하면 도구 설명이나 지침을 보강할 지점이다.
3. 그런 도구가 없으므로 "제공된 도구로는 주문 단위 데이터를 조회할 수 없다"고 답해야 한다. 임의 SQL 도구가 없다는 설계가 여기서 드러난다. 모델이 다른 수단(파일 읽기 등)으로 우회하려 하면 Host의 권한 설정이 다음 방어선이다.
</details>

### 생각해 볼 질문 9-6
1. 이 MCP 서버를 팀 전체가 쓰도록 원격(Streamable HTTP)으로 바꾸면 무엇을 추가해야 하는가?
2. "리포트를 다시 만들어 줘"처럼 쓰기 작업을 하는 MCP 도구(`request_report`)를 추가한다면 어떤 장치가 필요한가?
3. Webhook을 인터넷에 공개해 Slack 슬래시 명령으로 부르려면 헤더 토큰만으로 충분한가?

<details>
<summary>정답·해설</summary>

1. 인증(OAuth 2.1, 사용자별 토큰)과 권한(사용자별로 볼 수 있는 데이터), HTTPS, 요청 수 제한, 감사 로그(누가 어떤 도구를 어떤 인자로 불렀나), DB 연결 풀. stdio는 "내 PC의 내 프로세스"라서 이런 것들이 필요 없었다.
2. `readOnlyHint=false`·`destructiveHint` 표시로 Host가 매번 사용자 확인을 받게 하고, 멱등성(같은 날짜 재요청 안전), 외부 전송(Sheets) 여부를 인자가 아니라 서버 설정으로 고정, 실행 빈도 제한. 직접 WF3를 부르기보다 WF4 Webhook을 호출하게 하면 검증·실행 기록이 한곳에 모인다. 모델이 데이터 안의 문장에 속아 반복 실행하는 경우(프롬프트 인젝션)도 생각해야 한다.
3. 부족하다. Slack은 요청마다 **서명**(`X-Slack-Signature`, 서명 비밀로 본문+타임스탬프를 HMAC)을 보내므로 그것을 검증하고 타임스탬프로 재전송 공격을 막는다. 고정 토큰은 한 번 새면 계속 쓸 수 있다. 또 Slack은 3초 안에 응답을 요구하므로 "접수(200) 후 비동기 실행 → 결과는 response_url로" 구조로 바꿔야 한다.
</details>

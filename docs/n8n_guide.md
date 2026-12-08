# n8n 가이드

> 기준 버전: **n8n 3.4.5** (`docker-compose.yml`에 고정). 노드 버전: HTTP Request 4.5, Postgres 2.9, Edit Fields(Set) 3.5, Code 2.
> 화면 문구는 버전에 따라 조금 다를 수 있다.

## 1. 핵심 개념

### Workflow와 Node
- **Workflow**: 노드를 선으로 연결한 그래프. 트리거 노드에서 시작한다.
- **Node**: 작업 하나. 트리거(수동 실행·스케줄·웹훅), 액션(HTTP 호출, DB 쿼리), 변환(Set, Code), 흐름 제어(IF, Merge) 등이 있다.

### 노드 사이에서 데이터가 전달되는 방식: items
노드의 입출력은 항상 **item의 배열**이다. item 하나는 `{ "json": { ... } }` 형태의 객체다.

```
[수동 실행] → [{}]                                    1 item
[기준일 계산] → [{run_date, window_start, window_end}]  1 item
[Google Ads 조회] → [{results: [...49행], ...}]        1 item (응답 본문 전체)
[mart 확인] → [{캠페인1}, {캠페인2}, ... {캠페인7}]       7 items (SQL 결과 1행 = 1 item)
```

- 대부분의 노드는 **입력 item마다 한 번씩** 실행된다. 이전 노드가 7개 item을 내보내면 다음 HTTP 노드는 7번 호출된다. 의도하지 않은 반복 호출이 n8n에서 가장 흔한 실수다.
- WF1은 응답 본문 전체를 item 하나로 다뤄 각 노드가 한 번씩만 실행되게 설계했다. 49행을 item 49개로 쪼개면 raw 적재가 49번 일어난다.
- 실행 후 각 노드를 열면 **INPUT / OUTPUT** 패널에서 item을 Table / JSON / Schema 형태로 볼 수 있다.

### Expression
설정값 앞에 `=`을 붙이거나 필드를 **Expression** 모드로 바꾸면 `{{ }}` 안에 JavaScript 식을 쓸 수 있다.

| 문법 | 의미 | WF1 사용 예 |
|---|---|---|
| `$json` | 현재 처리 중인 입력 item | `{{ $json.window_start }}` |
| `$('노드명').first().json` | 이전 특정 노드의 첫 item | `$('응답 검증').first().json.run_id` |
| `$today`, `$now` | 워크플로우 시간대(KST) 기준 오늘 0시 / 현재 시각 (Luxon) | `$today.minus({ days: 1 }).toISODate()` |
| `DateTime` | Luxon 날짜 라이브러리 | `DateTime.fromISO('2026-11-10').minus({ days: 6 })` |
| `$execution.id` | 현재 실행 ID | 실행 기록에 저장해 n8n 실행 이력과 연결 |
| `a \|\| b` | a가 비어 있으면 b | `$json.run_date_override \|\| 어제` |

`$today`가 KST 기준인 이유: 컨테이너의 `GENERIC_TIMEZONE=Asia/Seoul`과 워크플로우 설정의 timezone이 Asia/Seoul이기 때문이다.

### Credential
- API Key, DB 비밀번호 같은 비밀값은 노드에 직접 쓰지 않고 **Credential**로 따로 저장한다. 노드는 Credential을 ID와 이름으로만 참조한다.
- n8n은 Credential을 `N8N_ENCRYPTION_KEY`로 **암호화해** n8n DB(`credentials_entity`)에 저장한다. 이 키를 잃어버리면 저장된 Credential을 복호화할 수 없다.
- 워크플로우 JSON을 export하면 Credential ID·이름만 들어가고 **비밀값은 포함되지 않는다**. 그래서 워크플로우 JSON은 GitHub에 올려도 된다.

이 프로젝트의 Credential:

| 이름 | 타입 | 내용 |
|---|---|---|
| `Mock API Key` | Header Auth | Name `X-API-Key`, Value = `.env`의 `MOCK_API_KEY` |
| `Postgres marketing (ETL)` | Postgres | Host `postgres`, Port `5432`, DB `marketing`, User `marketing_etl`, SSL disable |

> Host가 `localhost`가 아니라 `postgres`이고 Port가 5442가 아니라 5432인 이유는 n8n이 **컨테이너 안에서** 접속하기 때문이다 ([실습 과제 2-4](exercises.md#과제-2-4-컨테이너-네트워크-실험)).

### Airflow DAG와 n8n Workflow 비교

| 관점 | Airflow DAG | n8n Workflow |
|---|---|---|
| 정의 방식 | Python 코드 | GUI 편집 → JSON으로 저장 |
| 실행 단위 | Task (Operator) | Node |
| Task 간 데이터 | XCom (명시적 push/pull, 작은 값 위주) | items가 모든 노드 사이에 자동으로 흐름 |
| 스케줄 의미 | data interval (`ds`는 "처리 대상 구간") | 트리거가 실행된 시각. 처리 구간은 직접 계산(WF1의 `run_date`) |
| 백필 | `airflow dags backfill`, catchup | 내장 기능 없음 → `run_date`를 입력받도록 설계 |
| 재시도 | Task 단위 retries | 노드 설정의 Retry On Fail |
| 강점 | 대규모 배치, 의존성 많은 데이터 파이프라인 | 외부 SaaS 연동(수백 개 내장 노드), 웹훅, 비개발자도 수정 가능 |
| 버전 관리 | 코드라 git 자연스러움 | JSON export를 git에 커밋해야 함 |

이 프로젝트에서 n8n을 고른 이유: 수집량은 작고 **외부 서비스 연동(API, Sheets, Slack, LLM)과 알림**이 중심이며, 마케터 같은 비개발자가 흐름을 보고 수정할 수 있어야 하기 때문이다. Airflow의 `ds`처럼 처리 구간을 다루는 개념이 없어서 `run_date`를 직접 설계했다.

### Code Node와 일반 Node

| 상황 | 선택 | 이유 |
|---|---|---|
| HTTP 호출, DB 쿼리, 필드 지정·이름 변경, 조건 분기 | 일반 Node (HTTP Request, Postgres, Set, IF) | 설정만 봐도 무엇을 하는지 보인다. 인증·재시도·페이지네이션 같은 기능이 내장되어 있다 |
| 여러 필드를 엮는 검증, 반복문, 복잡한 변환 | Code Node | 일반 노드 여러 개를 엮는 것보다 짧고 명확하다 |
| KPI 계산, 이상 판단, 대량 데이터 변환 | **n8n 밖** (SQL, `analytics_api`) | 테스트 가능하고, 데이터가 커져도 n8n 메모리에 부담이 없다 |

WF1에서 Code Node는 **응답 검증 하나뿐**이다. 검증 실패 시 `throw`로 실행을 멈춘다. 숫자·단위 변환은 일부러 하지 않고 SQL에 맡겼다(raw에 원본을 보존하기 위해).

## 2. WF1 수집·적재 (Google Ads) 구조

파일: [n8n/workflows/wf1_ingest_google_ads.json](../n8n/workflows/wf1_ingest_google_ads.json)

```mermaid
flowchart LR
    A[수동 실행] --> B["실행 파라미터<br/>Set"] --> C["기준일 계산<br/>Set + Expression"] --> D["실행 기록 시작<br/>Postgres"]
    D --> E["Google Ads 조회<br/>HTTP Request"] --> F["응답 검증<br/>Code"] --> G["raw 적재<br/>Postgres"]
    G --> H["core 표준화<br/>Postgres: 함수 호출"] --> I["실행 기록 완료<br/>Postgres"] --> J["mart 확인<br/>Postgres"]
```

| 노드 | 하는 일 | 출력 |
|---|---|---|
| 실행 파라미터 | 재처리할 날짜(`run_date_override`), 재수집 일수(7) | 1 item |
| 기준일 계산 | `run_date`(비면 KST 어제), `window_start = run_date - 6` | 1 item |
| 실행 기록 시작 | `ops.pipeline_runs`에 running 행 추가, `run_id` 받기 | 1 item |
| Google Ads 조회 | `GET http://mock_api:8000/api/google-ads/campaigns?date_from&date_to` | 응답 본문 1 item |
| 응답 검증 | 구조·타입·날짜 구간 확인. 실패 시 throw | `{run_id, request_params, payload, rows_fetched}` |
| raw 적재 | 응답 원본을 `raw.raw_google_ads`에 jsonb로 저장 | `{raw_id, run_id}` |
| core 표준화 | `SELECT * FROM core.load_google_ads(run_id)` | `{rows_in_payload, facts_upserted, campaigns_upserted}` |
| 실행 기록 완료 | `status = success`, 행 수 기록 | 1 item |
| mart 확인 | 기준일 캠페인 KPI 조회 (눈으로 확인용) | 캠페인 수만큼 item |

**현재 한계 (Phase 5에서 보완)**: 중간에 실패하면 `pipeline_runs`가 `running`으로 남는다. 재시도·페이지네이션·Schedule Trigger·Error Workflow는 아직 없다.

## 3. 워크플로우 등록 방법

### 방법 A: 스크립트로 import (빠름)
```powershell
.\.venv\Scripts\python.exe scripts\n8n_setup.py   # Credential 2개 + n8n/workflows/*.json
```
- Credential 비밀값은 `.env`에서 읽어 임시 파일로 import한 뒤 즉시 삭제한다.
- 같은 ID로 덮어쓰므로 여러 번 실행해도 된다. **단, UI에서 수정한 워크플로우도 JSON 내용으로 덮어쓴다.** UI에서 고친 내용은 먼저 export해 JSON 파일에 반영한다(아래 §5).

### 방법 B: UI에서 JSON import
1. 왼쪽 메뉴 **Workflows** → 오른쪽 위 **Create Workflow** 옆 메뉴(⋯) 또는 편집기 오른쪽 위 ⋯ → **Import from File**.
2. `n8n/workflows/wf1_ingest_google_ads.json` 선택.
3. Credential이 없는 환경이라면 노드에 경고 아이콘이 뜬다. 각 노드를 열어 Credential을 선택하거나 새로 만든다(§4).

## 4. UI에서 직접 구성하기 (노드별 설정)

빈 워크플로우에서 WF1을 직접 만들어 보는 순서다. 노드 추가: 캔버스의 **+** 버튼 또는 노드 오른쪽 끝의 **+** 클릭 → 검색.

### 4-1. Credential 만들기
1. 왼쪽 메뉴 **Credentials**(또는 Overview → Credentials 탭) → **Create Credential**.
2. **Header Auth** 검색 → Name: `X-API-Key`, Value: `.env`의 `MOCK_API_KEY` → 이름을 `Mock API Key`로 저장.
3. 다시 **Create Credential** → **Postgres** → Host `postgres`, Database `marketing`, User `marketing_etl`, Password `.env`의 `MARKETING_ETL_PASSWORD`, Port `5432`, SSL `Disable` → 저장하면 n8n이 연결 테스트를 한다(초록색 성공 메시지 확인).

### 4-2. Manual Trigger
- 노드: **Trigger manually**. 설정 없음. 편집기 아래 **Execute workflow** 버튼으로 실행한다.

### 4-3. 실행 파라미터 (Edit Fields / Set)
- Mode: **Manual Mapping**
- Fields to Set → **Add Field**
  - `run_date_override` / String / 값 비움
  - `window_days` / Number / `7`

### 4-4. 기준일 계산 (Edit Fields / Set)
- 값 입력칸 오른쪽 **Fixed / Expression** 토글에서 **Expression** 선택 후 입력:
  - `run_date` (String): `{{ $json.run_date_override || $today.minus({ days: 1 }).toISODate() }}`
  - `window_start` (String): `{{ DateTime.fromISO($json.run_date_override || $today.minus({ days: 1 }).toISODate()).minus({ days: $json.window_days - 1 }).toISODate() }}`
  - `window_end` (String): run_date와 같은 식
- Expression 입력칸 아래에 **미리보기 결과**가 바로 표시된다. 이것으로 식을 검증한다.

### 4-5. 실행 기록 시작 (Postgres)
- Credential: `Postgres marketing (ETL)` / Operation: **Execute a SQL query**
- Query:
  ```sql
  INSERT INTO ops.pipeline_runs
    (workflow, source, run_date, window_start, window_end, status, n8n_execution_id)
  VALUES ('wf1_ingest', 'google_ads', $1::date, $2::date, $3::date, 'running', $4)
  RETURNING run_id, run_date::text AS run_date, window_start::text AS window_start, window_end::text AS window_end;
  ```
- Options → **Add option** → **Query Parameters**: `{{ [ $json.run_date, $json.window_start, $json.window_end, $execution.id ] }}`

> **왜 `$1` 파라미터인가?** `'{{ $json.run_date }}'`처럼 값을 SQL 문자열에 직접 끼워 넣으면 값에 따옴표가 섞일 때 쿼리가 깨지고 SQL 인젝션 위험이 생긴다. 파라미터로 넘기면 DB 드라이버가 값을 안전하게 전달한다. 배열 Expression으로 넘기면 JSON처럼 쉼표가 들어간 값도 안전하다.
>
> **왜 `::text`로 돌려받나?** date 타입을 그대로 받으면 JavaScript Date로 바뀌면서 시간대 변환이 끼어들 수 있다. 문자열로 받으면 `2026-11-10` 그대로 다음 노드에 전달된다.

### 4-6. Google Ads 조회 (HTTP Request)
| 설정 | 값 |
|---|---|
| Method | GET |
| URL | `http://mock_api:8000/api/google-ads/campaigns` |
| Authentication | **Generic Credential Type** → Generic Auth Type: **Header Auth** → `Mock API Key` |
| Send Query Parameters | 켜기 → Using Fields Below: `date_from` = `{{ $json.window_start }}`, `date_to` = `{{ $json.window_end }}` |
| Options → Timeout | 30000 (ms) |

- Authentication에서 **Predefined Credential Type**은 n8n이 이미 아는 서비스(Slack, Google 등)용이다. 직접 만든 API는 Generic을 쓴다.
- 노드를 열고 **Execute step**을 누르면 이 노드만 실행해 응답을 바로 볼 수 있다. 이전 노드 출력은 마지막 실행 결과를 재사용한다.

### 4-7. 응답 검증 (Code)
- Mode: **Run Once for All Items**, Language: JavaScript
- 코드는 JSON 파일의 `jsCode`를 참고한다. 핵심 API:
  - `$input.first().json`: 이 노드에 들어온 첫 item
  - `$('실행 기록 시작').first().json`: 다른 노드의 출력
  - `return [{ json: {...} }]`: 출력 item 배열
  - `throw new Error('...')`: 실행을 실패로 멈춤 → Executions 목록에 빨간색으로 남는다

### 4-8. raw 적재 / core 표준화 / 실행 기록 완료 / mart 확인 (Postgres)
JSON 파일의 query와 Query Parameters를 그대로 쓴다. 핵심:
- raw 적재: `JSON.stringify($json.payload)`로 객체를 문자열로 바꾼 뒤 SQL에서 `::jsonb`로 캐스팅한다.
- core 표준화: 로직은 [database/core/010_load_google_ads.sql](../database/core/010_load_google_ads.sql)에 있다. 노드는 호출만 한다.
- 실행 기록 완료: `$('응답 검증').first().json.rows_fetched`처럼 **몇 단계 앞 노드의 값**을 참조한다.

## 5. UI에서 수정한 워크플로우를 git에 반영하기

1. 편집기 오른쪽 위 ⋯ → **Download** → JSON 파일 저장.
2. `n8n/workflows/wf1_ingest_google_ads.json`을 덮어쓰고 `git diff`로 변경 내용을 확인한 뒤 커밋한다.
3. export한 JSON에 Credential 비밀값은 없지만, **pinData**(고정해 둔 테스트 데이터)가 있으면 실제 데이터가 들어갈 수 있으니 커밋 전에 확인한다.

## 6. CLI로 실행하기 (자동 테스트용)

```powershell
docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n n8n execute --id=WF1IngestGAds001
```
- `n8n execute`는 실행 중인 서버와 별개로 **새 n8n 프로세스**를 띄운다. 서버가 이미 Task Broker 포트 5679를 쓰고 있으므로 다른 포트를 지정해야 한다(지정하지 않으면 `port 5679 is already in use`).
- CLI 실행은 입력값을 넘길 수 없다. 그래서 E2E 테스트([tests/test_wf1_e2e.py](../tests/test_wf1_e2e.py))는 `run_date_override`를 고정한 테스트용 사본(`[E2E 테스트용] WF1`)을 import해 실행한다.

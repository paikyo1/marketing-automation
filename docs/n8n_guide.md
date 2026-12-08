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
    A[수동 실행] --> B["실행 파라미터<br/>Set"] --> C["기준일 계산<br/>Set + Expression"]
    T["WF0에서 호출<br/>Execute Workflow Trigger"] --> C
    C --> D["실행 기록 시작<br/>Postgres"]
    D --> E["Google Ads 조회<br/>HTTP Request + Retry"] --> F["응답 검증<br/>Code"] --> G["raw 적재<br/>Postgres"]
    G --> H["core 표준화<br/>Postgres: 함수 호출"] --> I["실행 기록 완료<br/>Postgres"] --> J["mart 확인<br/>Postgres"]
```

| 노드 | 하는 일 | 출력 |
|---|---|---|
| 실행 파라미터 | 재처리할 날짜(`run_date_override`), 재수집 일수(7) | 1 item |
| WF0에서 호출 | WF0이 넘기는 `run_date`, `window_days`를 받는다 (Phase 5) | 1 item |
| 기준일 계산 | `run_date`(WF0 → 수동 override → KST 어제 순), `window_start = run_date - (window_days - 1)` | 1 item |
| 실행 기록 시작 | `ops.pipeline_runs`에 running 행 추가(`n8n_execution_id` 포함), `run_id` 받기 | 1 item |
| Google Ads 조회 | `GET http://mock_api:8000/api/google-ads/campaigns?date_from&date_to` | 응답 본문 1 item |
| 응답 검증 | 구조·타입·날짜 구간 확인. 실패 시 throw | `{run_id, request_params, payload, rows_fetched}` |
| raw 적재 | 응답 원본을 `raw.raw_google_ads`에 jsonb로 저장 | `{raw_id, run_id}` |
| core 표준화 | `SELECT * FROM core.load_google_ads(run_id)` | `{rows_in_payload, facts_upserted, campaigns_upserted}` |
| 실행 기록 완료 | `status = success`, 행 수 기록 | 1 item |
| mart 확인 | 기준일 캠페인 KPI 조회 (눈으로 확인용) | 캠페인 수만큼 item |

Phase 4까지는 WF1 끝에서 WF2를 직접 불렀다. Phase 5부터는 소스가 셋이라 **WF0(오케스트레이터)**이 수집 3개를 차례로 부르고 마지막에 WF2를 부른다(§2-3). 실패하면 Error Workflow(WF9)가 `running`으로 남은 실행 기록을 `failed`로 바꾼다(§2-6).

## 2-1. WF2 이상 감지·알림 구조 (Phase 4)

파일: [n8n/workflows/wf2_detect_alert.json](../n8n/workflows/wf2_detect_alert.json). 판정 규칙은 [anomaly_detection.md](anomaly_detection.md).

```mermaid
flowchart LR
    A[수동 실행] --> B["실행 파라미터"] --> C["기준일 계산"]
    T["WF0에서 호출<br/>Execute Workflow Trigger"] --> C
    C --> D["이상 감지<br/>Postgres: detect_anomalies"] --> E["미발송 알림 조회<br/>Postgres: 뷰"]
    E --> F["Slack 메시지 생성<br/>Code: Block Kit"] --> G["Slack 전송<br/>HTTP POST"]
    G -- 성공 출력 --> H["발송 기록<br/>Postgres"]
    G -- 오류 출력 --> X["전송 실패 처리<br/>Stop and Error"]
```

| 노드 | 하는 일 |
|---|---|
| 수동 실행 / WF0에서 호출 | 트리거가 두 개다. 손으로 특정 날짜를 재처리할 때와 WF0이 수집을 마치고 호출할 때 |
| 기준일 계산 | `$json.run_date`(WF0이 넘김) → `run_date_override`(수동) → KST 어제 순서로 하나를 고른다 |
| 이상 감지 | `SELECT * FROM mart.detect_anomalies($1)`. 판정은 전부 SQL |
| 미발송 알림 조회 | `ops.v_pending_slack_alerts`에서 그날의 미발송 알림. 캠페인 1개 = 1 item |
| Slack 메시지 생성 | 숫자·문장은 SQL이 만든 값을 쓰고, 여기서는 Block Kit 배치만 한다. 대상이 없으면 빈 배열을 반환한다 → **다음 노드가 실행되지 않는다** (IF 노드 없이 분기) |
| Slack 전송 | `POST {{ $env.SLACK_WEBHOOK_URL }}`. item마다 1번 요청 |
| 발송 기록 | 성공한 item의 `alert_ids`를 `ops.notification_log`에 기록 |
| 전송 실패 처리 | 실패한 item이 있으면, 성공분 기록이 끝난 뒤 실행을 실패로 표시 |

### n8n에서 '분기'를 만드는 세 가지 방법

| 방법 | 여기서 쓴 곳 | 언제 |
|---|---|---|
| item이 0개가 되게 하기 | Slack 메시지 생성이 `[]` 반환 | "보낼 게 없으면 끝" 같은 단순 종료. n8n은 입력 item이 없으면 노드를 실행하지 않는다 |
| IF / Switch 노드 | (안 씀) | 조건에 따라 **다른 일**을 해야 할 때. UI에서 분기가 눈에 보이는 장점 |
| 노드의 오류 출력 (`On Error → Continue (using error output)`) | Slack 전송 | 실패한 item만 따로 처리할 때. 성공한 item은 정상 출력으로 계속 간다 |

### Execute Workflow (하위 워크플로우 호출)

Airflow로 치면 `TriggerDagRunOperator(wait_for_completion=True)`에 가깝다.

- 호출하는 쪽(Phase 4는 WF1, Phase 5부터 WF0): **Execute Workflow** 노드. `Workflow Inputs`에 `run_date`를 매핑하고 `Wait For Sub-Workflow Completion`을 켰다. 하위 워크플로우가 실패하면 호출한 쪽도 실패로 표시된다(WF0은 `On Error = Continue`로 막는다, §2-3). 적재는 이미 커밋됐으므로 데이터는 남는다.
- 호출받는 쪽(WF2): **Execute Workflow Trigger**(UI 이름: *When Executed by Another Workflow*). `Input data mode = Define using fields below`로 `run_date`(string)를 받는다.
- **n8n 2.x부터는 하위 워크플로우가 '게시(Publish)'된 상태여야** 호출된다. 초안만 있으면 `Workflow is not active and cannot be executed`. UI에서는 편집기 오른쪽 위 **Publish**, CLI는 `n8n publish:workflow --id=WF2DetectAlert01`. `scripts/n8n_setup.py`는 import한 뒤 자동으로 게시한다(import가 게시 상태를 풀기 때문).
- 게시하면 그 시점의 버전이 고정된다. **하위 워크플로우를 UI에서 고친 뒤에는 다시 Publish해야** 호출할 때 반영된다. 수동 실행(편집기의 Execute)은 초안을 실행하므로 둘이 다르게 동작할 수 있다.

## 2-2. Slack Incoming Webhook

### 개념

Webhook은 "이벤트가 생기면 **상대가 정해 둔 URL로 HTTP 요청을 보내는**" 방식이다. 방향에 따라 두 가지가 있다.

| | 누가 URL을 갖나 | 예 |
|---|---|---|
| **Incoming** Webhook (이번 Phase) | 받는 쪽(Slack)이 URL을 발급하고, 우리가 그 URL로 POST | 알림 보내기 |
| Outgoing / 우리 서버의 Webhook | 우리가 URL을 열고(n8n Webhook Trigger), 상대가 이벤트를 POST | 결제 완료 통지, Phase 9의 리포트 요청 |

Slack Incoming Webhook 요청과 응답:

```http
POST https://hooks.slack.com/services/T000/B000/XXXXXXXX
Content-Type: application/json

{"text": "미리보기·알림용 대체 문구", "blocks": [ ...Block Kit... ]}
```

| 응답 | 의미 | 대응 |
|---|---|---|
| `200` + 본문 `ok` (text/plain, JSON 아님) | 성공 | 발송 기록 |
| `400 invalid_payload`, `400 no_text` | 요청 본문 문제 | 재시도해도 같음. 코드 수정 |
| `403 invalid_token`, `404 no_service` | URL이 틀렸거나 폐기됨 | 재시도 무의미. URL 재발급 |
| `429` | 속도 제한 (채널당 대략 초당 1건) | `Retry-After`만큼 기다렸다 재시도 (Phase 5) |

- **인증 헤더가 없다. URL 자체가 비밀번호다.** 그래서 URL을 워크플로우 JSON, 로그, 스크린샷에 남기면 안 된다. 노출되면 Slack 앱 설정에서 폐기하고 새로 발급한다.
- `text`와 `blocks`를 같이 보내면 채널에는 blocks가, 모바일 푸시·알림 미리보기에는 text가 보인다.
- Mock 수신기(`POST /mock/slack/webhook/{토큰}`)는 위 상태 코드와 응답 형식을 똑같이 흉내 낸다. 받은 메시지는 `GET http://localhost:8000/mock/slack/messages`로 본다.

### Block Kit

메시지를 블록 배열로 꾸미는 Slack의 JSON 형식이다. 이 프로젝트는 `header`(제목), `section`(mrkdwn 본문: `*굵게*`, `• 목록`), `divider`, `context`(작은 회색 글씨)만 쓴다. 모양은 [Block Kit Builder](https://app.slack.com/block-kit-builder)에 JSON을 붙여 넣어 미리 볼 수 있다(로그인 필요, 전송되지는 않음).

### Webhook URL을 n8n에 전달하는 방법

URL이 비밀값이므로 `.env` → 컨테이너 환경변수 `SLACK_WEBHOOK_URL` → HTTP 노드에서 `{{ $env.SLACK_WEBHOOK_URL }}`로 읽는다.

n8n 3.x는 기본으로 노드에서 `$env`를 읽지 못하게 막는다. 그래서 `docker-compose.yml`에 `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`를 넣었다. **위험**: 워크플로우를 편집할 수 있는 사람은 `$env`로 n8n 컨테이너의 **모든** 환경변수(`N8N_ENCRYPTION_KEY`, DB 비밀번호 포함)를 읽을 수 있다. 이 프로젝트는 로컬에서 혼자 쓰고 그 값들이 이미 내 `.env`에 있으므로 허용했다.

여러 사람이 쓰는 환경이라면 다음 중 하나를 쓴다.

| 대안 | 방법 | 비고 |
|---|---|---|
| Slack 앱 Bot Token + n8n Slack Credential | Slack 노드의 *Send Message* (`chat.postMessage`) | 토큰이 Credential에 암호화 저장된다. 실무에서 가장 일반적 |
| n8n External Secrets / Variables | Vault, AWS Secrets Manager 등과 연동 | 유료(Enterprise) 기능 |
| URL을 n8n 밖에서 붙이기 | n8n은 내부 중계 API(예: `analytics_api`)만 호출하고 그 서비스가 Slack으로 보냄 | 서비스가 하나 늘어난다 |

### 실제 Slack으로 바꾸기 (Phase 8, 선택, **동의 후**)

1. https://api.slack.com/apps → *Create New App* → *From scratch* → 워크스페이스 선택.
2. *Incoming Webhooks* 켜기 → *Add New Webhook* → 채널 선택 → URL 복사.
3. `.env`의 `SLACK_WEBHOOK_URL`을 그 URL로 바꾸고 `docker compose up -d`(n8n 재생성).
4. 무료 플랜에서도 쓸 수 있고 호출 비용은 없다. 다만 **실제 외부로 데이터가 나가므로** 캠페인 이름·성과 수치가 Slack에 저장된다는 점을 확인하고 진행한다.

## 2-3. WF0 일일 파이프라인 (오케스트레이터, Phase 5)

파일: [n8n/workflows/wf0_daily_pipeline.json](../n8n/workflows/wf0_daily_pipeline.json)

```mermaid
flowchart LR
    S["매일 09:00<br/>Schedule Trigger"] --> P["실행 파라미터"]
    M[수동 실행] --> P
    P --> C["기준일 계산"] --> G["Google 수집<br/>→ WF1 Google"] --> Me["Meta 수집<br/>→ WF1 Meta"] --> St["자사몰 수집<br/>→ WF1 자사몰"]
    St --> A["이상 감지·알림<br/>→ WF2"] --> R["실행 결과<br/>Postgres: 소스별 마지막 실행"]
```

Airflow로 치면 DAG 하나에 `TriggerDagRunOperator` 4개를 직렬로 둔 모양이다.

| 설정 | 값 | 이유 |
|---|---|---|
| 호출 노드 `Mode` | Run once with all items | 하위 워크플로우를 한 번만 실행 |
| 호출 노드 `Execute Once` (Settings 탭) | 켬 | **앞 노드가 item 7개를 내면 7번 호출된다.** WF1 Google의 마지막 노드(mart 확인)가 캠페인 7개를 내서 Meta 수집이 7번 실행된 적이 있다(troubleshooting 17). 첫 item만 쓰게 고정한다 |
| 호출 노드 `On Error` | Continue (regular output) | 한 소스가 실패해도 다음 소스와 이상 감지는 계속한다. 실패 자체는 하위 워크플로우의 Error Workflow가 기록·알림한다 |
| 호출 노드 `Always Output Data` | 켬 | WF2는 보낼 알림이 없으면 item 0개로 끝난다. 그러면 다음 노드(실행 결과)가 실행되지 않으므로 빈 item이라도 내보내게 한다 |
| 호출 노드 입력 | `run_date`, `window_days`는 `$('기준일 계산')`에서 읽기 | 앞 호출 노드의 출력(하위 워크플로우 결과)이 아니라 기준일을 넘겨야 한다 |
| 워크플로우 `Timezone` | Asia/Seoul | Schedule의 09:00과 `$today`가 KST 기준이 된다 |

**순서를 직렬로 둔 이유**: n8n의 Execute Workflow는 기본적으로 끝날 때까지 기다린다. 소스 3개를 병렬로 돌리려면 `Wait For Sub-Workflow Completion`을 끄거나 큐 모드가 필요한데, 그러면 "세 소스 적재가 끝난 뒤 이상 감지"라는 순서를 따로 보장해야 한다. 하루 한 번, 각 수십 초짜리 작업이라 직렬이 단순하다.

### Schedule Trigger

- 노드: **Schedule Trigger** → `Trigger Rules` → **Custom (Cron)** → `0 9 * * *`. (Interval 방식 `Days / 1 / Hour 9`도 같다.)
- **게시(Publish)된 워크플로우만 스케줄로 실행된다.** 편집기에서 저장만 해서는 돌지 않는다. `scripts/n8n_setup.py`가 WF0을 게시하므로 **설정 이후 n8n 컨테이너가 켜져 있으면 매일 09:00(KST)에 실제로 실행된다.** 끄려면 UI에서 WF0의 Unpublish(또는 컨테이너 중지).
- 매일 09:00이 지난 시점에 컨테이너가 꺼져 있었다면 그날 실행은 건너뛴다(Airflow의 catchup 같은 기능 없음). 빠진 날은 수동 실행에 `run_date_override`를 넣어 재처리한다. 최근 7일 재수집이라 하루 이틀 빠져도 다음 실행에서 채워진다.

## 2-4. WF1 Meta·자사몰: 페이지네이션

파일: [wf1_ingest_meta_ads.json](../n8n/workflows/wf1_ingest_meta_ads.json), [wf1_ingest_store_orders.json](../n8n/workflows/wf1_ingest_store_orders.json). 노드 구성은 WF1 Google과 같고(mart 확인 제외), 조회·검증 노드가 다르다.

HTTP Request 노드 → **Options → Add option → Pagination**.

| 항목 | Meta (커서) | 자사몰 (오프셋) |
|---|---|---|
| Pagination Mode | `Response Contains Next URL` | `Update a Parameter in Each Request` |
| Next URL / Parameter | `{{ $response.body.paging.next }}` | Query `page` = `{{ $pageCount + 1 }}` |
| Pagination Complete When | `Other` | `Other` |
| Complete Expression | `{{ $response.statusCode < 300 && !$response.body.paging?.next }}` | `{{ $response.statusCode < 300 && $response.body.pagination.page >= $response.body.pagination.total_pages }}` |
| Limit Pages Fetched | 50 | 100 |
| Interval Between Requests | 200ms | 100ms |

- `$pageCount`는 지금까지 받은 페이지 수(0부터)다. 첫 요청은 파라미터 없이 나가고, 두 번째 요청부터 `page=2, 3, ...`가 붙는다. 첫 요청도 `page=1`이 되도록 `$pageCount + 1`로 썼다.
- 출력은 **페이지마다 item 1개**다. 그래서 응답 검증 노드가 모든 페이지를 모아 검증하고(빠진 페이지, 중복 행, `total_count` 일치), raw 적재는 페이지마다 1행씩 넣고, core 표준화는 `Execute Once`로 한 번만 호출한다.
- **Complete Expression에 `statusCode < 300 &&`를 꼭 넣는다.** n8n 페이지네이션은 "계속 받을 때"에만 2xx가 아닌 응답을 오류로 처리한다. 429 응답 본문에는 `paging.next`가 없으므로 `!$response.body.paging?.next`만 쓰면 "마지막 페이지"로 판단해 **오류 본문을 정상 페이지로 출력**하고 재시도도 하지 않는다(troubleshooting 18). 이 조건이 있으면 오류 응답은 "아직 안 끝남" → 상태 코드 검사 → 노드 오류 → Retry로 이어진다. 응답 검증 노드도 `{error: ...}` 페이지가 있으면 중단한다(이중 방어).
- 커서 vs 오프셋: 커서는 "어디까지 읽었는가"를 서버가 기억하는 방식이라 조회 중에 데이터가 바뀌어도 행이 빠지거나 겹치지 않는다. 오프셋은 단순하지만 중간에 주문이 들어오면 경계에서 한 행이 두 번 나올 수 있다 → 적재 함수가 `order_id`로 한 번 더 정리한다.

### Bearer Token Credential (Meta)

- **Credentials → Create Credential → Bearer Auth** → Token: `.env`의 `MOCK_META_ACCESS_TOKEN` → 이름 `Mock Meta Token`.
- HTTP 노드: `Authentication = Generic Credential Type`, `Generic Auth Type = Bearer Auth`. 요청마다 `Authorization: Bearer <토큰>` 헤더가 붙는다. 페이지네이션의 다음 페이지 요청에도 자동으로 붙는다.
- Header Auth(Google·자사몰의 `X-API-Key`)와 차이는 헤더 이름과 `Bearer ` 접두사뿐이다. 실제 Meta는 OAuth로 받은 액세스 토큰(만료 있음)을 쓰므로 Phase 8에서 다룬다.

## 2-5. 재시도 (Retry On Fail)

HTTP 노드 → **Settings** 탭.

| 항목 | 값 |
|---|---|
| Retry On Fail | 켬 |
| Max. Tries | 3 (최초 1번 + 재시도 2번) |
| Wait Between Tries (ms) | 3000 (n8n 최대값 5000) |

- 노드 전체를 다시 실행한다. 페이지네이션 노드라면 **1페이지부터 다시 받는다.** 그래서 raw 적재는 HTTP 노드가 끝난 뒤에만 실행되고, 재시도 중에 받은 페이지가 중복 저장되지 않는다.
- `Retry-After` 헤더를 읽지 않고 고정 간격으로 기다린다. Mock은 `retry_after: 1`이라 3초면 충분하다. 실제 API의 한도 초과가 길다면 Code 노드로 헤더를 읽어 기다리거나, 다음 날 재수집에 맡긴다.
- 4xx도 똑같이 재시도한다(n8n은 구분하지 않는다). [api_specification.md §3](api_specification.md) 참고.
- 확인 방법: `POST /mock/faults {"target":"meta_ads","status":429,"count":2,"retry_after":1}` 후 WF0 실행 → 실행 기록의 Meta Ads 조회 노드에 시도 횟수가 남고 결과는 성공. `count`를 3 이상으로 하면 실패 → §2-6.

## 2-6. Error Workflow (WF9 실패 알림)

파일: [n8n/workflows/wf9_error_alert.json](../n8n/workflows/wf9_error_alert.json)

```mermaid
flowchart LR
    E["실패 감지<br/>Error Trigger"] --> O["오류 정리<br/>Code"] --> U["실행 기록 실패 처리<br/>Postgres UPDATE"] --> M["실패 메시지 생성<br/>Code"] --> S["Slack 실패 알림<br/>HTTP POST"]
```

- Airflow의 `on_failure_callback`에 해당한다. 각 워크플로우의 **Settings → Error Workflow**에서 WF9를 지정하면, 그 워크플로우가 실패할 때 n8n이 WF9를 실행한다. WF0·WF1 3개·WF2 모두 지정했다.
- **Error Trigger**의 출력에는 `execution.id`, `execution.lastNodeExecuted`, `execution.error`(message, description, httpCode), `workflow.name`이 들어 있다.
- 실행 기록 실패 처리: `UPDATE ops.pipeline_runs SET status='failed', error_message=... WHERE n8n_execution_id = $1 AND status = 'running'`. 실행 기록 시작 노드가 `$execution.id`를 저장해 두었기 때문에 어느 행인지 찾을 수 있다. 실행 기록이 없는 워크플로우(WF2)가 실패하면 0행이 바뀌므로 `Always Output Data`를 켜서 알림은 계속 보낸다.
- 오류 정리: n8n의 기본 메시지(`The service was not able to process your request`)만으로는 원인을 알 수 없어서 `HTTP 500 {message} - {description}`처럼 상태 코드와 API 응답 메시지를 합친다.
- **Error Workflow도 게시돼 있어야 실행된다.** 수동 실행(편집기의 Execute)에서 난 실패에는 실행되지 않는다. 스케줄·하위 워크플로우·CLI 실행의 실패에는 실행된다.
- Error Workflow는 실패한 실행이 끝난 뒤 **따로(비동기로)** 실행된다. 그래서 E2E 테스트는 WF0 실행 후 `failed` 행이 생길 때까지 잠깐 기다린다.

## 2-7. 품질 검증과 분기 (Phase 6)

WF1 3개 모두 `core 표준화` 뒤에 노드 두 개가 붙었다.

```mermaid
flowchart LR
    C["core 표준화<br/>(격리 포함)"] --> Q["품질 검증<br/>Postgres"] --> J["품질 판정<br/>Code"] --> D["실행 기록 완료"]
    J -. "throw (error)" .-> W["WF9 Error Workflow"]
```

| 노드 | 설정 | 하는 일 |
|---|---|---|
| 품질 검증 | Postgres, `SELECT * FROM ops.run_quality_checks($1::bigint);`, Query Parameters `{{ [ $('응답 검증').first().json.run_id ] }}`, Settings → **Execute Once** | 검사 결과를 DB에 쓰고, 검사마다 1 item(`check_name`, `severity`, `passed`, `expected`, `actual`, `details`)을 낸다 |
| 품질 판정 | Code, Run Once for All Items | `severity = 'error'`이고 `passed = false`인 item이 있으면 `throw new Error(...)`. 없으면 `{dq_status, warnings}` 1 item |
| 실행 기록 완료 | 적재 행 수를 `$('core 표준화').first().json.facts_upserted`에서 읽도록 변경 | 바로 앞 노드가 `core 표준화`에서 `품질 판정`으로 바뀌었기 때문에 `$json`이 아니라 노드 이름으로 참조한다 |

**왜 IF 노드가 아니라 throw인가**: IF 노드로 나누면 실패 쪽 가지에 "실행 기록 실패 처리 → 알림"을 다시 만들어야 한다. throw하면 워크플로우가 실패로 끝나고, Settings에 지정한 Error Workflow(WF9)가 이미 그 일을 한다. 수집 실패와 검증 실패가 **같은 기록·같은 알림 형식**을 쓰게 되는 것이 장점이다. WF9 메시지의 "실패 노드"가 `품질 판정`이면 검증 실패다.

**n8n 노드는 따로 커밋된다**: `core 표준화`가 끝난 시점에 core에는 이미 값이 들어가 있다. 검증이 실패해도 되돌리지 않는다. 대신 그날은 `mart.mart_pipeline_daily_status`에서 `failed`로 분류되어 이상 감지가 보류된다([data_quality.md](data_quality.md)).

### WF0의 품질 경고

`실행 결과 → 품질 경고 조회 → 품질 경고 메시지 → Slack 품질 경고`

- 품질 경고 조회(Postgres): 이번 기준일의 소스별 마지막 성공 실행에서 실패한 검사(warn)만 조회한다. 없으면 **item 0개**라 뒤 노드가 실행되지 않는다(Phase 4의 "빈 배열로 종료" 방식).
- 경고는 소스별로 보내지 않고 WF0 끝에서 한 메시지로 모은다. 사람이 하루에 받는 메시지 수를 줄이기 위해서다.
- 실패(error)는 여기 나오지 않는다. 이미 WF9가 알렸기 때문이다.

## 2-8. AI 요약 (Phase 7)

WF2 `미발송 알림 조회` 뒤에 노드 두 개가 붙었다. 개념·설계는 [llm_summary.md](llm_summary.md).

```mermaid
flowchart LR
    Q["미발송 알림 조회<br/>(+ llm_input)"] --> A["AI 요약 요청<br/>HTTP Request"] --> M["Slack 메시지 생성<br/>Code"]
    M --> L["AI 요약 기록<br/>Postgres"]
    M --> S["Slack 전송"]
```

| 노드 | 설정 | 하는 일 |
|---|---|---|
| AI 요약 요청 | HTTP Request, POST `http://analytics_api:8001/v1/anomaly-summaries`, Body = JSON `{{ JSON.stringify($json.llm_input) }}`, Timeout 120초, Settings → On Error = **Continue** | item(캠페인)마다 1번 호출. 응답 `{summary, meta}`가 item이 된다. 실패하면 `{error}` item이 나온다 |
| Slack 메시지 생성 | Code. `$('미발송 알림 조회').all()`과 `$input.all()`을 **같은 인덱스로** 짝지음 | AI 요약이 있으면 요약·원인 가설·추가 지표·확인 항목 블록을 넣고, 없으면 SQL 문장으로 만든다. 기록용 `ai_record`도 만든다 |
| AI 요약 기록 | Postgres, `jsonb_to_record($1::jsonb)`로 `ai_record`를 펼쳐 `ops.ai_summaries`에 INSERT | 요약·토큰·비용·보낸 입력을 남긴다 |

- **왜 On Error = Continue인가**: 요약은 알림의 부가 정보다. analytics_api가 죽었다고 알림까지 막으면 안 된다. 이전 노드의 실패를 다음 Code 노드가 `r.error`로 확인해 `sql_template`으로 처리한다.
- **왜 인덱스로 짝짓나**: HTTP Request 노드의 출력은 요청 결과로 바뀌어서 원래 알림 정보(`alert_ids`, `alerts`)가 사라진다. 노드는 입력 item 순서대로 1개씩 출력하므로(실패해도 1개), `$('미발송 알림 조회').all()[i]`와 `$input.all()[i]`가 같은 캠페인이다.
- **한 출력에 두 노드 연결**: `Slack 메시지 생성`의 출력이 `AI 요약 기록`과 `Slack 전송` 두 곳으로 간다. 실행 순서 v1에서는 **위쪽(y가 작은) 노드부터** 실행되므로 기록 노드를 위에 두었다. Slack 전송이 실패해 `전송 실패 처리`가 실행을 멈춰도 요약 기록은 이미 남아 있다.
- **Query Parameters에 JSON 넘기기**: 쉼표가 들어간 JSON 문자열은 `{{ [ JSON.stringify($json.ai_record), $execution.id ] }}`처럼 **배열**로 넘긴다. 쉼표로 구분한 문자열로 넘기면 JSON이 쪼개진다.

## 2-9. 리포트 갱신 WF3 (Phase 8)

WF0이 `이상 감지·알림` 다음에 `리포트 갱신`(Execute Workflow → WF3)을 호출한다. 개념·Google 설정은 [sheets_report.md](sheets_report.md).

```mermaid
flowchart LR
    D["리포트 데이터<br/>Postgres"] --> C["CSV 저장<br/>HTTP Request"]
    D --> I{"Sheets 사용?<br/>IF"}
    I -- true --> R["시트별 행 ×4<br/>Code"] --> G["Sheets ×4<br/>Google Sheets"]
```

| 노드 | 설정 | 하는 일 |
|---|---|---|
| 리포트 데이터 | Postgres, `SELECT sheet, key_column, columns, row_count, rows FROM mart.report_sheets($1::date, $2::int)`, Query Parameters `{{ [ $json.run_date, $json.window_days ] }}` | 시트 4개 = item 4개. 각 item의 `rows`가 그 시트의 행 배열 |
| CSV 저장 | HTTP Request, POST `http://analytics_api:8001/v1/reports/csv`, Body = item 그대로(JSON) | item마다 1번(시트마다 1번) 호출 → `output/reports/*.csv` |
| Sheets 사용? | IF, 조건 `{{ $env.GOOGLE_SHEETS_ENABLED === 'true' && !!$env.GOOGLE_SHEETS_SPREADSHEET_ID && !$('기준일 계산').first().json.csv_only }}` is true | false면 그 뒤 노드가 실행되지 않는다(외부 전송 없음). `csv_only`는 Phase 9에서 추가한 입력(WF4 Webhook·E2E 테스트용) |
| (시트) 행 | Code, `$input.all().find(i => i.json.sheet === '...').json.rows.map(row => ({ json: row }))` | 배열 1개를 **행 1개 = item 1개**로 펼친다 |
| Sheets (시트) | Google Sheets, Credential = Service Account, Operation **Append or Update Row**, Document By ID `{{ $env.GOOGLE_SHEETS_SPREADSHEET_ID }}`, Sheet By Name, Mapping **Map Automatically**, Column to match on `row_key`, Options → Cell Format = **Let n8n format (RAW)**, Settings → Retry On Fail 3회 | 키가 같으면 덮어쓰고 없으면 추가. 시트가 비어 있으면 첫 item의 키 순서로 머리글을 만든다 |

- **item과 배열**: n8n 노드는 item마다 실행된다. 시트 행(배열)을 한 item에 담아 두면 HTTP 노드는 시트당 1번 호출된다(CSV 일괄 저장). Sheets 노드는 item 1개를 행 1개로 쓰므로 Code 노드로 펼친다.
- **Sheets 노드가 item마다 API를 부르지 않는 이유**: Append or Update는 시트를 1번 읽고, 수정할 행은 1번의 일괄 수정(batchUpdate), 새 행은 1번의 추가로 보낸다. 그래서 쿼터(분당 60회)를 거의 쓰지 않는다.
- **왜 RAW인가**: 기본값(Let Google Sheets format)은 `2026-11-10`을 날짜로 바꿔 저장하고, 노드는 키를 서식 없는 값(날짜 일련번호)으로 읽어 와 비교한다 → 키가 영원히 일치하지 않아 실행마다 행이 추가된다([sheets_report.md §1-2](sheets_report.md)).
- **시트 이름을 Expression으로 하나의 노드에 넣지 않은 이유**: Append or Update는 시트 이름·키 열을 **첫 item 기준으로 한 번만** 읽는다. 시트마다 노드를 따로 둔다.
- **IF 노드 대신 Credential을 빼면 안 되나**: n8n 3.x는 없는 Credential을 참조하는 노드가 있으면 게시를 거부한다. 그래서 키가 없으면 `n8n_setup.py`가 빈 Credential을 만들고, 실행 여부는 IF로 정한다.

## 2-10. 리포트 요청 Webhook WF4 (Phase 9)

`POST /webhook/report-request`로 원하는 날짜의 리포트(WF3)를 실행한다. 개념·호출 예: [mcp_server.md §5](mcp_server.md#5-리포트-요청-webhook-wf4).

```mermaid
flowchart LR
    W["리포트 요청<br/>Webhook"] --> V["요청 검증<br/>Code"] --> I{"요청 유효?<br/>IF"}
    I -- true --> E["리포트 갱신<br/>Execute Workflow → WF3"]
    I -- false --> R4["잘못된 요청 응답<br/>400"]
    E -- 성공 --> R2["성공 응답<br/>200"]
    E -- "오류 출력" --> R5["실패 응답<br/>500"]
```

| 노드 | 설정 | 하는 일 |
|---|---|---|
| 리포트 요청 | Webhook v2.2, POST, Path `report-request`, Authentication **Header Auth**(Credential `Report Webhook Token`: 이름 `X-Report-Token`, 값 = `.env`의 `REPORT_WEBHOOK_TOKEN`), Respond **Using 'Respond to Webhook' Node** | 헤더가 틀리면 n8n이 바로 403을 준다(실행 기록도 남지 않음) |
| 요청 검증 | Code. 허용 필드 `run_date`·`window_days`·`csv_only`만, `run_date` 형식·실재 날짜·오늘(KST) 이전, `window_days` 1~31 정수, `csv_only` 불리언 | `{valid, errors}` 또는 `{valid, run_date, window_days, csv_only}` 1 item |
| 요청 유효? | IF `{{ $json.valid }}` is true | |
| 리포트 갱신 | Execute Workflow(WF3, Wait For Sub-Workflow Completion), 입력 `run_date`·`window_days`·`csv_only`, Settings → On Error **Continue (using error output)** | WF3가 실패하면 두 번째 출력으로 간다 |
| 성공/실패/잘못된 요청 응답 | Respond to Webhook v1.5, Respond With JSON, Options → Response Code 200/500/400 | 응답 본문을 직접 만든다. `execution_id`로 실행 기록을 찾을 수 있다 |

- **Header Auth Credential**: 값이 n8n DB에 암호화돼 저장되고 워크플로우 JSON에는 Credential ID만 남는다. 그래서 JSON을 커밋해도 토큰이 새지 않는다.
- **Respond to Webhook을 쓰는 이유**: 기본 응답 모드(`When Last Node Finishes`)는 마지막 노드의 출력을 200으로 돌려준다. 상태 코드를 결과에 따라 바꾸려면 응답 노드가 필요하다.
- **On Error = Continue (using error output)**: WF0의 호출 노드처럼 `continueRegularOutput`이면 실패해도 200이 나간다. 호출자에게 실패를 알리려고 오류 출력을 따로 연결했다. WF3 자체의 실패 알림은 WF3의 Error Workflow(WF9)가 보낸다.
- **게시와 재시작**: Webhook은 게시된 버전만 Production URL로 응답하고, CLI로 게시한 경우 n8n을 재시작해야 등록된다([troubleshooting #35](troubleshooting.md)). `n8n_setup.py`가 둘 다 처리한다.

## 3. 워크플로우 등록 방법

### 방법 A: 스크립트로 import (빠름)
```powershell
.\.venv\Scripts\python.exe scripts\n8n_setup.py   # Credential 3개 + n8n/workflows/*.json
# 트리거가 Execute Workflow·Error·Schedule인 워크플로우는 import 후 자동으로 Publish
```
- Credential 비밀값은 `.env`에서 읽어 임시 파일로 import한 뒤 즉시 삭제한다.
- **게시 순서**: 다른 워크플로우를 호출하는 워크플로우(WF0)는 호출 대상이 먼저 게시돼 있어야 게시할 수 있다(`references workflow ... which is not published`). 그래서 스크립트는 전부 import한 뒤 호출 대상(WF1·WF2·WF9) → WF0 순서로 게시한다. import하면 게시가 풀리므로 import를 먼저 모두 끝내야 한다.
- **WF0을 게시하면 매일 09:00(KST)에 자동 실행된다**(§2-3).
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
   (Phase 5) **Bearer Auth** → Token: `.env`의 `MOCK_META_ACCESS_TOKEN` → `Mock Meta Token`.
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
- 트리거가 둘 이상인 워크플로우는 CLI가 Manual Trigger가 아닌 트리거에서 시작할 수 있다. 그래서 테스트용 사본은 Execute Workflow Trigger와 Schedule Trigger를 지우고 import한다.
- 공통 처리는 [tests/n8n_cli.py](../tests/n8n_cli.py)에 모았다: `import_copy`(트리거 제거 + `run_date_override` 고정 + 사본 ID로 import), `execute`, `node_output`, `mock`(Mock API 호출).
- `--rawOutput`의 stdout에는 실행 결과 JSON 앞뒤로 로그가 섞일 수 있다(오류 응답 JSON 조각 포함). `execute`는 줄 맨 앞의 `{`부터 차례로 읽어 `data`·`status` 키가 있는 객체를 고른다(troubleshooting 19).
- WF0 E2E([tests/test_wf0_e2e.py](../tests/test_wf0_e2e.py))는 `/mock/faults`로 Meta 429×2(재시도로 회복), 자사몰 500×10(3번 시도 후 실패)을 넣고 실행해 재시도·실패 기록·실패 알림·나머지 진행을 확인한다.

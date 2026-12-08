# 리포트: Google Sheets와 CSV (Phase 8)

매일 수집·검증·이상 감지가 끝나면 **리포트 시트 4종**을 갱신한다. 마케터가 매일 아침 손으로 하던 "매체별 숫자를 스프레드시트에 옮겨 적기"를 대신하는 단계다.

- **CSV**(기본, 항상): `analytics_api`가 `output/reports/*.csv`에 쓴다. 외부 전송 없음, 인증 불필요.
- **Google Sheets**(선택, 동의·설정 후): n8n의 Google Sheets 노드가 서비스 계정으로 시트를 갱신한다.

두 경로 모두 같은 SQL 결과를 같은 규칙(키 기준 덮어쓰기)으로 쓴다.

```mermaid
flowchart LR
    W0["WF0 일일 파이프라인<br/>… → WF2 이상 감지"] --> W3["WF3 리포트 갱신<br/>run_date, window_days"]
    W3 --> Q["리포트 데이터 (Postgres)<br/>mart.report_sheets(run_date, 7)<br/>시트 4개 = item 4개"]
    Q --> C["CSV 저장 (HTTP)<br/>analytics_api /v1/reports/csv"]
    C --> F["output/reports/*.csv"]
    Q --> I{"Sheets 사용?<br/>GOOGLE_SHEETS_ENABLED<br/>+ 시트 ID"}
    I -- true --> R["시트별 행 펼치기 (Code ×4)"]
    R --> G["Google Sheets ×4<br/>Append or Update (row_key)"]
    I -- false --> X["(끝: 외부 전송 없음)"]
```

---

## 1. 개념

### 1-1. 시트 4종과 키

| 시트 | 1행 = | 키(`row_key`) | 주요 열 |
|---|---|---|---|
| Daily Summary | 날짜 | `2026-11-10` | 전체 광고비·노출·클릭·전환, **매체 기여 매출**, 매체 ROAS, **자사몰 실매출**·결제 주문·AOV, 실매출/광고비, 이상 건수, 파이프라인·품질 상태 |
| Channel Performance | 날짜 × 채널 | `2026-11-10\|google_ads` | 광고 KPI(광고 채널만) + 그 채널 UTM으로 들어온 자사몰 주문·실매출, 자사몰 기준 ROAS, 매체 전환/자사몰 주문 비율 |
| Campaign Performance | 날짜 × 매체 × 캠페인 | `2026-11-10\|google_ads\|21000000002` | 노출·클릭·광고비·전환·기여 매출, CTR·CPC·CPM·CVR·CPA·ROAS |
| Anomaly Alerts | 알림 1건 | `2026-11-10\|google_ads\|21000000002\|spend` | 지표·방향·현재값·기준값·변화율·임계값, 규칙 문장, 최근 AI 요약, Slack 발송 시각 |

- 정의: [database/marts/030_report_sheets.sql](../database/marts/030_report_sheets.sql) (뷰 4개 + `mart.report_sheets()` 함수)
- 계산은 전부 SQL이 끝낸다. n8n과 analytics_api는 **행을 옮겨 쓰기만** 한다(KPI 정의가 한곳에만 있다).
- 매체 기여 매출과 자사몰 실매출은 나란히 두고 **합계 열을 만들지 않는다**(정의가 달라 더하면 의미가 없다).
- 비율은 소수(0.0325 = 3.25%)로 쓴다. 표시 형식(%)은 시트에서 정한다.

### 1-2. 왜 '최근 7일'을 매번 다시 쓰는가 (멱등 갱신)

수집은 매일 최근 7일을 다시 받는다(전환 지연). 그래서 어제 리포트에 적은 11/8 숫자가 오늘 바뀔 수 있다. 리포트도 **같은 7일 구간을 다시 쓴다**.

- 그냥 "추가(Append)"하면 같은 날짜 행이 매일 쌓인다.
- 그래서 **키가 같으면 덮어쓰고, 없으면 추가**(upsert, n8n의 "Append or Update Row")한다. DB의 `ON CONFLICT DO UPDATE`와 같은 개념을 시트에 적용한 것이다.
- 키는 여러 열을 `|`로 이은 **문자열 한 열**(`row_key`)로 만든다. Sheets 노드는 키 열을 1개만 받는다.
- **셀 형식은 RAW(Let n8n format)** 로 쓴다. 기본값인 USER_ENTERED(Let Google Sheets format)는 사람이 입력한 것처럼 해석해 `2026-11-10`을 **날짜**로 바꿔 저장한다. 노드는 키 열을 서식 없는 값(UNFORMATTED_VALUE)으로 읽으므로 날짜는 일련번호(46336)로 돌아오고, 보낼 키 `2026-11-10`과 달라 "없는 키" → 매 실행마다 **중복 행이 추가**된다. Daily Summary의 키가 바로 날짜 하나라 이 함정에 걸린다([troubleshooting #34](troubleshooting.md)). RAW는 문자열은 문자열, 숫자는 숫자로 그대로 저장한다(날짜 열도 ISO 문자열이라 정렬·필터는 그대로 된다).
- 7일 밖의 행은 건드리지 않는다(과거 리포트 보존).

### 1-3. Google API 인증: 서비스 계정 vs OAuth

| | OAuth 2.0 (사용자 동의) | **서비스 계정** (이 프로젝트) |
|---|---|---|
| 누구로 접근 | 로그인한 **사람**의 권한 | 사람이 아닌 **봇 계정**(`xxx@프로젝트.iam.gserviceaccount.com`) |
| 접근 범위 | 그 사람이 볼 수 있는 모든 파일(요청한 scope 안에서) | **명시적으로 공유받은 파일만** |
| 설정 | 동의 화면, 리디렉트 URL, 토큰 갱신 | 키(JSON) 1개 + 시트 공유 |
| 맞는 용도 | 사용자를 대신하는 앱 | 서버·배치 자동화 |

- 서비스 계정은 시트에 **편집자로 공유**해야만 그 시트를 읽고 쓸 수 있다. Cloud 콘솔의 IAM 역할은 Sheets 파일 접근 권한을 주지 않는다(공유가 곧 권한).
- 접근 범위가 "공유한 시트 하나"로 좁아서, 키가 유출돼도 피해가 그 시트로 한정된다.
- 인증 흐름: n8n이 키의 개인키로 서명한 JWT를 Google에 보내 **1시간짜리 액세스 토큰**을 받고, 그 토큰을 `Authorization: Bearer`로 Sheets API에 붙인다. 개인키 자체는 네트워크로 나가지 않는다.

### 1-4. 키 파일 관리

서비스 계정 키(JSON)의 `private_key`는 **기본으로 만료되지 않는 비밀번호**다. Google도 가능하면 키 없는 방식을 쓰라고 권한다(로컬 학습 환경이라 키 방식을 쓴다).

- 저장 위치: `secrets/google-service-account.json` (`.gitignore`의 `secrets/`, `*service-account*.json`). **커밋 금지**.
- `scripts/n8n_setup.py`가 키 파일에서 `client_email`, `private_key`만 꺼내 n8n Credential(`googleApi`, 고정 ID `googleSheetsSA001`)로 넣는다. n8n은 이를 `N8N_ENCRYPTION_KEY`로 암호화해 n8n DB에 저장한다.
- 키 파일이 없으면 같은 ID로 **빈 Credential**(`- 미설정`)만 만든다. n8n 3.x는 존재하지 않는 Credential을 참조하는 노드가 있으면, 그 노드가 실행되지 않더라도 워크플로우 게시를 거부하기 때문이다([troubleshooting #32](troubleshooting.md)).
- 유출이 의심되면: Cloud 콘솔에서 키 비활성화 → 삭제 → 새 키 발급 → `n8n_setup.py` 재실행.

### 1-5. 쿼터와 비용

- Sheets API는 **무료**다(쿼터를 넘어도 과금되지 않고 429로 거절된다).
- 한도: 읽기·쓰기 각각 **프로젝트당 분당 300회, 사용자(=서비스 계정)당 분당 60회**.
- Append or Update 노드 1회 = 시트 읽기 1 + 일괄 수정 1 + 행 추가 1~2회. 4개 시트면 실행당 약 16회로, 한도 안이다. 행마다 API를 부르는 방식(행 수 × 시트 수)이었다면 하루치 100행만으로 한도를 넘는다 → **일괄(batch) 호출이 쿼터 관리의 핵심**이다.
- 429가 나면 노드 재시도(3회, 5초 간격). Google은 지수 백오프를 권장한다.
- 노드는 `A:Z`(26열)까지만 읽는다 → 시트 열은 26개 이하로 설계했다.

### 1-6. CSV 대체 경로

`POST /v1/reports/csv` ([services/analytics_api/app/reports.py](../services/analytics_api/app/reports.py))

- Sheets와 **같은 규칙**: 키가 같으면 덮어쓰기, 새 열은 오른쪽 끝에 추가, 요청에 없는 키의 행은 보존.
- **UTF-8 BOM**으로 쓴다. BOM이 없으면 한국어 Windows의 Excel이 CP949로 읽어 한글이 깨진다.
- 임시 파일에 쓴 뒤 `os.replace`로 교체(원자적). 쓰다가 실패해도 기존 파일이 깨지지 않는다.
- 시트 이름은 허용 목록 4개만 받는다(파일 경로를 요청 값으로 만들지 않는다 → 경로 조작 방지). 열 이름은 `^[a-z_][a-z0-9_]*$`, 열 26개 이하, 키 중복·빈 키는 422.
- CSV는 Sheets를 켜도 **항상** 쓴다. Sheets가 실패하거나 시트를 실수로 지워도 로컬 사본이 남는다.

---

## 2. 구성

| 파일 | 역할 |
|---|---|
| [database/marts/030_report_sheets.sql](../database/marts/030_report_sheets.sql) | 리포트 뷰 4개, `mart.report_sheets(run_date, days)` |
| [n8n/workflows/wf3_report_sync.json](../n8n/workflows/wf3_report_sync.json) | WF3: 리포트 데이터 → CSV 저장, (조건부) Sheets 4개 |
| [n8n/workflows/wf0_daily_pipeline.json](../n8n/workflows/wf0_daily_pipeline.json) | `이상 감지·알림` 다음에 `리포트 갱신`(WF3 호출) 추가 |
| [services/analytics_api/app/reports.py](../services/analytics_api/app/reports.py) | CSV upsert |
| [scripts/n8n_setup.py](../scripts/n8n_setup.py) | 키 파일 → Google Credential (없으면 빈 Credential) |
| `docker-compose.yml` | analytics_api에 `./output/reports` 마운트, n8n에 `GOOGLE_SHEETS_*` 환경변수 |
| [output/sample_reports/](../output/sample_reports/) | 11/04~11/10 Mock 데이터로 만든 CSV 예시 (커밋됨) |

`mart.report_sheets()`는 `rows`를 **jsonb가 아닌 json**으로 돌려준다. jsonb는 키를 정렬해 저장하므로 열 순서가 알파벳순이 된다([troubleshooting #33](troubleshooting.md)). 열 순서는 `columns`로도 함께 준다.

### 환경변수 (`.env`)

| 이름 | 기본값 | 설명 |
|---|---|---|
| `GOOGLE_SHEETS_ENABLED` | `false` | `true`이고 시트 ID가 있을 때만 Sheets 노드가 실행된다 |
| `GOOGLE_SHEETS_SPREADSHEET_ID` | (빈 값) | 시트 URL `https://docs.google.com/spreadsheets/d/<이 부분>/edit` |
| `GOOGLE_SERVICE_ACCOUNT_KEY_FILE` | `secrets/google-service-account.json` | `n8n_setup.py`가 읽는 키 파일 위치 (저장소 기준 경로) |

---

## 3. Google Sheets 연결하기 (**외부 전송 동의 후**)

비용은 없다. 다만 Mock 데이터(캠페인명, 광고 성과 숫자, AI 요약 문장)가 Google로 전송된다. 개인 Google 계정(gmail.com)으로 진행하는 것을 기준으로 쓴다.

### 3-1. Google Cloud 프로젝트와 API

1. https://console.cloud.google.com 에 로그인 → 상단 프로젝트 선택 → **새 프로젝트** (예: `marketing-automation-dev`). 결제 계정은 필요 없다.
2. **API 및 서비스 → 라이브러리**에서 `Google Sheets API` 검색 → **사용**. 같은 방법으로 `Google Drive API`도 사용 설정한다(n8n의 Sheets 노드가 파일 정보를 조회할 때 쓴다).

### 3-2. 서비스 계정과 키

1. **IAM 및 관리자 → 서비스 계정 → 서비스 계정 만들기**. 이름 예: `n8n-sheets`. 역할 부여는 **건너뛴다**(시트 공유로만 권한을 준다).
2. 만든 계정의 이메일(`n8n-sheets@<프로젝트ID>.iam.gserviceaccount.com`)을 복사해 둔다.
3. 그 계정 → **키** 탭 → **키 추가 → 새 키 만들기 → JSON → 만들기**. JSON 파일이 한 번만 다운로드된다(다시 받을 수 없다).
4. 파일을 `C:\Users\paiky\pipeline\secrets\google-service-account.json`으로 옮긴다. 다운로드 폴더에 남은 사본은 삭제한다.
   - "조직 정책으로 키 생성이 차단됨"이 나오면: 2024-05-03 이후 만든 **조직(Workspace)** 은 `iam.disableServiceAccountKeyCreation`이 기본으로 켜져 있다. 개인 gmail 계정의 조직 없는 프로젝트에서는 보통 나오지 않는다.

### 3-3. 스프레드시트 준비와 공유

1. https://sheets.google.com 에서 새 스프레드시트를 만들고, 아래 이름의 **탭 4개**를 만든다(대소문자·띄어쓰기까지 같게).
   `Daily Summary`, `Channel Performance`, `Campaign Performance`, `Anomaly Alerts`
   - 탭은 비워 둔다. 첫 실행 때 노드가 머리글(첫 행)을 만든다.
2. **공유** → 서비스 계정 이메일을 **편집자**로 추가, "알림 보내기"는 끈다.
3. 주소창의 `/d/`와 `/edit` 사이 문자열이 시트 ID다.

### 3-4. 연결

1. `.env`:
   ```
   GOOGLE_SHEETS_ENABLED=true
   GOOGLE_SHEETS_SPREADSHEET_ID=<시트 ID>
   ```
2. 환경변수 반영과 Credential 등록:
   ```powershell
   docker compose up -d n8n
   ```
   ```powershell
   .\.venv\Scripts\python.exe scripts\n8n_setup.py
   ```
   `Google 서비스 계정 Credential 포함: n8n-sheets@...`가 출력되면 된다(키 값은 출력하지 않는다).
3. n8n UI(http://localhost:5678) → **WF3 리포트 갱신** → `실행 파라미터`의 `run_date_override`에 `2026-11-10` → **Execute workflow**. 시트 4개에 행이 채워진다.
4. 같은 실행을 한 번 더 한다 → 행 수가 그대로인지 확인(중복 없음).
5. 끄기: `GOOGLE_SHEETS_ENABLED=false` → `docker compose up -d n8n`. CSV는 계속 쓴다.

> WF0이 게시되어 있으면 켜 둔 동안 매일 09:00에 최근 7일이 시트에 다시 쓰인다.

---

## 4. 테스트

| 테스트 | 내용 | 외부 전송 |
|---|---|---|
| `services/analytics_api/tests/test_reports.py` | CSV upsert: BOM·열 순서·정렬, 재실행 덮어쓰기, 새 열 추가, 구간 밖 행 보존, 경로 조작·열 이름·26열·키 중복 거부 | 없음 |
| `tests/test_wf3_e2e.py` | 실제 n8n으로 WF3 2회: 시트 4종 CSV 저장, SQL과 값 일치, 재실행 시 행 수 그대로, Sheets 꺼짐이면 Sheets 노드 미실행 | 없음 |
| `tests/test_wf0_e2e.py` | WF0이 `리포트 갱신`까지 실행 | 없음 |

Google Sheets 경로는 자동 테스트하지 않는다(실제 계정·외부 전송 필요). `test_wf3_e2e.py`는 테스트 사본의 `Sheets 사용?` 조건을 false로 고정해 `.env`와 상관없이 시트로 보내지 않는다.
`test_wf0_e2e.py`는 **게시된 운영 WF3**를 호출한다. Phase 9부터는 사본이 WF3에 `csv_only=true`를 넘기므로(`tests/n8n_cli.py`의 `report_csv_only`) Sheets를 켠 상태에서도 시트로 보내지 않는다. WF4 Webhook E2E도 `csv_only=true`로 부른다.

### 실제 연결 확인 (2026-12-08)

기준일 2026-11-10으로 WF3를 2회 실행한 뒤, 읽기 전용 임시 워크플로우로 4개 탭을 다시 읽어 확인했다.

| 시트 | 행 (기대) | 중복 `row_key` | 열 |
|---|---|---|---|
| Daily Summary | 7 (7) | 0 | 16 |
| Channel Performance | 42 (42) | 0 | 20 |
| Campaign Performance | 77 (77) | 0 | 17 |
| Anomaly Alerts | 1 (1) | 0 | 18 |

- `row_key`·`stat_date`는 문자열 `2026-11-10` 그대로, 금액·비율은 숫자로 저장됐다(RAW). USER_ENTERED였다면 Daily Summary가 2회차에 14행이 됐을 것이다([troubleshooting #34](troubleshooting.md)).
- 키 파일은 다운로드된 이름(`<프로젝트ID>-<키ID>.json`) 그대로 두면 `n8n_setup.py`가 찾지 못한다 → `secrets/google-service-account.json`으로 이름을 바꾸거나 `.env`의 `GOOGLE_SERVICE_ACCOUNT_KEY_FILE`에 실제 경로를 적는다.

# 데이터 정합성 검증과 격리

> 구현: [core/005_quarantine_rules.sql](../database/core/005_quarantine_rules.sql)(격리), [validation/001_run_quality_checks.sql](../database/validation/001_run_quality_checks.sql)(검증), [marts/004_mart_pipeline_daily_status.sql](../database/marts/004_mart_pipeline_daily_status.sql)(누락 vs 0)
> 테스트: [tests/test_quality_checks.py](../tests/test_quality_checks.py), [tests/test_marts.py](../tests/test_marts.py), [tests/test_wf0_quality_e2e.py](../tests/test_wf0_quality_e2e.py)

## 1. 세 단계의 검사

| 단계 | 위치 | 무엇을 보나 | 실패하면 |
|---|---|---|---|
| ① 응답 구조 검증 | n8n Code 노드(`응답 검증`) | 필수 필드, 숫자 형식, 페이지 완결성, 요청 구간 밖 날짜 | 적재 자체가 불가능 → 실행 실패 |
| ② 행 단위 규칙 (격리) | 적재 함수 안 (`core.quarantine_*`) | 음수, 클릭 > 노출, 필수 값 누락, 모르는 주문 상태, 금액 불일치 | **그 행만** `ops.quarantine_records`로 빼고 나머지는 적재 |
| ③ 실행 단위 검증 | `ops.run_quality_checks(run_id)` | 원본 대비 행 수·금액 대사, 중복, 날짜 누락, 공백, 갱신 안 된 행 | error → 실행 실패·알림·이상 감지 보류 / warn → 진행·경고 |

①과 ②를 나눈 이유: 구조가 깨진 응답은 어떤 행이 어떤 값인지조차 알 수 없어 전부 멈춰야 한다. 구조는 맞는데 값이 이상한 행은 그 행만 빼면 나머지를 믿을 수 있다. CHECK 제약(`core.fact_ad_performance`)은 ②가 놓친 경우를 막는 최후 방어선으로 남겼다. CHECK에 걸리면 INSERT 문 전체가 실패하기 때문에 1차 방어선으로 쓰기에는 너무 거칠다.

## 2. 격리 규칙

| 소스 | 규칙 (`rule`) | 조건 |
|---|---|---|
| 광고 (Google·Meta) | `required_fields` | 날짜·계정·캠페인·노출·클릭·광고비 중 NULL |
| | `negative_value` | 노출·클릭·광고비·전환·전환 매출 중 음수 |
| | `clicks_gt_impressions` | 클릭 > 노출 |
| 자사몰 주문 | `required_fields` | 주문 ID·주문 시각·상태·상품·수량·금액 중 NULL |
| | `invalid_status` | `PAID`, `CANCELLED`, `REFUNDED` 외의 상태 |
| | `invalid_quantity` | 수량 ≤ 0 |
| | `negative_value` | 단가·할인·결제 금액 중 음수 |
| | `amount_mismatch` | 결제 금액 ≠ 단가 × 수량 - 할인 |

- 한 행이 규칙 두 개를 어기면 격리 기록도 2행이다(`UNIQUE (run_id, record_key, rule)`). 같은 run을 다시 적재해도 중복 기록되지 않는다.
- `record`에는 표준화 직전 값을 jsonb로 둔다. 원본 응답은 raw에 그대로 있으므로, 규칙을 고친 뒤 raw에서 다시 적재할 수 있다.
- 격리된 키에 이전 실행이 적재한 값이 core에 있으면 **그 값은 그대로 남는다**(마지막으로 정상 수신한 값). 덮어쓸 새 값을 믿을 수 없기 때문이다.

## 3. 실행 단위 검사

| 검사 | 등급 | 기대 | 왜 필요한가 |
|---|---|---|---|
| `row_count_reconciliation` | error | 원본 고유 키 = 이번 run이 반영한 core 행 + 격리 | 표준화 중 행이 사라지는 버그(조인 누락, 필터 실수) |
| `cost_reconciliation` / `amount_reconciliation` | error | 원본 합계(중복은 뒤 페이지, 격리 제외) = core 합계 | 단위 변환 버그(`costMicros`를 나누지 않음 등). 검사는 적재 함수와 별개로 raw를 다시 읽는다 |
| `primary_key_unique` | error | 구간 안 키 중복 0 | 재실행 중복 적재. PK가 막지만 "막혔다"는 결과를 남긴다 |
| `core_rule_violations` | error | 구간 안 규칙 위반 0 | 격리 도입 전에 들어온 행, 격리 규칙의 빈틈 |
| `missing_dates` | error | 구간의 모든 날짜에 행 존재 | 소스 전체 누락. **0으로 채우지 않고 누락으로 둔다** |
| `payload_duplicate_keys` | warn | 0 | 오프셋 페이지네이션의 경계 중복 |
| `quarantined_rows` | warn | 0 | 격리된 행이 있다 |
| `campaign_date_gaps` | warn | 0 | 캠페인이 구간 안에서 처음·마지막으로 나온 날 사이의 빈 날 |
| `stale_rows` | warn | 0 | 구간 안인데 이번 run이 갱신하지 않은 행 = 원본에서 사라진 캠페인·주문 |

결과는 `ops.data_quality_results`(검사마다 1행)와 `ops.pipeline_runs.dq_status`(`pass` / `warn` / `fail`)에 남는다.

### 등급별 처리 (n8n)

```mermaid
flowchart LR
    L["core 표준화<br/>(격리 포함)"] --> Q["품질 검증<br/>ops.run_quality_checks"] --> J{"품질 판정<br/>Code"}
    J -- "error 실패" --> T["throw"] --> W["WF9: failed 기록<br/>+ 실패 알림"]
    J -- "warn / pass" --> D["실행 기록 완료<br/>success"] --> S["WF0 끝:<br/>품질 경고 메시지"]
```

- error는 **새 알림 경로를 만들지 않고** 기존 Error Workflow(WF9)에 맡긴다. 그래서 "수집 실패"와 "검증 실패"가 같은 방식으로 기록되고 알려진다. 메시지의 실패 노드가 `품질 판정`이면 검증 실패다.
- 적재는 검증보다 먼저 끝나므로 error여도 core에는 값이 들어가 있다(n8n Postgres 노드는 노드마다 따로 커밋). 대신 그날은 `failed`로 분류되어 이상 감지·리포트에 쓰이지 않는다. 적재와 검증을 한 트랜잭션으로 묶어 되돌리는 방법도 있지만, 그러면 "무엇이 틀렸는지" 볼 데이터도 사라진다. 이 프로젝트는 **보존하고 표시하는 쪽**을 택했다.

## 4. 누락 vs 실제 0

`mart.mart_pipeline_daily_status`: 날짜 × 소스 = 1행.

| status | 조건 | 의미 |
|---|---|---|
| `ok` | 그 날짜를 구간에 포함한 성공 실행이 있고 행도 있다 | 데이터 있음. 안의 0은 **실제 0** (`zero_spend_campaigns`로 셈. 예: S5 11/15 유튜브) |
| `no_rows` | 성공했는데 행이 없다 | 누락 (API가 빈 응답) |
| `failed` | 성공 실행이 없고 마지막 시도가 실패 (수집 오류 또는 검증 error) | 누락 |
| `running` | 성공 실행이 없고 수집 중 | 아직 모름 |
| `not_collected` | 그 날짜를 포함한 실행이 없다 | 누락 (스케줄이 안 돈 날) |

- 핵심은 "행이 없다"만으로는 판단하지 않는다는 것이다. **수집이 성공했다는 기록**이 있어야 0을 0으로 믿는다.
- 이상 감지(`mart.detect_anomalies`)는 평가일에 `ok`인 소스만 평가한다. `ok`가 아닌 소스의 기존 알림은 해제하지 않는다. 못 본 것이지 정상이 된 것이 아니기 때문이다.
- `ok` 판정은 "마지막 **성공** 실행" 기준이다. 오늘 실행이 실패해도 어제 실행이 그 날짜를 받아 두었다면 `ok`이다(최근 7일 재수집이라 대부분의 날짜는 여러 실행에 포함된다). 그래서 기준일(run_date)만 새로 실패하고 지난 날짜는 이전 값으로 남는다.

## 5. 검증 리포트 (2026-12-08 기준 E2E 실행 결과)

```sql
SELECT r.run_date, r.source, r.status, r.dq_status, r.rows_fetched, r.rows_loaded, r.rows_quarantined,
       string_agg(d.check_name, ', ' ORDER BY d.check_name) FILTER (WHERE NOT d.passed) AS failed_checks
  FROM (SELECT DISTINCT ON (run_date, source) * FROM ops.pipeline_runs
         WHERE workflow = 'wf1_ingest' ORDER BY run_date, source, run_id DESC) r
  LEFT JOIN ops.data_quality_results d USING (run_id)
 GROUP BY 1, 2, 3, 4, 5, 6, 7 ORDER BY 1, 2;
```

| 기준일 | 소스 | 상태 | 검증 | 받은 행 | 적재 | 격리 | 실패한 검사 | 설명 |
|---|---|---|---|---|---|---|---|---|
| 9/2 | 3개 소스 | failed | fail | - | - | 0 | `missing_dates` (기대 7일, 실제 2일) | Mock 데이터 시작일(9/1) 이전 5일이 비어 있음. 0으로 채우지 않고 실패 처리 |
| 11/10 | google_ads | success | pass | 49 | 49 | 0 | | |
| 11/10 | meta_ads | success | pass | 28 | 28 | 0 | | |
| 11/10 | store_orders | failed | - | - | - | - | | Phase 5 장애 주입 E2E(500 계속)의 마지막 실행. 검증 전에 수집이 실패 |
| 11/14 | google_ads | success | pass | 49 | 49 | 0 | | |
| 11/14 | meta_ads | success | **warn** | 28 | 27 | 1 | `campaign_date_gaps`, `quarantined_rows` | S7: 11/12 브랜드_도달 클릭 39,348 > 노출 32,790 |
| 11/14 | store_orders | success | pass | 1,111 | 1,111 | 0 | | |

pytest 결과: 격리·검증 8개, 마트·수집 상태·이상 감지 보류 6개, E2E 4개 통과(전체 루트 테스트 64개).

## 6. 한계

- **구간 끝의 공백은 공백으로 잡히지 않는다.** `campaign_date_gaps`는 캠페인이 처음·마지막으로 나온 날 "사이"만 본다. 결함 날짜가 구간의 마지막 날이면 "그날 캠페인이 끝났다"와 구분할 수 없다. 그날은 격리 경고가 알려 주고, 다음 날 실행부터는 공백으로도 잡힌다. 캠페인 상태(집행 중/중지)를 받는 매체라면 상태로 판단할 수 있다.
- **대사는 적재 직후에만 의미가 있다.** `last_run_id` 기준이라, 뒤 실행이 같은 행을 덮어쓴 다음 예전 run을 다시 검사하면 불일치로 나온다.
- **값의 '그럴듯함'은 보지 않는다.** 광고비가 평소의 100배여도 규칙 위반은 아니다. 그것은 이상 감지가 할 일이고, 판정 결과가 데이터 오류인지 실제 변화인지는 사람이 확인한다.
- **원본 응답의 타입 오류**(숫자 자리에 문자)는 ①에서 막는다. ②까지 오면 캐스팅 오류로 적재 함수 전체가 실패한다.

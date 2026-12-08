# 데이터 명세서

> 현재 구현된 테이블만 기록한다. Phase가 진행되면서 추가한다. DDL 원본: [database/](../database)

## ERD

```mermaid
erDiagram
    PIPELINE_RUNS ||--o{ RAW_GOOGLE_ADS : "run_id"
    PIPELINE_RUNS ||--o{ FACT_AD_PERFORMANCE : "last_run_id"
    DIM_CAMPAIGNS ||--o{ FACT_AD_PERFORMANCE : "source, account_id, campaign_id"
    FACT_AD_PERFORMANCE ||--|| MART_DAILY_CAMPAIGN_KPI : "view"
    DIM_CAMPAIGNS ||--o{ MART_ANOMALY_ALERTS : "source, account_id, campaign_id"
    ANOMALY_RULES ||--o{ MART_ANOMALY_ALERTS : "metric"
    MART_ANOMALY_ALERTS ||--o{ NOTIFICATION_LOG : "alert_id"

    PIPELINE_RUNS {
        bigint run_id PK
        text workflow
        text source
        date run_date
        date window_start
        date window_end
        text status "running/success/failed"
        int rows_fetched
        int rows_loaded
        text error_message
    }
    RAW_GOOGLE_ADS {
        bigint raw_id PK
        bigint run_id FK
        int page_no "UK(run_id, page_no)"
        jsonb request_params
        jsonb payload
    }
    DIM_CAMPAIGNS {
        text source PK
        text account_id PK
        text campaign_id PK
        text campaign_name
        text channel_type
        text status
        date first_seen_date
        date last_seen_date
    }
    FACT_AD_PERFORMANCE {
        date stat_date PK
        text source PK
        text account_id PK
        text campaign_id PK
        bigint impressions
        bigint clicks
        numeric cost
        numeric conversions
        numeric conversion_value
        bigint last_run_id FK
    }
    MART_DAILY_CAMPAIGN_KPI {
        date stat_date
        text campaign_name
        numeric ctr
        numeric cpc
        numeric cpm
        numeric cvr
        numeric cpa
        numeric roas
    }
    ANOMALY_RULES {
        text metric PK
        text direction "up/down"
        numeric threshold "변화율 기준"
        bool enabled
        numeric significance_z "NULL이면 미적용"
        text_arr check_items
    }
    MART_ANOMALY_ALERTS {
        bigint alert_id PK
        date stat_date "UK(stat_date, source, account_id, campaign_id, metric)"
        text campaign_id FK
        text metric FK
        numeric current_value
        numeric baseline_value
        numeric change_rate
        jsonb context
        text summary_text
        text summary_source "template (Phase 7: llm)"
        text status "open/cleared"
    }
    NOTIFICATION_LOG {
        bigint notification_id PK
        bigint alert_id FK "UK(alert_id, channel)"
        text channel "slack"
        timestamptz sent_at
        text n8n_execution_id
        text response
    }
```

## 테이블 요약

| 테이블 | 목적 | Granularity | PK / UK | 중복 처리 |
|---|---|---|---|---|
| `ops.pipeline_runs` | 수집 실행 기록. 누락과 실제 0의 구분 근거 | 매체 × 실행 1회 | PK `run_id` | 실행마다 새 행 (이력) |
| `raw.raw_google_ads` | API 응답 원본 보존, 재처리·감사 | 실행 × 응답 페이지 | PK `raw_id`, UK `(run_id, page_no)` | append-only. 재실행 = 새 run_id |
| `core.dim_campaigns` | 캠페인명·상품·상태 (최신값) | 매체 × 계정 × 캠페인 | PK `(source, account_id, campaign_id)` | UPSERT (SCD1) |
| `core.fact_ad_performance` | 매체 간 표준화된 일별 성과 | 일 × 매체 × 계정 × 캠페인 | PK `(source, account_id, campaign_id, stat_date)` | UPSERT. 재수집 시 최신 값으로 덮어씀 |
| `mart.mart_daily_campaign_kpi` (VIEW) | 캠페인 일별 KPI | fact와 동일 | - | 뷰라 갱신 불필요 |
| `ops.anomaly_rules` | 이상 감지 규칙(임계값·guard·유의성). 파일이 원본 | 지표 | PK `metric` | DDL 재적용 시 파일 값으로 덮어씀 |
| `mart.mart_anomaly_alerts` | 감지된 이상 (지표 단위) | 일 × 캠페인 × 지표 | PK `alert_id`, UK `(stat_date, source, account_id, campaign_id, metric)` | UPSERT. 재평가에서 빠지면 `cleared` |
| `ops.notification_log` | 발송 성공 기록 (중복 발송 방지) | 알림 × 채널 | PK `notification_id`, UK `(alert_id, channel)` | `ON CONFLICT DO NOTHING` |
| `ops.v_pending_slack_alerts` (VIEW) | Slack 미발송 open 알림 | 일 × 캠페인 (지표를 묶음) | - | 발송 기록이 생기면 자동으로 빠짐 |

## 적재 함수

| 함수 | 입력 → 출력 | 하는 일 |
|---|---|---|
| `core.load_google_ads(run_id)` | `raw.raw_google_ads` → `core.dim_campaigns`, `core.fact_ad_performance` | 응답 평탄화, 문자열 숫자 캐스팅, `costMicros / 1,000,000`, 같은 run 안의 중복 키를 `DISTINCT ON`으로 정리, dim → fact 순서로 UPSERT. 반환: `rows_in_payload`, `facts_upserted`, `campaigns_upserted` |

n8n WF1의 `core 표준화` 노드가 호출한다. 테스트: [tests/test_load_google_ads.py](../tests/test_load_google_ads.py)

| 함수 | 입력 → 출력 | 하는 일 |
|---|---|---|
| `mart.detect_anomalies(date)` | `core.fact_ad_performance`, `ops.anomaly_rules` → `mart.mart_anomaly_alerts` | 평가일 vs 직전 7일 비교, guard·유의성 판정, 템플릿 요약 생성, UPSERT·cleared 처리. 반환: `evaluated_campaigns`, `open_alerts`, `new_alerts`, `cleared_alerts` |
| `mart.fmt_metric(metric, value)` / `mart.fmt_change(rate)` | 숫자 → 문자열 | 지표별 표기(원, %, 배수)와 `+90%` 형식. 요약 문장과 Slack 메시지가 같은 표기를 쓰게 한다 |

n8n WF2가 호출한다. 규칙과 판정 방식: [anomaly_detection.md](anomaly_detection.md). 테스트: [tests/test_detect_anomalies.py](../tests/test_detect_anomalies.py)

## 설계 메모

- **raw는 페이지 단위 jsonb**: 응답을 행으로 쪼개지 않고 받은 그대로 저장한다. 표준화 규칙이 바뀌면 raw에서 다시 core를 만들 수 있다.
- **캠페인 상태는 dim에**: Google형 API의 `campaign.status`는 조회 시점의 현재 값이다. 과거 날짜 fact에 넣으면 "11/20에 PAUSED였다"는 잘못된 사실이 된다.
- **`conversion_value`는 매체 보고 기여 매출**: 매체마다 기여 기준이 달라 같은 주문이 여러 매체에 잡힐 수 있다. 자사몰 실매출(Phase 5 `fact_orders`)과 합산하지 않는다.
- **CHECK 제약은 최후 방어선**: 규칙을 어긴 행은 적재 전에 격리하는 것이 원칙이다(Phase 6). 제약이 터지면 문장 전체가 실패하기 때문이다.
- **KPI는 VIEW**: 현재 데이터 규모(일 8행)에서는 갱신 단계를 두지 않는 편이 단순하고 항상 정확하다.
- **알림과 발송을 분리**: `mart_anomaly_alerts`는 "무엇이 이상한가", `notification_log`는 "누구에게 보냈는가"다. 채널(Slack, Sheets)이 늘어도 알림 테이블은 그대로 두고 `channel` 값만 늘린다.
- **알림은 지표 단위, 메시지는 캠페인 단위**: 저장은 지표별로 해야 재평가·해제를 정확히 할 수 있고, 사람에게는 캠페인별로 묶어 보내야 읽기 쉽다. 묶는 일은 뷰가 맡는다.

## 계정과 권한

| 계정 | 용도 | 권한 |
|---|---|---|
| `admin` (`POSTGRES_ADMIN_USER`) | 운영 작업 | 슈퍼유저 |
| `marketing_etl` | n8n 적재, DDL 적용 | `marketing` DB 소유자 (모든 스키마·테이블 소유) |
| `marketing_reader` | 리포팅, MCP 서버 (Phase 9) | `mart` 스키마 SELECT만. core/raw 조회·쓰기 불가 |
| `n8n` | n8n 메타데이터 | `n8n` DB 소유자. `marketing` DB 접근 불가 |

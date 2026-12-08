-- 수집 상태: 날짜 × 소스 = 1행 (Phase 6). "데이터가 없다"를 누락과 실제 0으로 구분한다.
--
-- 그 날짜를 재수집 구간(window)에 포함한 실행들 중
--   last_success_run_id : 마지막 성공 실행 → 지금 core에 있는 값의 출처
--   last_run_*          : 마지막 시도 (실패 여부)
--
-- status
--   ok             : 성공한 수집이 있고 행도 있다. 그 안의 0은 '실제 0' (zero_spend_campaigns로 셈)
--   no_rows        : 수집은 성공했는데 행이 없다 → 누락으로 본다 (API가 빈 응답을 준 경우)
--   failed         : 그 날짜를 포함한 성공 실행이 없고 마지막 시도가 실패 → 누락
--   running        : 성공 실행이 없고 지금 수집 중
--   not_collected  : 그 날짜를 포함한 실행이 아예 없다 → 누락 (스케줄이 돌지 않은 날 등)
--
-- 이상 감지(mart.detect_anomalies)는 status = 'ok'인 소스만 평가한다 (리포팅 보류)
CREATE OR REPLACE VIEW mart.mart_pipeline_daily_status AS
WITH sources(source) AS (
    VALUES ('google_ads'), ('meta_ads'), ('store_orders')
),
calendar AS (
    SELECT s.source, d::date AS stat_date
      FROM sources s
     CROSS JOIN generate_series((SELECT min(window_start) FROM ops.pipeline_runs),
                                (SELECT max(window_end) FROM ops.pipeline_runs),
                                interval '1 day') AS d
),
covered AS (
    SELECT c.source, c.stat_date, ls.run_id AS last_success_run_id, ls.dq_status,
           lr.run_id AS last_run_id, lr.status AS last_run_status
      FROM calendar c
      LEFT JOIN LATERAL (
            SELECT r.run_id, r.dq_status FROM ops.pipeline_runs r
             WHERE r.source = c.source AND r.status = 'success'
               AND c.stat_date BETWEEN r.window_start AND r.window_end
             ORDER BY r.run_id DESC LIMIT 1) ls ON true
      LEFT JOIN LATERAL (
            SELECT r.run_id, r.status FROM ops.pipeline_runs r
             WHERE r.source = c.source
               AND c.stat_date BETWEEN r.window_start AND r.window_end
             ORDER BY r.run_id DESC LIMIT 1) lr ON true
),
ad_rows AS (
    SELECT source, stat_date, count(*) AS row_count,
           count(*) FILTER (WHERE cost = 0) AS zero_spend_campaigns
      FROM core.fact_ad_performance
     GROUP BY source, stat_date
),
order_rows AS (
    SELECT 'store_orders'::text AS source, order_date AS stat_date, count(*) AS row_count
      FROM core.fact_orders
     GROUP BY order_date
),
quarantined AS (
    SELECT q.run_id, coalesce(q.record ->> 'stat_date', q.record ->> 'order_date')::date AS stat_date,
           count(DISTINCT q.record_key) AS rows_quarantined
      FROM ops.quarantine_records q
     GROUP BY 1, 2
)
SELECT cv.stat_date,
       cv.source,
       CASE WHEN cv.last_success_run_id IS NOT NULL
                 THEN CASE WHEN coalesce(a.row_count, o.row_count, 0) > 0 THEN 'ok' ELSE 'no_rows' END
            WHEN cv.last_run_status = 'failed'  THEN 'failed'
            WHEN cv.last_run_status = 'running' THEN 'running'
            ELSE 'not_collected'
       END                                         AS status,
       coalesce(a.row_count, o.row_count, 0)       AS row_count,
       a.zero_spend_campaigns,
       coalesce(q.rows_quarantined, 0)             AS rows_quarantined,
       cv.dq_status,
       cv.last_success_run_id,
       cv.last_run_id,
       cv.last_run_status
  FROM covered cv
  LEFT JOIN ad_rows a    ON a.source = cv.source AND a.stat_date = cv.stat_date
  LEFT JOIN order_rows o ON o.source = cv.source AND o.stat_date = cv.stat_date
  LEFT JOIN quarantined q ON q.run_id = cv.last_success_run_id AND q.stat_date = cv.stat_date;

COMMENT ON VIEW mart.mart_pipeline_daily_status IS '날짜 × 소스 수집 상태. ok만 실제 데이터(0 포함), 나머지는 누락';

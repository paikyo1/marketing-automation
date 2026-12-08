-- 리포트 시트 4종 (Phase 8): Google Sheets / CSV에 그대로 쓰는 행 모양
--
-- 원칙
--   - 계산은 여기(SQL)에서 끝낸다. n8n·analytics_api는 행을 옮겨 쓰기만 한다.
--   - 모든 시트의 첫 열은 row_key(복합 키를 '|'로 이은 문자열). 같은 키의 행은 '덮어쓰기'(Append or Update)
--     → 재실행·재수집해도 행이 중복되지 않는다.
--     row_key를 문자열로 두는 이유: Sheets는 '2026-11-10' 같은 값을 날짜로 바꿔 표시한다.
--     키를 '|'가 섞인 문자열로 만들면 변환되지 않아, 읽어 온 값과 보낼 값이 항상 같은 모양으로 비교된다.
--   - 열 이름은 영문 snake_case로 고정한다(Sheets 노드는 머리글 이름으로 열을 찾는다. 이름을 바꾸면 새 열이 생긴다).
--   - Sheets 노드는 A:Z(26열)까지만 읽는다 → 시트마다 열은 26개 이하.
--   - 비율은 소수(0.0325 = 3.25%), 금액은 원. 표시 형식은 시트에서 정한다.
--   - 매체 기여 매출(media_conversion_value)과 자사몰 실매출(store_net_revenue)은 나란히 두고 합산하지 않는다.

-- 리포트 뷰는 다른 객체가 의존하지 않는 말단 뷰다. 열 타입을 바꿀 수 있도록 매번 지우고 다시 만든다
-- (CREATE OR REPLACE VIEW는 열 추가만 되고 타입·순서 변경은 거부한다)
DROP VIEW IF EXISTS mart.v_report_daily_summary, mart.v_report_channel_performance,
                    mart.v_report_campaign_performance, mart.v_report_anomaly_alerts;

-- 1) Daily Summary: 날짜 = 1행
CREATE OR REPLACE VIEW mart.v_report_daily_summary AS
WITH ad AS (
    SELECT stat_date,
           sum(cost)             AS total_cost,
           sum(impressions)      AS impressions,
           sum(clicks)           AS clicks,
           sum(conversions)      AS conversions,
           sum(conversion_value) AS media_conversion_value
      FROM mart.mart_daily_campaign_kpi
     GROUP BY stat_date
),
status AS (
    -- 소스 3개 중 가장 나쁜 상태로 요약: failed > not_collected > ok
    SELECT stat_date,
           CASE WHEN bool_or(status = 'failed') THEN 'failed'
                WHEN bool_or(status <> 'ok')    THEN 'incomplete'
                ELSE 'ok' END                                   AS pipeline_status,
           CASE WHEN bool_or(dq_status = 'fail') THEN 'fail'
                WHEN bool_or(dq_status = 'warn') THEN 'warn'
                WHEN bool_or(dq_status = 'pass') THEN 'pass' END AS dq_status,
           string_agg(source || ':' || status, ', ' ORDER BY source) AS source_status
      FROM mart.mart_pipeline_daily_status
     GROUP BY stat_date
),
alerts AS (
    SELECT stat_date, count(*) AS anomaly_count
      FROM mart.mart_anomaly_alerts
     WHERE status = 'open'
     GROUP BY stat_date
)
SELECT d.stat_date::text                                   AS row_key,
       d.stat_date,
       round(a.total_cost, 2)                              AS total_cost,
       a.impressions,
       a.clicks,
       round(a.conversions, 2)                             AS conversions,
       round(a.media_conversion_value, 2)                  AS media_conversion_value,
       round(a.media_conversion_value / NULLIF(a.total_cost, 0), 4) AS media_roas,
       s.orders_paid                                       AS store_paid_orders,
       round(s.net_revenue, 2)                             AS store_net_revenue,
       round(s.aov, 2)                                     AS store_aov,
       -- 자사몰 실매출 / 전체 광고비: 매체 ROAS보다 보수적인 '실제로 남은 매출' 기준 (유기 유입 매출도 포함된다)
       round(s.net_revenue / NULLIF(a.total_cost, 0), 4)   AS store_revenue_to_ad_cost,
       coalesce(al.anomaly_count, 0)                       AS anomaly_count,
       st.pipeline_status,
       st.dq_status,
       st.source_status
  FROM (SELECT stat_date FROM ad UNION SELECT stat_date FROM mart.mart_daily_store_kpi) d
  LEFT JOIN ad                         a  ON a.stat_date  = d.stat_date
  LEFT JOIN mart.mart_daily_store_kpi  s  ON s.stat_date  = d.stat_date
  LEFT JOIN status                     st ON st.stat_date = d.stat_date
  LEFT JOIN alerts                     al ON al.stat_date = d.stat_date;

COMMENT ON VIEW mart.v_report_daily_summary IS '리포트 시트 Daily Summary. 날짜 = 1행, 매체 기여 매출과 자사몰 실매출을 따로 표시';

-- 2) Channel Performance: 날짜 × 채널 = 1행 (광고 채널 + 자사몰 유입 채널)
CREATE OR REPLACE VIEW mart.v_report_channel_performance AS
SELECT c.stat_date::text || '|' || c.channel AS row_key,
       c.stat_date,
       c.channel,
       c.campaigns,
       c.impressions,
       c.clicks,
       round(c.cost, 2)                       AS cost,
       round(c.conversions, 2)                AS conversions,
       round(c.conversion_value, 2)           AS conversion_value,
       round(c.ctr, 6)                        AS ctr,
       round(c.cpc, 2)                        AS cpc,
       round(c.cpm, 2)                        AS cpm,
       round(c.cvr, 6)                        AS cvr,
       round(c.cpa, 2)                        AS cpa,
       round(c.roas, 4)                       AS roas,
       c.store_orders,
       c.store_paid_orders,
       round(c.store_net_revenue, 2)          AS store_net_revenue,
       round(c.store_roas, 4)                 AS store_roas,
       round(c.reported_to_store_ratio, 4)    AS reported_to_store_ratio
  FROM mart.mart_daily_channel_kpi c;

COMMENT ON VIEW mart.v_report_channel_performance IS '리포트 시트 Channel Performance. 키 = 날짜|채널';

-- 3) Campaign Performance: 날짜 × 매체 × 캠페인 = 1행
CREATE OR REPLACE VIEW mart.v_report_campaign_performance AS
SELECT k.stat_date::text || '|' || k.source || '|' || k.campaign_id AS row_key,
       k.stat_date,
       k.source,
       k.channel_type,
       k.campaign_id,
       k.campaign_name,
       k.impressions,
       k.clicks,
       round(k.cost, 2)              AS cost,
       round(k.conversions, 2)       AS conversions,
       round(k.conversion_value, 2)  AS conversion_value,
       round(k.ctr, 6)               AS ctr,
       round(k.cpc, 2)               AS cpc,
       round(k.cpm, 2)               AS cpm,
       round(k.cvr, 6)               AS cvr,
       round(k.cpa, 2)               AS cpa,
       round(k.roas, 4)              AS roas
  FROM mart.mart_daily_campaign_kpi k;

COMMENT ON VIEW mart.v_report_campaign_performance IS '리포트 시트 Campaign Performance. 키 = 날짜|매체|캠페인ID';

-- 4) Anomaly Alerts: 알림 1건 = 1행. 규칙 문장 + 가장 최근 AI 요약 + Slack 발송 시각
CREATE OR REPLACE VIEW mart.v_report_anomaly_alerts AS
SELECT a.stat_date::text || '|' || a.source || '|' || a.campaign_id || '|' || a.metric AS row_key,
       a.stat_date,
       a.source,
       a.campaign_id,
       c.campaign_name,
       a.metric,
       r.metric_label,
       a.direction,
       round(a.current_value, 4)     AS current_value,
       round(a.baseline_value, 4)    AS baseline_value,
       round(a.change_rate, 4)       AS change_rate,
       a.threshold,
       a.status,
       a.summary_text                AS rule_summary,
       s.summary ->> 'summary'       AS ai_summary,
       s.summary_source,
       to_char(n.sent_at AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD HH24:MI:SS')           AS slack_sent_at,
       to_char(a.first_detected_at AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD HH24:MI:SS') AS first_detected_at
  FROM mart.mart_anomaly_alerts a
  JOIN core.dim_campaigns  c ON (c.source, c.account_id, c.campaign_id) = (a.source, a.account_id, a.campaign_id)
  JOIN ops.anomaly_rules   r ON r.metric = a.metric
  LEFT JOIN LATERAL (
        SELECT summary, summary_source
          FROM ops.ai_summaries x
         WHERE x.alert_ids @> ARRAY[a.alert_id]
         ORDER BY x.summary_id DESC
         LIMIT 1) s ON true
  LEFT JOIN LATERAL (
        SELECT max(sent_at) AS sent_at
          FROM ops.notification_log l
         WHERE l.alert_id = a.alert_id AND l.channel = 'slack') n ON true;

COMMENT ON VIEW mart.v_report_anomaly_alerts IS '리포트 시트 Anomaly Alerts. 키 = 날짜|매체|캠페인ID|지표';

-- n8n이 부르는 함수: 기준일부터 거슬러 p_days일 구간의 4개 시트를 시트당 1행으로 돌려준다.
--   columns : 열 순서 (뷰에 정의한 순서. 시트·CSV 머리글이 이 순서로 만들어진다)
--   rows    : 행 배열. jsonb가 아니라 json을 쓴다 → jsonb는 키를 알파벳순으로 재정렬해 열 순서를 잃는다
-- 구간을 '최근 N일'로 두는 이유: 수집도 최근 N일을 다시 받아 숫자가 바뀌므로(전환 지연), 리포트도 같은 구간을 다시 쓴다.
DROP FUNCTION IF EXISTS mart.report_sheets(date, int);
CREATE OR REPLACE FUNCTION mart.report_sheets(p_run_date date, p_days int DEFAULT 7)
RETURNS TABLE (sheet text, key_column text, columns text[], row_count int, rows json)
LANGUAGE sql STABLE AS $$
    WITH bounds AS (SELECT p_run_date - (p_days - 1) AS d_from, p_run_date AS d_to),
    sheets AS (
        SELECT 1 AS ord, 'Daily Summary' AS sheet, 'mart.v_report_daily_summary'::regclass AS rel,
               (SELECT json_agg(v ORDER BY v.row_key)
                  FROM mart.v_report_daily_summary v, bounds b WHERE v.stat_date BETWEEN b.d_from AND b.d_to) AS rows
        UNION ALL
        SELECT 2, 'Channel Performance', 'mart.v_report_channel_performance'::regclass,
               (SELECT json_agg(v ORDER BY v.row_key)
                  FROM mart.v_report_channel_performance v, bounds b WHERE v.stat_date BETWEEN b.d_from AND b.d_to)
        UNION ALL
        SELECT 3, 'Campaign Performance', 'mart.v_report_campaign_performance'::regclass,
               (SELECT json_agg(v ORDER BY v.row_key)
                  FROM mart.v_report_campaign_performance v, bounds b WHERE v.stat_date BETWEEN b.d_from AND b.d_to)
        UNION ALL
        SELECT 4, 'Anomaly Alerts', 'mart.v_report_anomaly_alerts'::regclass,
               (SELECT json_agg(v ORDER BY v.row_key)
                  FROM mart.v_report_anomaly_alerts v, bounds b WHERE v.stat_date BETWEEN b.d_from AND b.d_to)
    )
    SELECT s.sheet,
           'row_key',
           (SELECT array_agg(a.attname::text ORDER BY a.attnum)
              FROM pg_attribute a WHERE a.attrelid = s.rel AND a.attnum > 0 AND NOT a.attisdropped),
           coalesce(json_array_length(s.rows), 0),
           coalesce(s.rows, '[]'::json)
      FROM sheets s ORDER BY s.ord;
$$;

COMMENT ON FUNCTION mart.report_sheets(date, int) IS '리포트 시트 4종을 시트당 1행(열 순서 + JSON 배열)으로. n8n WF3가 CSV·Sheets로 옮겨 쓴다';

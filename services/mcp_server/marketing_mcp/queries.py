"""MCP 도구가 실행하는 고정 SQL. 모델이 SQL을 만들거나 고치는 경로는 없다.

- 열은 명시적으로 나열한다 (SELECT * 금지 → 마트에 열이 늘어도 노출 범위가 저절로 넓어지지 않는다)
- 기간 합계의 비율은 일별 비율의 평균이 아니라 합계 분자/분모로 다시 계산한다 (분모 0이면 NULL)
- LIMIT은 호출부가 MAX_ROWS + 1로 넘겨 잘림 여부를 판단한다
"""

SOURCES = ("google_ads", "meta_ads", "store_orders")

# 소스별 수집 상태. 파이프라인 달력 밖의 날짜도 'not_collected'로 채운다.
COVERAGE = """
SELECT s.source,
       count(*)                                         AS total_days,
       count(*) FILTER (WHERE p.status = 'ok')          AS ok_days,
       COALESCE(json_agg(json_build_object(
                    'date', d::date,
                    'status', COALESCE(p.status, 'not_collected'),
                    'dq_status', p.dq_status) ORDER BY d)
                FILTER (WHERE p.status IS DISTINCT FROM 'ok'
                           OR p.dq_status IN ('warn', 'error')), '[]') AS issues
  FROM unnest(%(sources)s::text[]) AS s(source)
 CROSS JOIN generate_series(%(start)s::date, %(end)s::date, interval '1 day') AS d
  LEFT JOIN mart.mart_pipeline_daily_status p
         ON p.source = s.source AND p.stat_date = d::date
 GROUP BY s.source
 ORDER BY s.source
"""

CHANNEL_DAILY = """
SELECT stat_date, channel, campaigns, impressions, clicks, cost, conversions, conversion_value,
       ctr, cpc, cpm, cvr, cpa, roas,
       store_orders, store_paid_orders, store_net_revenue, store_roas, reported_to_store_ratio
  FROM mart.mart_daily_channel_kpi
 WHERE stat_date BETWEEN %(start)s AND %(end)s
   AND (%(channel)s::text IS NULL OR channel = %(channel)s)
 ORDER BY stat_date, channel
 LIMIT %(limit)s
"""

CHANNEL_TOTALS = """
SELECT channel,
       count(*)                                              AS days,
       sum(impressions)                                      AS impressions,
       sum(clicks)                                           AS clicks,
       sum(cost)                                             AS cost,
       sum(conversions)                                      AS conversions,
       sum(conversion_value)                                 AS conversion_value,
       sum(clicks)::numeric        / NULLIF(sum(impressions), 0) AS ctr,
       sum(cost)                   / NULLIF(sum(clicks), 0)      AS cpc,
       sum(cost) * 1000            / NULLIF(sum(impressions), 0) AS cpm,
       sum(conversions)            / NULLIF(sum(clicks), 0)      AS cvr,
       sum(cost)                   / NULLIF(sum(conversions), 0) AS cpa,
       sum(conversion_value)       / NULLIF(sum(cost), 0)        AS roas,
       sum(store_orders)                                     AS store_orders,
       sum(store_paid_orders)                                AS store_paid_orders,
       sum(store_net_revenue)                                AS store_net_revenue,
       sum(store_net_revenue)      / NULLIF(sum(cost), 0)        AS store_roas,
       sum(conversions)            / NULLIF(sum(store_orders), 0) AS reported_to_store_ratio
  FROM mart.mart_daily_channel_kpi
 WHERE stat_date BETWEEN %(start)s AND %(end)s
   AND (%(channel)s::text IS NULL OR channel = %(channel)s)
 GROUP BY channel
 ORDER BY channel
"""

# 캠페인 찾기: ID 정확히 일치 또는 이름 부분 일치 (ILIKE 패턴의 %, _ 는 호출부에서 이스케이프)
CAMPAIGN_MATCH = r"""
SELECT source, campaign_id, max(campaign_name) AS campaign_name, max(channel_type) AS channel_type,
       min(stat_date) AS first_date, max(stat_date) AS last_date
  FROM mart.mart_daily_campaign_kpi
 WHERE (campaign_id = %(campaign)s OR campaign_name ILIKE %(pattern)s ESCAPE '\')
   AND (%(source)s::text IS NULL OR source = %(source)s)
 GROUP BY source, campaign_id
 ORDER BY source, campaign_id
 LIMIT %(limit)s
"""

CAMPAIGN_LIST = """
SELECT source, campaign_id, max(campaign_name) AS campaign_name
  FROM mart.mart_daily_campaign_kpi
 GROUP BY source, campaign_id
 ORDER BY source, campaign_name
 LIMIT %(limit)s
"""

CAMPAIGN_DAILY = """
SELECT stat_date, source, campaign_id, campaign_name, impressions, clicks, cost, conversions,
       conversion_value, ctr, cpc, cpm, cvr, cpa, roas
  FROM mart.mart_daily_campaign_kpi
 WHERE source || '|' || campaign_id = ANY(%(keys)s::text[])
   AND stat_date BETWEEN %(start)s AND %(end)s
 ORDER BY stat_date, source, campaign_id
 LIMIT %(limit)s
"""

CAMPAIGN_TOTALS = """
SELECT source, campaign_id, max(campaign_name) AS campaign_name,
       count(*)                                              AS days,
       sum(impressions)                                      AS impressions,
       sum(clicks)                                           AS clicks,
       sum(cost)                                             AS cost,
       sum(conversions)                                      AS conversions,
       sum(conversion_value)                                 AS conversion_value,
       sum(clicks)::numeric        / NULLIF(sum(impressions), 0) AS ctr,
       sum(cost)                   / NULLIF(sum(clicks), 0)      AS cpc,
       sum(cost) * 1000            / NULLIF(sum(impressions), 0) AS cpm,
       sum(conversions)            / NULLIF(sum(clicks), 0)      AS cvr,
       sum(cost)                   / NULLIF(sum(conversions), 0) AS cpa,
       sum(conversion_value)       / NULLIF(sum(cost), 0)        AS roas
  FROM mart.mart_daily_campaign_kpi
 WHERE source || '|' || campaign_id = ANY(%(keys)s::text[])
   AND stat_date BETWEEN %(start)s AND %(end)s
 GROUP BY source, campaign_id
 ORDER BY source, campaign_id
"""

# 이상 징후 + 판단 근거(context의 현재값·기준값·지표별 변화율) + 요약 문장
ANOMALIES = """
SELECT a.alert_id, a.stat_date, a.source, a.campaign_id, r.campaign_name,
       a.metric, r.metric_label, a.direction,
       a.current_value, a.baseline_value, a.change_rate, a.threshold, a.status,
       a.context -> 'baseline_period' AS baseline_period,
       a.context -> 'current'         AS current_metrics,
       a.context -> 'baseline'        AS baseline_metrics,
       a.context -> 'changes'         AS metric_changes,
       r.rule_summary, r.ai_summary, r.summary_source
  FROM mart.mart_anomaly_alerts a
  LEFT JOIN mart.v_report_anomaly_alerts r
         ON r.row_key = a.stat_date::text || '|' || a.source || '|' || a.campaign_id || '|' || a.metric
 WHERE a.stat_date BETWEEN %(start)s AND %(end)s
   AND (%(source)s::text IS NULL OR a.source = %(source)s)
 ORDER BY a.stat_date DESC, a.source, a.campaign_id, abs(a.change_rate) DESC NULLS LAST
 LIMIT %(limit)s
"""

PIPELINE_STATUS = """
SELECT d::date AS stat_date, s.source,
       COALESCE(p.status, 'not_collected') AS status,
       p.row_count, p.zero_spend_campaigns, p.rows_quarantined, p.dq_status, p.last_run_status
  FROM unnest(%(sources)s::text[]) AS s(source)
 CROSS JOIN generate_series(%(start)s::date, %(end)s::date, interval '1 day') AS d
  LEFT JOIN mart.mart_pipeline_daily_status p
         ON p.source = s.source AND p.stat_date = d::date
 ORDER BY d DESC, s.source
"""

LATEST_OK = """
SELECT source, max(stat_date) FILTER (WHERE status = 'ok') AS latest_ok_date
  FROM mart.mart_pipeline_daily_status
 GROUP BY source
 ORDER BY source
"""

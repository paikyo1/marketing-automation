-- 규칙 기반 이상 감지: 평가일(p_date) 성과를 '평가일을 제외한' 직전 7일(p_date-7 ~ p_date-1)과 비교한다.
--
--   금액 지표(spend, conversion_value) : 평가일 값 vs 기준 기간 일평균
--   비율 지표(roas, cpa, cvr, ctr)     : 평가일 값 vs 기준 기간 '합계로 계산한' 비율 (일별 비율의 평균이 아님)
--   분모가 0이면 NULL → 변화율을 계산할 수 없으므로 판정하지 않는다
--   유의성(significance_z): 기준 기간 효율이 유지됐을 때의 기대 건수 대비 실제 건수의 z 값
--                           (z = (실제 - 기대) / sqrt(기대))이 -significance_z 이하일 때만 판정한다.
--                           규칙별 기대 건수 정의는 ops/002_anomaly_rules.sql 참고
--   보류(Phase 6): mart.mart_pipeline_daily_status에서 평가일 상태가 'ok'인 소스만 평가하고,
--                 보류된 소스의 기존 알림은 해제하지 않는다 (데이터가 없어서 못 본 것이지 정상이 된 것이 아님)
--
-- 반환: 평가한 캠페인 수, 현재 open 알림 수, 새로 생긴 알림 수, cleared로 바뀐 알림 수
CREATE OR REPLACE FUNCTION mart.detect_anomalies(p_date date)
RETURNS TABLE (evaluated_campaigns integer, open_alerts integer, new_alerts integer, cleared_alerts integer)
LANGUAGE plpgsql
AS $$
DECLARE
    v_eval    integer;
    v_open    integer;
    v_new     integer;
    v_cleared integer;
    v_ready   text[];
BEGIN
    SELECT coalesce(array_agg(source), '{}') INTO v_ready
      FROM mart.mart_pipeline_daily_status
     WHERE stat_date = p_date AND status = 'ok';

    DROP TABLE IF EXISTS pg_temp._anomaly_eval;
    CREATE TEMP TABLE _anomaly_eval ON COMMIT DROP AS
    WITH cur AS (
        SELECT source, account_id, campaign_id, impressions, clicks, cost, conversions, conversion_value
          FROM core.fact_ad_performance
         WHERE stat_date = p_date
           AND source = ANY (v_ready)
    ),
    base AS (
        SELECT source, account_id, campaign_id,
               count(*)::int         AS days,
               sum(impressions)      AS impressions,
               sum(clicks)           AS clicks,
               sum(cost)             AS cost,
               sum(conversions)      AS conversions,
               sum(conversion_value) AS conversion_value
          FROM core.fact_ad_performance
         WHERE stat_date BETWEEN p_date - 7 AND p_date - 1
         GROUP BY source, account_id, campaign_id
    ),
    joined AS (
        SELECT c.source, c.account_id, c.campaign_id,
               coalesce(b.days, 0)               AS baseline_days,
               c.cost                            AS cur_cost,
               c.clicks                          AS cur_clicks,
               c.conversions                     AS cur_conversions,
               -- 기준 효율이 유지됐다면 기대되는 건수
               c.clicks * b.conversions / NULLIF(b.clicks, 0)               AS exp_conv_by_clicks,
               c.cost   * b.conversions / NULLIF(b.cost, 0)                 AS exp_conv_by_cost,
               c.impressions * b.clicks::numeric / NULLIF(b.impressions, 0) AS exp_clicks,
               b.cost / NULLIF(b.days, 0)        AS base_avg_cost,
               coalesce(b.conversions, 0)        AS base_conversions,
               jsonb_build_object(
                   'spend', c.cost, 'conversion_value', c.conversion_value,
                   'impressions', c.impressions, 'clicks', c.clicks, 'conversions', c.conversions,
                   'ctr',  round(c.clicks::numeric / NULLIF(c.impressions, 0), 6),
                   'cpc',  round(c.cost / NULLIF(c.clicks, 0), 2),
                   'cvr',  round(c.conversions / NULLIF(c.clicks, 0), 6),
                   'cpa',  round(c.cost / NULLIF(c.conversions, 0), 2),
                   'roas', round(c.conversion_value / NULLIF(c.cost, 0), 6)
               ) AS cur,
               jsonb_build_object(
                   'spend',            round(b.cost / NULLIF(b.days, 0), 2),
                   'conversion_value', round(b.conversion_value / NULLIF(b.days, 0), 2),
                   'impressions',      round(b.impressions::numeric / NULLIF(b.days, 0), 2),
                   'clicks',           round(b.clicks::numeric / NULLIF(b.days, 0), 2),
                   'conversions',      round(b.conversions / NULLIF(b.days, 0), 2),
                   'ctr',  round(b.clicks::numeric / NULLIF(b.impressions, 0), 6),
                   'cpc',  round(b.cost / NULLIF(b.clicks, 0), 2),
                   'cvr',  round(b.conversions / NULLIF(b.clicks, 0), 6),
                   'cpa',  round(b.cost / NULLIF(b.conversions, 0), 2),
                   'roas', round(b.conversion_value / NULLIF(b.cost, 0), 6)
               ) AS base
          FROM cur c
          LEFT JOIN base b USING (source, account_id, campaign_id)
    ),
    with_changes AS (
        SELECT j.*,
               (SELECT jsonb_object_agg(k, round((j.cur ->> k)::numeric / NULLIF((j.base ->> k)::numeric, 0) - 1, 4))
                  FROM unnest(ARRAY['spend', 'conversion_value', 'clicks', 'conversions',
                                    'ctr', 'cpc', 'cvr', 'cpa', 'roas']) AS k) AS changes
          FROM joined j
    ),
    with_sig AS (
        SELECT w.*, r.metric, r.direction, r.threshold, r.label_subject, r.significance_z,
               r.min_current_cost, r.min_baseline_avg_cost, r.min_current_clicks, r.min_baseline_days,
               r.min_baseline_conversions,
               CASE r.metric
                   WHEN 'cvr'  THEN w.cur_conversions WHEN 'roas' THEN w.cur_conversions
                   WHEN 'cpa'  THEN w.cur_conversions WHEN 'ctr'  THEN w.cur_clicks
               END AS observed,
               CASE r.metric
                   WHEN 'cvr'  THEN w.exp_conv_by_clicks WHEN 'roas' THEN w.exp_conv_by_cost
                   WHEN 'cpa'  THEN w.exp_conv_by_cost   WHEN 'ctr'  THEN w.exp_clicks
               END AS expected
          FROM with_changes w
         CROSS JOIN ops.anomaly_rules r
         WHERE r.enabled
    )
    SELECT s.source, s.account_id, s.campaign_id, s.baseline_days,
           s.metric, s.direction, s.threshold, s.label_subject, s.significance_z,
           (s.cur  ->> s.metric)::numeric AS current_value,
           (s.base ->> s.metric)::numeric AS baseline_value,
           (s.changes ->> s.metric)::numeric AS change_rate,
           round((s.observed - s.expected) / NULLIF(sqrt(s.expected), 0), 2) AS z_score,
           jsonb_build_object('current', s.cur, 'baseline', s.base, 'changes', s.changes,
                              'baseline_days', s.baseline_days,
                              'baseline_period', jsonb_build_array(p_date - 7, p_date - 1),
                              'significance', CASE WHEN s.expected IS NOT NULL THEN jsonb_build_object(
                                  'observed', s.observed, 'expected', round(s.expected, 1),
                                  'z', round((s.observed - s.expected) / NULLIF(sqrt(s.expected), 0), 2))
                              END) AS context,
           (    s.cur_cost        >= s.min_current_cost
            AND s.base_avg_cost   >= s.min_baseline_avg_cost
            AND s.cur_clicks      >= s.min_current_clicks
            AND s.baseline_days   >= s.min_baseline_days
            AND (s.min_baseline_conversions IS NULL OR s.base_conversions >= s.min_baseline_conversions)
           ) AS eligible
      FROM with_sig s;

    SELECT count(DISTINCT (source, account_id, campaign_id)) INTO v_eval FROM _anomaly_eval;

    DROP TABLE IF EXISTS pg_temp._anomaly_hit;
    CREATE TEMP TABLE _anomaly_hit ON COMMIT DROP AS
    SELECT e.*, d.campaign_name
      FROM _anomaly_eval e
      JOIN core.dim_campaigns d USING (source, account_id, campaign_id)
     WHERE e.eligible
       AND e.change_rate IS NOT NULL
       AND (   (e.direction = 'up'   AND e.change_rate >=  e.threshold)
            OR (e.direction = 'down' AND e.change_rate <= -e.threshold))
       -- 유의성: 기대보다 '적게' 나온 정도가 충분할 때만 (z 계산 불가면 판정하지 않음)
       AND (e.significance_z IS NULL OR e.z_score <= -e.significance_z);

    SELECT count(*) INTO v_new
      FROM _anomaly_hit h
     WHERE NOT EXISTS (SELECT 1 FROM mart.mart_anomaly_alerts a
                        WHERE a.stat_date = p_date AND a.source = h.source AND a.account_id = h.account_id
                          AND a.campaign_id = h.campaign_id AND a.metric = h.metric AND a.status = 'open');

    INSERT INTO mart.mart_anomaly_alerts AS a
           (stat_date, source, account_id, campaign_id, metric, direction, current_value, baseline_value,
            change_rate, threshold, context, summary_text)
    SELECT p_date, h.source, h.account_id, h.campaign_id, h.metric, h.direction,
           h.current_value, h.baseline_value, h.change_rate, h.threshold, h.context,
           format('%s 캠페인의 %s 직전 7일 %s 대비 %s%% %s했습니다 (%s → %s).',
                  h.campaign_name, h.label_subject,
                  CASE WHEN h.metric IN ('spend', 'conversion_value') THEN '일평균' ELSE '기준' END,
                  abs(round(h.change_rate * 100)),
                  CASE WHEN h.change_rate < 0 THEN '감소' ELSE '증가' END,
                  mart.fmt_metric(h.metric, h.baseline_value),
                  mart.fmt_metric(h.metric, h.current_value))
      FROM _anomaly_hit h
    ON CONFLICT (stat_date, source, account_id, campaign_id, metric) DO UPDATE SET
           direction         = EXCLUDED.direction,
           current_value     = EXCLUDED.current_value,
           baseline_value    = EXCLUDED.baseline_value,
           change_rate       = EXCLUDED.change_rate,
           threshold         = EXCLUDED.threshold,
           context           = EXCLUDED.context,
           summary_text      = EXCLUDED.summary_text,
           status            = 'open',
           last_evaluated_at = now();

    -- 이번 판정에서 더 이상 해당하지 않는 기존 알림은 해제
    UPDATE mart.mart_anomaly_alerts a
       SET status = 'cleared', last_evaluated_at = now()
     WHERE a.stat_date = p_date
       AND a.status = 'open'
       AND a.source = ANY (v_ready)
       AND NOT EXISTS (SELECT 1 FROM _anomaly_hit h
                        WHERE h.source = a.source AND h.account_id = a.account_id
                          AND h.campaign_id = a.campaign_id AND h.metric = a.metric);
    GET DIAGNOSTICS v_cleared = ROW_COUNT;

    SELECT count(*) INTO v_open FROM mart.mart_anomaly_alerts WHERE stat_date = p_date AND status = 'open';

    RETURN QUERY SELECT v_eval, v_open, v_new, v_cleared;
END;
$$;

COMMENT ON FUNCTION mart.detect_anomalies(date) IS '평가일 vs 직전 7일(평가일 제외) 규칙 기반 이상 감지 → mart.mart_anomaly_alerts UPSERT';

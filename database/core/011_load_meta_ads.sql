-- raw → core 표준화: Meta Ads형 응답 (한 run의 모든 페이지)
-- n8n은 호출만 한다:  SELECT * FROM core.load_meta_ads($1)
--
-- 표준화 규칙 (Google형과 다른 점)
--   - 페이지마다 payload.data 배열 → 모든 페이지를 펼쳐 합친다
--   - 숫자가 전부 문자열 → bigint / numeric 캐스팅. spend는 이미 원 단위 (micros 아님)
--   - 계정 ID "act_9876543210" → "9876543210" (접두사 제거)
--   - 전환은 actions 배열에서 action_type = 'purchase' 하나만 고른다.
--     같은 구매가 'offsite_conversion.fb_pixel_purchase'로도 들어 있어 둘을 더하면 이중 집계가 된다.
--     배열이 없거나 해당 action이 없으면 0 (Meta는 0인 항목을 생략한다)
--   - 캠페인 목표(objective)를 channel_type에 둔다. 상태는 응답에 없으므로 갱신하지 않는다
-- 반환 컬럼을 바꾸면 CREATE OR REPLACE가 거부하므로(반환 타입 변경 불가) 먼저 지운다
DROP FUNCTION IF EXISTS core.load_meta_ads(bigint);
CREATE FUNCTION core.load_meta_ads(p_run_id bigint)
RETURNS TABLE (rows_in_payload integer, facts_upserted integer, campaigns_upserted integer,
               rows_quarantined integer)
LANGUAGE plpgsql
AS $$
DECLARE
    v_rows  integer;
    v_facts integer;
    v_camps integer;
    v_quar  integer;
BEGIN
    SELECT coalesce(sum(jsonb_array_length(m.payload -> 'data')), 0)
      INTO v_rows
      FROM raw.raw_meta_ads m
     WHERE m.run_id = p_run_id;

    DROP TABLE IF EXISTS pg_temp._stg_ad;
    CREATE TEMP TABLE _stg_ad ON COMMIT DROP AS
    SELECT DISTINCT ON (account_id, campaign_id, stat_date)
           (r ->> 'date_start')::date                          AS stat_date,
           regexp_replace(r ->> 'account_id', '^act_', '')     AS account_id,
           r ->> 'campaign_id'                                 AS campaign_id,
           r ->> 'campaign_name'                               AS campaign_name,
           r ->> 'objective'                                   AS channel_type,
           (r ->> 'impressions')::bigint                       AS impressions,
           (r ->> 'clicks')::bigint                            AS clicks,
           (r ->> 'spend')::numeric                            AS cost,
           coalesce((SELECT sum((a ->> 'value')::numeric)
                       FROM jsonb_array_elements(coalesce(r -> 'actions', '[]')) a
                      WHERE a ->> 'action_type' = 'purchase'), 0)       AS conversions,
           coalesce((SELECT sum((a ->> 'value')::numeric)
                       FROM jsonb_array_elements(coalesce(r -> 'action_values', '[]')) a
                      WHERE a ->> 'action_type' = 'purchase'), 0)       AS conversion_value
      FROM raw.raw_meta_ads m
     CROSS JOIN LATERAL jsonb_array_elements(m.payload -> 'data') AS r
     WHERE m.run_id = p_run_id
     ORDER BY account_id, campaign_id, stat_date, m.page_no DESC;

    -- 규칙 위반 행은 격리하고 임시 테이블에서 뺀다 (Phase 6). 나머지만 dim/fact에 반영
    v_quar := core.quarantine_invalid_ad_rows(p_run_id, 'meta_ads');

    INSERT INTO core.dim_campaigns AS d
           (source, account_id, campaign_id, campaign_name, channel_type, status,
            first_seen_date, last_seen_date)
    SELECT 'meta_ads', account_id, campaign_id,
           max(campaign_name), max(channel_type), NULL,
           min(stat_date), max(stat_date)
      FROM _stg_ad
     GROUP BY account_id, campaign_id
    ON CONFLICT (source, account_id, campaign_id) DO UPDATE SET
           campaign_name   = EXCLUDED.campaign_name,
           channel_type    = EXCLUDED.channel_type,
           first_seen_date = LEAST(d.first_seen_date, EXCLUDED.first_seen_date),
           last_seen_date  = GREATEST(d.last_seen_date, EXCLUDED.last_seen_date),
           updated_at      = now();
    GET DIAGNOSTICS v_camps = ROW_COUNT;

    INSERT INTO core.fact_ad_performance AS f
           (stat_date, source, account_id, campaign_id, impressions, clicks, cost,
            conversions, conversion_value, last_run_id)
    SELECT stat_date, 'meta_ads', account_id, campaign_id, impressions, clicks, cost,
           conversions, conversion_value, p_run_id
      FROM _stg_ad
    ON CONFLICT (source, account_id, campaign_id, stat_date) DO UPDATE SET
           impressions      = EXCLUDED.impressions,
           clicks           = EXCLUDED.clicks,
           cost             = EXCLUDED.cost,
           conversions      = EXCLUDED.conversions,
           conversion_value = EXCLUDED.conversion_value,
           last_run_id      = EXCLUDED.last_run_id,
           updated_at       = now();
    GET DIAGNOSTICS v_facts = ROW_COUNT;

    RETURN QUERY SELECT v_rows, v_facts, v_camps, v_quar;
END;
$$;

COMMENT ON FUNCTION core.load_meta_ads(bigint) IS 'raw.raw_meta_ads(run_id) → core.dim_campaigns, core.fact_ad_performance (UPSERT, purchase만 전환으로)';

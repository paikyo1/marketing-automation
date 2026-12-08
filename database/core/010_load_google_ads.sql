-- raw → core 표준화: 한 번의 수집 실행(run_id)에 들어온 Google Ads형 응답을 core에 반영한다.
-- n8n은 이 함수를 호출만 한다:  SELECT * FROM core.load_google_ads($1)
--
-- 표준화 규칙 (매체 응답의 특징 → 표준 컬럼)
--   - 중첩 구조(customer/campaign/segments/metrics) → 평탄화
--   - int64 문자열(impressions, clicks, costMicros) → bigint / numeric 캐스팅
--   - costMicros(× 1,000,000) → 원 단위 cost
--   - campaign.name/status(조회 시점 현재값) → fact가 아니라 dim_campaigns에 최신값으로
--
-- 멱등성
--   - 자연키(source, account_id, campaign_id, stat_date) 기준 ON CONFLICT DO UPDATE
--   - 같은 run 안에 같은 키가 두 번 나오면 ON CONFLICT가 "같은 행을 두 번 수정" 오류를 내므로
--     DISTINCT ON으로 먼저 1행으로 만든다 (페이지가 겹치는 경우 대비, 뒤 페이지 우선)
-- 반환 컬럼을 바꾸면 CREATE OR REPLACE가 거부하므로(반환 타입 변경 불가) 먼저 지운다
DROP FUNCTION IF EXISTS core.load_google_ads(bigint);
CREATE FUNCTION core.load_google_ads(p_run_id bigint)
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
    SELECT coalesce(sum(jsonb_array_length(g.payload -> 'results')), 0)
      INTO v_rows
      FROM raw.raw_google_ads g
     WHERE g.run_id = p_run_id;

    DROP TABLE IF EXISTS pg_temp._stg_ad;
    CREATE TEMP TABLE _stg_ad ON COMMIT DROP AS
    SELECT DISTINCT ON (account_id, campaign_id, stat_date)
           (r -> 'segments' ->> 'date')::date                        AS stat_date,
           r -> 'customer' ->> 'id'                                  AS account_id,
           r -> 'campaign' ->> 'id'                                  AS campaign_id,
           r -> 'campaign' ->> 'name'                                AS campaign_name,
           r -> 'campaign' ->> 'advertisingChannelType'              AS channel_type,
           r -> 'campaign' ->> 'status'                              AS status,
           (r -> 'metrics' ->> 'impressions')::bigint                AS impressions,
           (r -> 'metrics' ->> 'clicks')::bigint                     AS clicks,
           round((r -> 'metrics' ->> 'costMicros')::numeric / 1000000, 2) AS cost,
           (r -> 'metrics' ->> 'conversions')::numeric               AS conversions,
           (r -> 'metrics' ->> 'conversionsValue')::numeric          AS conversion_value
      FROM raw.raw_google_ads g
     CROSS JOIN LATERAL jsonb_array_elements(g.payload -> 'results') AS r
     WHERE g.run_id = p_run_id
     ORDER BY account_id, campaign_id, stat_date, g.page_no DESC;

    -- 규칙 위반 행은 격리하고 임시 테이블에서 뺀다 (Phase 6). 나머지만 dim/fact에 반영
    v_quar := core.quarantine_invalid_ad_rows(p_run_id, 'google_ads');

    -- 차원 먼저 (fact가 FK로 참조)
    INSERT INTO core.dim_campaigns AS d
           (source, account_id, campaign_id, campaign_name, channel_type, status,
            first_seen_date, last_seen_date)
    SELECT 'google_ads', account_id, campaign_id,
           max(campaign_name), max(channel_type), max(status),
           min(stat_date), max(stat_date)
      FROM _stg_ad
     GROUP BY account_id, campaign_id
    ON CONFLICT (source, account_id, campaign_id) DO UPDATE SET
           campaign_name   = EXCLUDED.campaign_name,
           channel_type    = EXCLUDED.channel_type,
           status          = EXCLUDED.status,
           first_seen_date = LEAST(d.first_seen_date, EXCLUDED.first_seen_date),
           last_seen_date  = GREATEST(d.last_seen_date, EXCLUDED.last_seen_date),
           updated_at      = now();
    GET DIAGNOSTICS v_camps = ROW_COUNT;

    INSERT INTO core.fact_ad_performance AS f
           (stat_date, source, account_id, campaign_id, impressions, clicks, cost,
            conversions, conversion_value, last_run_id)
    SELECT stat_date, 'google_ads', account_id, campaign_id, impressions, clicks, cost,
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

COMMENT ON FUNCTION core.load_google_ads(bigint) IS 'raw.raw_google_ads(run_id) → core.dim_campaigns, core.fact_ad_performance (UPSERT)';

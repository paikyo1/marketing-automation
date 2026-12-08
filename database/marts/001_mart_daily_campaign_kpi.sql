-- 캠페인 일별 KPI: 날짜 × 매체 × 캠페인 = 1행
-- 지금은 데이터가 작아 VIEW로 둔다 (갱신 단계가 필요 없고 항상 core와 일치).
-- 데이터가 커지거나 조회가 잦아지면 테이블/MATERIALIZED VIEW로 바꾸는 것을 검토한다.
--
-- 비율 지표 원칙: 분모가 0이면 NULLIF로 NULL을 돌려준다 ("계산 불가"이지 0이 아님).
-- 여러 행을 묶어 볼 때는 이 뷰의 비율을 평균하지 말고 분자·분모를 합산한 뒤 나눈다.
CREATE OR REPLACE VIEW mart.mart_daily_campaign_kpi AS
SELECT
    f.stat_date,
    f.source,
    f.account_id,
    f.campaign_id,
    d.campaign_name,
    d.channel_type,
    f.impressions,
    f.clicks,
    f.cost,
    f.conversions,
    f.conversion_value,
    f.clicks::numeric        / NULLIF(f.impressions, 0) AS ctr,
    f.cost                   / NULLIF(f.clicks, 0)      AS cpc,
    f.cost * 1000            / NULLIF(f.impressions, 0) AS cpm,
    f.conversions            / NULLIF(f.clicks, 0)      AS cvr,
    f.cost                   / NULLIF(f.conversions, 0) AS cpa,
    f.conversion_value       / NULLIF(f.cost, 0)        AS roas
FROM core.fact_ad_performance f
JOIN core.dim_campaigns d USING (source, account_id, campaign_id);

COMMENT ON VIEW mart.mart_daily_campaign_kpi IS '캠페인 일별 KPI. 분모 0이면 비율 NULL';

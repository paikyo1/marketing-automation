-- 채널 일별 KPI: 날짜 × 채널 = 1행 (Phase 6)
--
-- 채널 = 광고 매체(source)와 자사몰 유입 채널(channel_group)을 같은 이름으로 맞춘 것
--   google_ads, meta_ads : 광고 지표 + 자사몰 지표가 모두 있다
--   naver_ads, organic, email, no_utm, other ... : 자사몰 지표만 있다 (광고 데이터를 수집하지 않음)
--
-- 두 매출을 '나란히' 두고 더하지 않는다
--   conversion_value  : 매체가 보고한 기여 매출. 조회 기여·여러 매체 중복 기여가 들어 있다
--   store_net_revenue : 자사몰 실매출 중 그 채널 UTM으로 들어온 주문 (마지막 클릭 기준, 환불·취소 제외)
--   → 매체 합계와 자사몰 합계는 정의가 달라 맞지 않는 것이 정상이다. 비율이 평소와 달라지면 측정 문제를 의심한다 (S6)
--
-- 비율 지표: 캠페인 행의 비율을 평균하지 않고, 합산한 분자 / 합산한 분모. 분모 0이면 NULL
CREATE OR REPLACE VIEW mart.mart_daily_channel_kpi AS
WITH ad AS (
    SELECT stat_date, source AS channel,
           count(*)              AS campaigns,
           sum(impressions)      AS impressions,
           sum(clicks)           AS clicks,
           sum(cost)             AS cost,
           sum(conversions)      AS conversions,
           sum(conversion_value) AS conversion_value
      FROM core.fact_ad_performance
     GROUP BY stat_date, source
),
store AS (
    SELECT order_date AS stat_date, channel_group AS channel,
           count(*) FILTER (WHERE status <> 'CANCELLED')        AS store_orders,       -- 결제된 주문 (이후 환불 포함)
           count(*) FILTER (WHERE status = 'PAID')              AS store_paid_orders,
           coalesce(sum(order_amount) FILTER (WHERE status = 'PAID'), 0) AS store_net_revenue
      FROM core.fact_orders
     GROUP BY order_date, channel_group
)
SELECT coalesce(a.stat_date, s.stat_date) AS stat_date,
       coalesce(a.channel, s.channel)     AS channel,
       a.campaigns,
       a.impressions,
       a.clicks,
       a.cost,
       a.conversions,
       a.conversion_value,
       a.clicks::numeric       / NULLIF(a.impressions, 0) AS ctr,
       a.cost                  / NULLIF(a.clicks, 0)      AS cpc,
       a.cost * 1000           / NULLIF(a.impressions, 0) AS cpm,
       a.conversions           / NULLIF(a.clicks, 0)      AS cvr,
       a.cost                  / NULLIF(a.conversions, 0) AS cpa,
       a.conversion_value      / NULLIF(a.cost, 0)        AS roas,
       s.store_orders,
       s.store_paid_orders,
       s.store_net_revenue,
       -- 자사몰 기준 ROAS: 실제로 남은 매출 / 광고비. 매체 ROAS보다 보수적인 값
       s.store_net_revenue     / NULLIF(a.cost, 0)        AS store_roas,
       -- 매체 보고 전환 / 자사몰 결제 주문. 평소 비율에서 크게 벗어나면 픽셀·UTM 문제를 의심
       a.conversions           / NULLIF(s.store_orders, 0) AS reported_to_store_ratio
  FROM ad a
  FULL JOIN store s ON s.stat_date = a.stat_date AND s.channel = a.channel;

COMMENT ON VIEW mart.mart_daily_channel_kpi IS '채널 일별 KPI. 매체 기여 매출과 자사몰 실매출을 나란히 두되 합산하지 않는다';

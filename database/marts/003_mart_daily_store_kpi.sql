-- 자사몰 일별 KPI: 주문일(KST) = 1행 (Phase 6)
--
-- 매출 정의 (주문 상태 기준)
--   CANCELLED : 결제 전 취소. 매출 아님
--   PAID      : 결제 완료
--   REFUNDED  : 결제 후 환불. 결제 시점에는 매출이었지만 지금은 아님
--   gross_revenue = PAID + REFUNDED 결제 금액, refund_amount = REFUNDED, net_revenue = PAID
--
-- 같은 주문일의 net_revenue는 시간이 지나며 줄어들 수 있다 (환불은 1~10일 뒤 반영, 재수집으로 갱신)
CREATE OR REPLACE VIEW mart.mart_daily_store_kpi AS
SELECT order_date AS stat_date,
       count(*)                                                   AS orders_total,
       count(*) FILTER (WHERE status = 'CANCELLED')               AS orders_cancelled,
       count(*) FILTER (WHERE status = 'REFUNDED')                AS orders_refunded,
       count(*) FILTER (WHERE status = 'PAID')                    AS orders_paid,
       coalesce(sum(order_amount) FILTER (WHERE status <> 'CANCELLED'), 0) AS gross_revenue,
       coalesce(sum(order_amount) FILTER (WHERE status = 'REFUNDED'), 0)   AS refund_amount,
       coalesce(sum(order_amount) FILTER (WHERE status = 'PAID'), 0)       AS net_revenue,
       coalesce(sum(quantity) FILTER (WHERE status = 'PAID'), 0)           AS units_paid,
       coalesce(sum(discount_amount) FILTER (WHERE status = 'PAID'), 0)    AS discount_amount,
       -- AOV(객단가) = 순매출 / 결제 유지 주문 수. 주문 0건이면 NULL
       sum(order_amount) FILTER (WHERE status = 'PAID')
         / NULLIF(count(*) FILTER (WHERE status = 'PAID'), 0)            AS aov,
       -- 환불률 = 환불 주문 / 결제된 주문(취소 제외)
       count(*) FILTER (WHERE status = 'REFUNDED')::numeric
         / NULLIF(count(*) FILTER (WHERE status <> 'CANCELLED'), 0)       AS refund_rate,
       -- UTM 없는 주문 비율. 직접 유입 + 태그 누락이 섞여 있다. 갑자기 오르면 광고 링크의 UTM 누락을 의심
       count(*) FILTER (WHERE channel_group = 'no_utm')::numeric
         / NULLIF(count(*), 0)                                           AS no_utm_rate
  FROM core.fact_orders
 GROUP BY order_date;

COMMENT ON VIEW mart.mart_daily_store_kpi IS '자사몰 일별 KPI. net_revenue = PAID 금액 (취소·환불 제외)';

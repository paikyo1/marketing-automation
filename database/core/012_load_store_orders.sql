-- raw → core 표준화: 자사몰 주문 (한 run의 모든 페이지)
-- n8n은 호출만 한다:  SELECT * FROM core.load_store_orders($1)
--
--   - 페이지마다 payload.orders 배열 → 펼쳐 합친다
--   - ordered_at(+09:00 ISO) → timestamptz, order_date는 KST 날짜
--   - UTM 원본은 그대로 두고, 표준화한 utm_source와 channel_group을 따로 만든다
--   - order_id 기준 UPSERT: 재수집 때 환불로 바뀐 상태·환불 시각이 반영된다
--   - 오프셋 페이지네이션은 조회 중 데이터가 바뀌면 페이지 경계에서 같은 주문이 두 번 올 수 있다
--     → DISTINCT ON(order_id)로 1행만 남긴다 (뒤 페이지 우선)
-- 반환 컬럼을 바꾸면 CREATE OR REPLACE가 거부하므로 먼저 지운다
DROP FUNCTION IF EXISTS core.load_store_orders(bigint);
CREATE FUNCTION core.load_store_orders(p_run_id bigint)
RETURNS TABLE (rows_in_payload integer, orders_upserted integer, duplicate_rows integer,
               rows_quarantined integer)
LANGUAGE plpgsql
AS $$
DECLARE
    v_rows   integer;
    v_orders integer;
    v_stg    integer;
    v_quar   integer;
BEGIN
    SELECT coalesce(sum(jsonb_array_length(s.payload -> 'orders')), 0)
      INTO v_rows
      FROM raw.raw_store_orders s
     WHERE s.run_id = p_run_id;

    DROP TABLE IF EXISTS pg_temp._stg_store_orders;
    CREATE TEMP TABLE _stg_store_orders ON COMMIT DROP AS
    SELECT DISTINCT ON (o ->> 'order_id')
           o ->> 'order_id'                                              AS order_id,
           (o ->> 'ordered_at')::timestamptz                             AS ordered_at,
           ((o ->> 'ordered_at')::timestamptz AT TIME ZONE 'Asia/Seoul')::date AS order_date,
           o ->> 'status'                                                AS status,
           (o ->> 'refunded_at')::timestamptz                            AS refunded_at,
           o ->> 'product_id'                                            AS product_id,
           o ->> 'product_name'                                          AS product_name,
           (o ->> 'quantity')::integer                                   AS quantity,
           (o ->> 'unit_price')::numeric                                 AS unit_price,
           (o ->> 'discount_amount')::numeric                            AS discount_amount,
           (o ->> 'order_amount')::numeric                               AS order_amount,
           o -> 'utm' ->> 'source'                                       AS utm_source_raw,
           o -> 'utm' ->> 'medium'                                       AS utm_medium_raw,
           o -> 'utm' ->> 'campaign'                                     AS utm_campaign
      FROM raw.raw_store_orders s
     CROSS JOIN LATERAL jsonb_array_elements(s.payload -> 'orders') AS o
     WHERE s.run_id = p_run_id
     ORDER BY o ->> 'order_id', s.page_no DESC;
    GET DIAGNOSTICS v_stg = ROW_COUNT;

    -- 규칙 위반 주문은 격리하고 임시 테이블에서 뺀다 (Phase 6)
    v_quar := core.quarantine_invalid_orders(p_run_id);

    INSERT INTO core.fact_orders AS f
           (order_id, order_date, ordered_at, status, refunded_at, product_id, product_name,
            quantity, unit_price, discount_amount, order_amount,
            utm_source_raw, utm_medium_raw, utm_campaign, utm_source, channel_group, last_run_id)
    SELECT order_id, order_date, ordered_at, status, refunded_at, product_id, product_name,
           quantity, unit_price, discount_amount, order_amount,
           utm_source_raw, utm_medium_raw, utm_campaign,
           core.normalize_utm_source(utm_source_raw),
           core.channel_group(utm_source_raw, utm_medium_raw),
           p_run_id
      FROM _stg_store_orders
    ON CONFLICT (order_id) DO UPDATE SET
           order_date      = EXCLUDED.order_date,
           ordered_at      = EXCLUDED.ordered_at,
           status          = EXCLUDED.status,
           refunded_at     = EXCLUDED.refunded_at,
           product_id      = EXCLUDED.product_id,
           product_name    = EXCLUDED.product_name,
           quantity        = EXCLUDED.quantity,
           unit_price      = EXCLUDED.unit_price,
           discount_amount = EXCLUDED.discount_amount,
           order_amount    = EXCLUDED.order_amount,
           utm_source_raw  = EXCLUDED.utm_source_raw,
           utm_medium_raw  = EXCLUDED.utm_medium_raw,
           utm_campaign    = EXCLUDED.utm_campaign,
           utm_source      = EXCLUDED.utm_source,
           channel_group   = EXCLUDED.channel_group,
           last_run_id     = EXCLUDED.last_run_id,
           updated_at      = now();
    GET DIAGNOSTICS v_orders = ROW_COUNT;

    RETURN QUERY SELECT v_rows, v_orders, v_rows - v_stg, v_quar;
END;
$$;

COMMENT ON FUNCTION core.load_store_orders(bigint) IS 'raw.raw_store_orders(run_id) → core.fact_orders (order_id UPSERT, UTM 표준화)';

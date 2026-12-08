-- 격리 규칙 (Phase 6): 표준화 중인 행 중 업무 규칙을 어긴 행을 ops.quarantine_records로 옮긴다.
--
-- 왜 CHECK 제약만으로 부족한가:
--   CHECK 위반은 INSERT 문 전체를 실패시킨다. 7일 × 캠페인 수십 행 중 1행 때문에 전부 적재되지 않는다.
--   위반 행만 빼서 기록하고 나머지는 적재한다. CHECK 제약은 이 함수가 놓친 경우를 막는 최후 방어선으로 남긴다.
--
-- 호출 규약: 적재 함수가 표준화 결과를 임시 테이블에 만든 뒤 호출한다.
--   광고: _stg_ad (stat_date, account_id, campaign_id, impressions, clicks, cost, conversions, conversion_value)
--   주문: _stg_store_orders
-- 반환: 격리되어 임시 테이블에서 지운 행 수

CREATE OR REPLACE FUNCTION core.quarantine_invalid_ad_rows(p_run_id bigint, p_source text)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    v_removed integer;
BEGIN
    INSERT INTO ops.quarantine_records (run_id, source, record_key, rule, detail, record)
    SELECT p_run_id, p_source,
           coalesce(s.campaign_id, '?') || '|' || coalesce(s.stat_date::text, '?'),
           v.rule, v.detail, to_jsonb(s)
      FROM _stg_ad s
     CROSS JOIN LATERAL (VALUES
           ('required_fields',
            s.stat_date IS NULL OR s.account_id IS NULL OR s.campaign_id IS NULL
              OR s.impressions IS NULL OR s.clicks IS NULL OR s.cost IS NULL,
            '필수 값 누락'),
           ('negative_value',
            s.impressions < 0 OR s.clicks < 0 OR s.cost < 0 OR s.conversions < 0 OR s.conversion_value < 0,
            format('음수 값 (노출 %s, 클릭 %s, 광고비 %s, 전환 %s, 매출 %s)',
                   s.impressions, s.clicks, s.cost, s.conversions, s.conversion_value)),
           ('clicks_gt_impressions',
            s.clicks > s.impressions,
            format('클릭 %s > 노출 %s', s.clicks, s.impressions))
     ) AS v(rule, violated, detail)
     WHERE v.violated                        -- NULL(비교 불가)은 위반으로 보지 않는다. 필수 값 규칙이 잡는다
    ON CONFLICT (run_id, record_key, rule) DO NOTHING;

    -- 규칙 판정은 위 한 곳에만 둔다. 지울 때는 격리 기록을 기준으로 지운다
    DELETE FROM _stg_ad s
     USING ops.quarantine_records q
     WHERE q.run_id = p_run_id AND q.source = p_source
       AND q.record_key = coalesce(s.campaign_id, '?') || '|' || coalesce(s.stat_date::text, '?');
    GET DIAGNOSTICS v_removed = ROW_COUNT;
    RETURN v_removed;
END;
$$;

CREATE OR REPLACE FUNCTION core.quarantine_invalid_orders(p_run_id bigint)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    v_removed integer;
BEGIN
    INSERT INTO ops.quarantine_records (run_id, source, record_key, rule, detail, record)
    SELECT p_run_id, 'store_orders', coalesce(s.order_id, '?'), v.rule, v.detail, to_jsonb(s)
      FROM _stg_store_orders s
     CROSS JOIN LATERAL (VALUES
           ('required_fields',
            s.order_id IS NULL OR s.ordered_at IS NULL OR s.status IS NULL OR s.product_id IS NULL
              OR s.quantity IS NULL OR s.order_amount IS NULL,
            '필수 값 누락'),
           ('invalid_status',
            s.status NOT IN ('PAID', 'CANCELLED', 'REFUNDED'),
            format('알 수 없는 상태 %s', s.status)),
           ('invalid_quantity', s.quantity <= 0, format('수량 %s', s.quantity)),
           ('negative_value',
            s.unit_price < 0 OR s.discount_amount < 0 OR s.order_amount < 0,
            format('음수 금액 (단가 %s, 할인 %s, 결제 %s)', s.unit_price, s.discount_amount, s.order_amount)),
           -- 결제 금액 = 단가 × 수량 - 할인. 어긋나면 어느 값이 맞는지 알 수 없으므로 매출에 넣지 않는다
           ('amount_mismatch',
            s.order_amount <> s.unit_price * s.quantity - s.discount_amount,
            format('결제 %s ≠ 단가 %s × 수량 %s - 할인 %s',
                   s.order_amount, s.unit_price, s.quantity, s.discount_amount))
     ) AS v(rule, violated, detail)
     WHERE v.violated
    ON CONFLICT (run_id, record_key, rule) DO NOTHING;

    DELETE FROM _stg_store_orders s
     USING ops.quarantine_records q
     WHERE q.run_id = p_run_id AND q.source = 'store_orders'
       AND q.record_key = coalesce(s.order_id, '?');
    GET DIAGNOSTICS v_removed = ROW_COUNT;
    RETURN v_removed;
END;
$$;

COMMENT ON FUNCTION core.quarantine_invalid_ad_rows(bigint, text) IS '_stg_ad의 규칙 위반 행 → ops.quarantine_records (임시 테이블에서 제거)';
COMMENT ON FUNCTION core.quarantine_invalid_orders(bigint) IS '_stg_store_orders의 규칙 위반 행 → ops.quarantine_records (임시 테이블에서 제거)';

-- 자사몰 주문 fact: 주문 1건 = 1행
-- 광고 매체의 '기여 매출'과 달리 실제로 결제된 매출이다. 두 값은 합산하지 않는다.
-- 주문 상태는 나중에 바뀐다(환불) → 최근 N일을 재수집해 ON CONFLICT DO UPDATE로 덮어쓴다.

-- UTM 표준화: 같은 매체를 여러 표기로 적은 값을 하나로 모은다.
--   source : 소문자·공백 제거 후 별칭 정리 (fb, facebook, instagram, meta → meta / google.* → google)
--   channel_group : source + medium으로 유입 채널을 분류
--     cpc·paid_social 등 유료 매체 → google_ads / meta_ads / naver_ads / other_paid
--     email → email, organic → organic, UTM 없음 → no_utm (직접 유입과 UTM 누락을 구분할 수 없음)
CREATE OR REPLACE FUNCTION core.normalize_utm_source(p_source text)
RETURNS text
LANGUAGE sql IMMUTABLE
AS $$
    SELECT CASE
               WHEN s IS NULL OR s = '' THEN NULL
               WHEN s IN ('facebook', 'fb', 'meta', 'instagram', 'ig') THEN 'meta'
               WHEN s = 'google' OR s LIKE 'google.%' THEN 'google'
               ELSE s
           END
      FROM (SELECT lower(trim(p_source)) AS s) x;
$$;

CREATE OR REPLACE FUNCTION core.channel_group(p_source text, p_medium text)
RETURNS text
LANGUAGE sql IMMUTABLE
AS $$
    SELECT CASE
               WHEN s IS NULL AND m IS NULL THEN 'no_utm'
               WHEN m IN ('cpc', 'ppc', 'paid', 'paid_social', 'paidsocial') THEN
                   CASE s WHEN 'google' THEN 'google_ads' WHEN 'meta' THEN 'meta_ads'
                          WHEN 'naver' THEN 'naver_ads' ELSE 'other_paid' END
               WHEN m = 'email' THEN 'email'
               WHEN m = 'organic' THEN 'organic'
               ELSE 'other'
           END
      FROM (SELECT core.normalize_utm_source(p_source) AS s, lower(trim(p_medium)) AS m) x;
$$;

CREATE TABLE IF NOT EXISTS core.fact_orders (
    order_id         text          PRIMARY KEY,
    order_date       date          NOT NULL,   -- 주문 시각의 KST 날짜
    ordered_at       timestamptz   NOT NULL,
    status           text          NOT NULL CHECK (status IN ('PAID', 'CANCELLED', 'REFUNDED')),
    refunded_at      timestamptz,
    product_id       text          NOT NULL,
    product_name     text          NOT NULL,
    quantity         integer       NOT NULL CHECK (quantity > 0),
    unit_price       numeric(12,0) NOT NULL CHECK (unit_price >= 0),
    discount_amount  numeric(12,0) NOT NULL CHECK (discount_amount >= 0),
    order_amount     numeric(12,0) NOT NULL CHECK (order_amount >= 0),
    utm_source_raw   text,                     -- 원본 표기 그대로 (추적용)
    utm_medium_raw   text,
    utm_campaign     text,
    utm_source       text,                     -- core.normalize_utm_source
    channel_group    text          NOT NULL,   -- core.channel_group
    last_run_id      bigint        NOT NULL REFERENCES ops.pipeline_runs (run_id),
    updated_at       timestamptz   NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_fact_orders_date ON core.fact_orders (order_date);

COMMENT ON TABLE core.fact_orders IS '자사몰 주문 (주문 단위). 실매출 기준, 광고 기여 매출과 합산 금지';
COMMENT ON COLUMN core.fact_orders.channel_group IS 'UTM 기반 유입 채널. no_utm = 직접 유입 또는 UTM 누락 (구분 불가)';

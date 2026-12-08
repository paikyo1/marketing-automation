-- 캠페인 차원: 매체 × 계정 × 캠페인 = 1행
-- 캠페인명·상태는 '조회 시점의 현재 값'으로 내려오므로 일별 fact가 아니라 여기서 최신값으로 관리한다(SCD Type 1).
CREATE TABLE IF NOT EXISTS core.dim_campaigns (
    source           text        NOT NULL,   -- 'google_ads' | 'meta_ads'
    account_id       text        NOT NULL,
    campaign_id      text        NOT NULL,
    campaign_name    text        NOT NULL,
    channel_type     text,                   -- 광고 상품 (SEARCH, PERFORMANCE_MAX ...)
    status           text,                   -- 마지막 수집 시점의 상태
    first_seen_date  date        NOT NULL,   -- 성과 데이터가 처음 나타난 날짜
    last_seen_date   date        NOT NULL,
    updated_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, account_id, campaign_id)
);

COMMENT ON TABLE core.dim_campaigns IS '캠페인 차원 (최신값 유지, SCD1)';

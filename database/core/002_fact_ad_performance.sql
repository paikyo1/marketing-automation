-- 광고 성과 fact: 날짜 × 매체 × 계정 × 캠페인 = 1행 (매체 간 표준화된 단위·타입)
-- 같은 키를 다시 적재하면 ON CONFLICT DO UPDATE로 덮어쓴다 → 재실행해도 중복 없음, 사후 갱신된 전환 반영.
CREATE TABLE IF NOT EXISTS core.fact_ad_performance (
    stat_date         date          NOT NULL,
    source            text          NOT NULL,
    account_id        text          NOT NULL,
    campaign_id       text          NOT NULL,
    impressions       bigint        NOT NULL,
    clicks            bigint        NOT NULL,
    cost              numeric(18,2) NOT NULL,  -- KRW (Google costMicros / 1,000,000)
    conversions       numeric(12,2) NOT NULL,  -- 기여 모델에 따라 소수 가능
    conversion_value  numeric(18,2) NOT NULL,  -- 광고 매체가 보고한 기여 매출 (자사몰 실매출과 다름)
    last_run_id       bigint        NOT NULL REFERENCES ops.pipeline_runs (run_id),
    updated_at        timestamptz   NOT NULL DEFAULT now(),
    PRIMARY KEY (source, account_id, campaign_id, stat_date),
    FOREIGN KEY (source, account_id, campaign_id)
        REFERENCES core.dim_campaigns (source, account_id, campaign_id),
    -- 최후 방어선. 규칙 위반 행은 적재 전에 격리하는 것이 원칙(Phase 6)
    CHECK (impressions >= 0 AND clicks >= 0 AND cost >= 0
           AND conversions >= 0 AND conversion_value >= 0),
    CHECK (clicks <= impressions)
);

CREATE INDEX IF NOT EXISTS ix_fact_ad_performance_date
    ON core.fact_ad_performance (stat_date);

COMMENT ON TABLE core.fact_ad_performance IS '광고 성과 (일 × 캠페인), 매체 간 표준화';
COMMENT ON COLUMN core.fact_ad_performance.conversion_value IS '매체 보고 기여 매출. 매체 간 중복 기여 가능, 자사몰 매출과 합산 금지';

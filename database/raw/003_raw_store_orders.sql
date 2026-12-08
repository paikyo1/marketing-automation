-- 자사몰 주문 API 응답 원본: 실행(run) × 응답 페이지 = 1행 (구조는 raw.raw_google_ads와 같다)
-- 페이지네이션 응답은 페이지마다 1행. page_no는 n8n이 받은 순서(1부터)다.
CREATE TABLE IF NOT EXISTS raw.raw_store_orders (
    raw_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          bigint      NOT NULL REFERENCES ops.pipeline_runs (run_id),
    page_no         integer     NOT NULL DEFAULT 1,
    request_params  jsonb       NOT NULL,
    payload         jsonb       NOT NULL,   -- 페이지 응답 본문 전체
    fetched_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, page_no)
);

COMMENT ON TABLE raw.raw_store_orders IS '자사몰 주문 API 응답 원본 (실행 × 페이지 단위, append-only)';

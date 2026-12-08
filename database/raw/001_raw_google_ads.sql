-- Google Ads형 API 응답 원본: 실행(run) × 응답 페이지 = 1행
-- 원본을 그대로 보존하므로 표준화 로직이 바뀌어도 API를 다시 호출하지 않고 재처리할 수 있다.
-- 재실행하면 새 run_id로 행이 추가된다(append-only). 중복 제거는 core 단계의 UPSERT가 맡는다.
CREATE TABLE IF NOT EXISTS raw.raw_google_ads (
    raw_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          bigint      NOT NULL REFERENCES ops.pipeline_runs (run_id),
    page_no         integer     NOT NULL DEFAULT 1,
    request_params  jsonb       NOT NULL,   -- 예: {"date_from": "...", "date_to": "..."}
    payload         jsonb       NOT NULL,   -- API 응답 본문 전체
    fetched_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, page_no)
);

COMMENT ON TABLE raw.raw_google_ads IS 'Google Ads형 API 응답 원본 (실행 × 페이지 단위, append-only)';

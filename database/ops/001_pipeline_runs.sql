-- 파이프라인 실행 기록: 매체(source) × 실행 1회 = 1행
-- "데이터가 없다"가 '수집 실패/미수집(누락)'인지 '수집 성공했는데 성과 0'인지를 구분하는 근거가 된다.
CREATE TABLE IF NOT EXISTS ops.pipeline_runs (
    run_id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workflow          text        NOT NULL,                 -- 예: 'wf1_ingest'
    source            text        NOT NULL,                 -- 'google_ads' | 'meta_ads' | 'store_orders'
    run_date          date        NOT NULL,                 -- 기준일 (보통 KST 전날)
    window_start      date        NOT NULL,                 -- 재수집 구간 시작 (run_date - 6)
    window_end        date        NOT NULL,                 -- 재수집 구간 끝 (= run_date)
    status            text        NOT NULL DEFAULT 'running'
                      CHECK (status IN ('running', 'success', 'failed')),
    rows_fetched      integer,                              -- API에서 받은 행 수
    rows_loaded       integer,                              -- core에 반영된 행 수
    rows_quarantined  integer,                              -- 규칙 위반으로 격리된 행 수 (Phase 6)
    dq_status         text CHECK (dq_status IN ('pass', 'warn', 'fail')),  -- 정합성 검증 결과 (Phase 6)
    error_message     text,
    n8n_execution_id  text,                                 -- n8n 실행 기록과 연결
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz,
    CHECK (window_start <= window_end)
);

-- Phase 5 이전에 만든 DB에도 컬럼을 추가한다 (이미 있으면 아무것도 하지 않음)
ALTER TABLE ops.pipeline_runs ADD COLUMN IF NOT EXISTS rows_quarantined integer;
ALTER TABLE ops.pipeline_runs ADD COLUMN IF NOT EXISTS dq_status text
    CHECK (dq_status IN ('pass', 'warn', 'fail'));

CREATE INDEX IF NOT EXISTS ix_pipeline_runs_source_date
    ON ops.pipeline_runs (source, run_date);

COMMENT ON TABLE ops.pipeline_runs IS '매체별 수집 실행 1회 = 1행. 누락과 실제 0을 구분하는 근거';

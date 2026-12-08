-- 정합성 검증(Phase 6): 격리된 행과 검증 결과
--
-- quarantine_records : 업무 규칙을 어겨 core에 넣지 않은 행. 위반 규칙마다 1행 (한 행이 두 규칙을 어기면 2행)
-- data_quality_results: 실행(run) 1회에 대한 검사 결과. 검사마다 1행. 같은 run을 다시 검사하면 덮어쓴다
--
-- severity
--   error : 데이터를 믿을 수 없다 (원본과 적재 결과 불일치 등) → 실행 실패 처리, 리포팅 보류
--   warn  : 일부 행이 빠졌지만 나머지는 믿을 수 있다 (격리, 날짜 공백) → 진행하고 경고
CREATE TABLE IF NOT EXISTS ops.quarantine_records (
    quarantine_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id         bigint      NOT NULL REFERENCES ops.pipeline_runs (run_id),
    source         text        NOT NULL,
    record_key     text        NOT NULL,   -- 광고: 'campaign_id|stat_date', 주문: order_id
    rule           text        NOT NULL,   -- 예: clicks_gt_impressions
    detail         text,                   -- 사람이 읽는 설명 (예: '클릭 3600 > 노출 3000')
    record         jsonb       NOT NULL,   -- 표준화 직전 값. 원본 응답은 raw에 그대로 있다
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, record_key, rule)      -- 같은 run을 다시 적재해도 중복 격리 없음
);

CREATE TABLE IF NOT EXISTS ops.data_quality_results (
    result_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      bigint      NOT NULL REFERENCES ops.pipeline_runs (run_id),
    source      text        NOT NULL,
    check_name  text        NOT NULL,
    severity    text        NOT NULL CHECK (severity IN ('error', 'warn')),
    passed      boolean     NOT NULL,
    expected    numeric,
    actual      numeric,
    details     jsonb,                     -- 실패한 키 목록 등 (최대 20개)
    checked_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, check_name)
);

COMMENT ON TABLE ops.quarantine_records IS '규칙 위반으로 core에 적재하지 않은 행 (위반 규칙마다 1행)';
COMMENT ON TABLE ops.data_quality_results IS '수집 실행별 정합성 검사 결과 (검사마다 1행)';

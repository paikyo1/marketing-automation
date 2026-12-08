-- 이상 감지 결과: 평가일 × 매체 × 캠페인 × 지표 = 1행
-- 같은 날짜를 다시 판정하면 UPSERT로 갱신된다 (재실행해도 행이 늘지 않음).
-- 재수집으로 값이 바뀌어 더 이상 이상이 아니면 status = 'cleared' (늦게 집계된 전환으로 해소된 경우).
CREATE TABLE IF NOT EXISTS mart.mart_anomaly_alerts (
    alert_id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    stat_date          date        NOT NULL,              -- 평가일
    source             text        NOT NULL,
    account_id         text        NOT NULL,
    campaign_id        text        NOT NULL,
    metric             text        NOT NULL REFERENCES ops.anomaly_rules (metric),
    direction          text        NOT NULL,
    current_value      numeric,                           -- 평가일 값
    baseline_value     numeric,                           -- 직전 7일(평가일 제외) 값. 금액은 일평균, 비율은 합계 기준
    change_rate        numeric     NOT NULL,              -- current / baseline - 1
    threshold          numeric     NOT NULL,              -- 판정 당시 임계값 (규칙이 바뀌어도 기록 유지)
    context            jsonb       NOT NULL,              -- 관련 지표 전체 (요약·LLM 입력용)
    summary_text       text        NOT NULL,              -- 규칙 기반 템플릿 요약
    summary_source     text        NOT NULL DEFAULT 'template',
    status             text        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'cleared')),
    first_detected_at  timestamptz NOT NULL DEFAULT now(),
    last_evaluated_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (stat_date, source, account_id, campaign_id, metric),
    FOREIGN KEY (source, account_id, campaign_id)
        REFERENCES core.dim_campaigns (source, account_id, campaign_id)
);

COMMENT ON TABLE mart.mart_anomaly_alerts IS '규칙 기반 이상 감지 결과 (평가일 × 캠페인 × 지표)';

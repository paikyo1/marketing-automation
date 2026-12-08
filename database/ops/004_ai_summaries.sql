-- AI 요약 기록(Phase 7): 이상 알림 요약 요청 1회 = 1행 (캠페인 × 평가일 단위)
--
-- 왜 남기나
--   1) 비용: LLM 호출마다 토큰·추정 비용을 남겨 일별 사용량을 본다 (실패한 호출도 과금될 수 있다)
--   2) 감사: 외부로 보낸 입력(llm_input)을 그대로 남겨, 화이트리스트 밖 데이터가 나가지 않았는지 확인한다
--   3) 재현: 같은 입력(input_hash)에 어떤 요약이 나왔는지, 프롬프트 버전별로 비교한다
--
-- summary_source
--   llm          : LLM 구조화 출력이 스키마 검증을 통과함
--   template     : analytics_api가 규칙 기반 템플릿으로 대체함 (fallback_reason에 이유)
--   sql_template : analytics_api 자체에 닿지 못해 n8n이 SQL 문장(summary_text)만으로 알림을 보냄
-- llm_input이 실제로 외부(Anthropic)로 나간 것은 provider가 채워진 행뿐이다 (LLM 꺼짐·Key 없음이면 나가지 않음).
CREATE TABLE IF NOT EXISTS ops.ai_summaries (
    summary_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at        timestamptz NOT NULL DEFAULT now(),
    n8n_execution_id  text,
    stat_date         date        NOT NULL,
    source            text        NOT NULL,
    account_id        text        NOT NULL,
    campaign_id       text        NOT NULL,
    alert_ids         bigint[]    NOT NULL,
    input_hash        text,                    -- analytics_api가 계산한 입력 SHA-256
    llm_input         jsonb       NOT NULL,    -- 요약 요청 본문 (화이트리스트 적용 결과)
    summary           jsonb,                   -- summary, observations, hypotheses, metrics_to_check, recommended_checks
    summary_source    text        NOT NULL CHECK (summary_source IN ('llm', 'template', 'sql_template')),
    fallback_reason   text,
    provider          text,
    model             text,                    -- 실제로 응답한 모델
    prompt_version    text,
    input_tokens      integer     NOT NULL DEFAULT 0,
    output_tokens     integer     NOT NULL DEFAULT 0,   -- 사고(thinking) 토큰 포함
    cost_usd          numeric(12, 6) NOT NULL DEFAULT 0, -- 단가표 기준 추정치 (청구서가 기준)
    latency_ms        integer,
    request_id        text
);

CREATE INDEX IF NOT EXISTS ai_summaries_stat_date_idx ON ops.ai_summaries (stat_date);

COMMENT ON TABLE ops.ai_summaries IS '이상 알림 AI 요약 요청 기록 (요약 결과·토큰·비용·보낸 입력)';

-- 일별 LLM 사용량. 비용 확인용
CREATE OR REPLACE VIEW ops.v_llm_usage_daily AS
SELECT created_at::date AS call_date,
       summary_source,
       coalesce(model, '-')      AS model,
       count(*)                   AS requests,
       count(*) FILTER (WHERE provider IS NOT NULL) AS llm_calls,
       sum(input_tokens)          AS input_tokens,
       sum(output_tokens)         AS output_tokens,
       sum(cost_usd)              AS cost_usd
  FROM ops.ai_summaries
 GROUP BY 1, 2, 3;

COMMENT ON VIEW ops.v_llm_usage_daily IS '일별·출처별 AI 요약 요청 수와 토큰·추정 비용';

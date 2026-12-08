-- 알림 발송 기록과 미발송 알림 뷰.
-- (ops 스키마 객체지만 mart.mart_anomaly_alerts를 참조하므로 marts 다음 순서로 적용되도록 이 폴더에 둔다)

-- 발송에 성공한 알림만 기록한다. (alert_id, channel)이 UNIQUE라 같은 알림은 채널별로 한 번만 기록된다.
-- 순서: 전송 → 성공 시 기록 (at-least-once). 전송 성공 후 기록이 실패하면 다음 실행에서 한 번 더 갈 수 있다.
CREATE TABLE IF NOT EXISTS ops.notification_log (
    notification_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_id          bigint      NOT NULL REFERENCES mart.mart_anomaly_alerts (alert_id) ON DELETE CASCADE,
    channel           text        NOT NULL,   -- 'slack'
    sent_at           timestamptz NOT NULL DEFAULT now(),
    n8n_execution_id  text,
    response          text,                   -- 수신 측 응답 본문 (Slack: "ok")
    UNIQUE (alert_id, channel)
);

-- Slack으로 아직 보내지 않은 open 알림을 '캠페인 단위'로 묶는다 (캠페인 1개 = Slack 메시지 1개).
CREATE OR REPLACE VIEW ops.v_pending_slack_alerts AS
SELECT a.stat_date,
       a.source,
       a.account_id,
       a.campaign_id,
       d.campaign_name,
       d.channel_type,
       array_agg(a.alert_id ORDER BY a.alert_id) AS alert_ids,
       jsonb_agg(jsonb_build_object(
           'metric',        a.metric,
           'label',         r.metric_label,
           'direction',     a.direction,
           'current_fmt',   mart.fmt_metric(a.metric, a.current_value),
           'baseline_fmt',  mart.fmt_metric(a.metric, a.baseline_value),
           'change_fmt',    mart.fmt_change(a.change_rate),
           'change_rate',   round(a.change_rate, 4),
           'threshold',     a.threshold,
           'summary',       a.summary_text,
           'check_items',   to_jsonb(r.check_items)
       ) ORDER BY a.alert_id) AS alerts,
       (array_agg(a.context ORDER BY a.alert_id))[1] AS context,
       -- Phase 7: AI 요약 요청 본문. LLM으로 보낼 수 있는 필드만 여기서 고른다 (화이트리스트 1단계).
       -- account_id·campaign_id·내부 ID는 넣지 않는다. analytics_api가 선언되지 않은 필드를 다시 거부한다(2단계).
       -- (CREATE OR REPLACE VIEW는 기존 컬럼 뒤에 새 컬럼을 붙이는 변경만 허용하므로 마지막에 둔다)
       jsonb_build_object(
           'stat_date',       a.stat_date,
           'source',          a.source,
           'channel_type',    d.channel_type,
           'campaign_name',   d.campaign_name,
           'baseline_period', (array_agg(a.context -> 'baseline_period' ORDER BY a.alert_id))[1],
           'alerts', jsonb_agg(jsonb_build_object(
               'metric',         a.metric,
               'label',          r.metric_label,
               'direction',      a.direction,
               'current_value',  a.current_value,
               'baseline_value', a.baseline_value,
               'change_rate',    round(a.change_rate, 4),
               'threshold',      a.threshold,
               'rule_summary',   a.summary_text,
               'check_items',    to_jsonb(r.check_items),
               'significance',   a.context -> 'significance'
           ) ORDER BY a.alert_id),
           'current',  (array_agg(a.context -> 'current'  ORDER BY a.alert_id))[1],
           'baseline', (array_agg(a.context -> 'baseline' ORDER BY a.alert_id))[1],
           'changes',  (array_agg(a.context -> 'changes'  ORDER BY a.alert_id))[1]
       ) AS llm_input
  FROM mart.mart_anomaly_alerts a
  JOIN core.dim_campaigns d USING (source, account_id, campaign_id)
  JOIN ops.anomaly_rules r USING (metric)
 WHERE a.status = 'open'
   AND NOT EXISTS (SELECT 1 FROM ops.notification_log n
                    WHERE n.alert_id = a.alert_id AND n.channel = 'slack')
 GROUP BY a.stat_date, a.source, a.account_id, a.campaign_id, d.campaign_name, d.channel_type;

COMMENT ON VIEW ops.v_pending_slack_alerts IS 'Slack 미발송 open 알림 (캠페인 단위로 묶음)';

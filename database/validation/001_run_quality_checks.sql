-- 정합성 검증 (Phase 6): 수집 실행(run) 1회의 결과를 검사해 ops.data_quality_results에 기록한다.
-- n8n은 적재 직후 호출만 한다:  SELECT * FROM ops.run_quality_checks($1)
--
-- 검사 (severity)
--   payload_duplicate_keys   warn  : 응답 안에 같은 키가 두 번 (페이지 경계 중복)
--   row_count_reconciliation error : 원본 고유 키 수 = 이번 run이 core에 반영한 행 + 격리 행
--   cost/amount_reconciliation error : 원본 합계(격리 제외) = core 합계 (단위 변환·누락 버그 검출)
--   primary_key_unique       error : core 구간에 같은 키가 두 번 (재실행 중복 적재)
--   core_rule_violations     error : core 구간에 규칙 위반 행 (격리가 놓친 경우)
--   quarantined_rows         warn  : 이번 run에서 격리한 행
--   missing_dates            error : 구간 안에 행이 하나도 없는 날짜 (소스 전체 누락)
--   campaign_date_gaps       warn  : 캠페인의 첫·마지막 날짜 사이에 빠진 날 (광고만)
--   stale_rows               warn  : 구간 안인데 이번 run이 갱신하지 않은 core 행 (원본에서 사라짐)
--
-- 결과: error 실패가 있으면 dq_status = 'fail', warn만 있으면 'warn', 모두 통과면 'pass'
-- 주의: 대사(reconciliation)는 '이번 run이 마지막으로 쓴 행(last_run_id)'을 기준으로 하므로 적재 직후에 실행한다.
--       뒤 run이 같은 행을 덮어쓴 다음 예전 run을 다시 검사하면 불일치로 나온다.
CREATE OR REPLACE FUNCTION ops.run_quality_checks(p_run_id bigint)
RETURNS TABLE (check_name text, severity text, passed boolean, expected numeric, actual numeric, details jsonb)
LANGUAGE plpgsql
AS $$
#variable_conflict use_column
DECLARE
    r ops.pipeline_runs%ROWTYPE;
    v_days integer;
    v_status text;
BEGIN
    SELECT * INTO r FROM ops.pipeline_runs WHERE run_id = p_run_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'run_id % 가 없습니다', p_run_id;
    END IF;
    v_days := r.window_end - r.window_start + 1;

    DROP TABLE IF EXISTS pg_temp._dq;
    CREATE TEMP TABLE _dq (check_name text, severity text, passed boolean,
                           expected numeric, actual numeric, details jsonb) ON COMMIT DROP;

    -- 원본 행을 검사용 공통 형태로 펼친다 (적재 함수와 별개로 다시 읽는다: 적재 함수의 버그를 잡기 위해)
    DROP TABLE IF EXISTS pg_temp._dq_raw;
    IF r.source = 'google_ads' THEN
        CREATE TEMP TABLE _dq_raw ON COMMIT DROP AS
        SELECT g.page_no, x -> 'campaign' ->> 'id' || '|' || (x -> 'segments' ->> 'date') AS rec_key,
               (x -> 'segments' ->> 'date')::date AS stat_date,
               round((x -> 'metrics' ->> 'costMicros')::numeric / 1000000, 2) AS amount
          FROM raw.raw_google_ads g CROSS JOIN LATERAL jsonb_array_elements(g.payload -> 'results') x
         WHERE g.run_id = p_run_id;
    ELSIF r.source = 'meta_ads' THEN
        CREATE TEMP TABLE _dq_raw ON COMMIT DROP AS
        SELECT m.page_no, (x ->> 'campaign_id') || '|' || (x ->> 'date_start') AS rec_key,
               (x ->> 'date_start')::date AS stat_date, (x ->> 'spend')::numeric AS amount
          FROM raw.raw_meta_ads m CROSS JOIN LATERAL jsonb_array_elements(m.payload -> 'data') x
         WHERE m.run_id = p_run_id;
    ELSIF r.source = 'store_orders' THEN
        CREATE TEMP TABLE _dq_raw ON COMMIT DROP AS
        SELECT s.page_no, x ->> 'order_id' AS rec_key,
               ((x ->> 'ordered_at')::timestamptz AT TIME ZONE 'Asia/Seoul')::date AS stat_date,
               (x ->> 'order_amount')::numeric AS amount
          FROM raw.raw_store_orders s CROSS JOIN LATERAL jsonb_array_elements(s.payload -> 'orders') x
         WHERE s.run_id = p_run_id;
    ELSE
        RAISE EXCEPTION '알 수 없는 source: %', r.source;
    END IF;

    -- core에서 이번 구간에 해당하는 행 (공통 형태)
    DROP TABLE IF EXISTS pg_temp._dq_core;
    IF r.source = 'store_orders' THEN
        CREATE TEMP TABLE _dq_core ON COMMIT DROP AS
        SELECT order_id AS rec_key, order_date AS stat_date, order_amount AS amount, last_run_id,
               NULL::text AS campaign_id,
               (order_amount < 0 OR unit_price < 0 OR discount_amount < 0 OR quantity <= 0
                OR order_amount <> unit_price * quantity - discount_amount) AS violates
          FROM core.fact_orders
         WHERE order_date BETWEEN r.window_start AND r.window_end;
    ELSE
        CREATE TEMP TABLE _dq_core ON COMMIT DROP AS
        SELECT campaign_id || '|' || stat_date AS rec_key, stat_date, cost AS amount, last_run_id,
               campaign_id,
               (impressions < 0 OR clicks < 0 OR cost < 0 OR conversions < 0 OR conversion_value < 0
                OR clicks > impressions) AS violates
          FROM core.fact_ad_performance
         WHERE source = r.source AND stat_date BETWEEN r.window_start AND r.window_end;
    END IF;

    -- 1. 응답 안 중복 키
    INSERT INTO _dq
    SELECT 'payload_duplicate_keys', 'warn', count(*) = count(DISTINCT rec_key), 0,
           count(*) - count(DISTINCT rec_key),
           (SELECT jsonb_agg(k) FROM (SELECT rec_key AS k FROM _dq_raw GROUP BY rec_key
                                       HAVING count(*) > 1 ORDER BY 1 LIMIT 20) d)
      FROM _dq_raw;

    -- 2. 행 수 대사: 원본 고유 키 = core 반영(이번 run) + 격리
    INSERT INTO _dq
    SELECT 'row_count_reconciliation', 'error', e = a, e, a,
           jsonb_build_object('raw_keys', e, 'loaded', l, 'quarantined', q)
      FROM (SELECT (SELECT count(DISTINCT rec_key) FROM _dq_raw) AS e,
                   (SELECT count(*) FROM _dq_core WHERE last_run_id = p_run_id) AS l,
                   (SELECT count(DISTINCT record_key) FROM ops.quarantine_records WHERE run_id = p_run_id) AS q) t,
           LATERAL (SELECT t.l + t.q AS a) x;

    -- 3. 금액 대사: 원본(중복은 뒤 페이지 우선, 격리 제외) 합계 = core(이번 run) 합계
    INSERT INTO _dq
    SELECT CASE WHEN r.source = 'store_orders' THEN 'amount_reconciliation' ELSE 'cost_reconciliation' END,
           'error', coalesce(e, 0) = coalesce(a, 0), coalesce(e, 0), coalesce(a, 0), NULL
      FROM (SELECT (SELECT sum(amount) FROM (
                        SELECT DISTINCT ON (rec_key) rec_key, amount FROM _dq_raw
                         ORDER BY rec_key, page_no DESC) d
                     WHERE NOT EXISTS (SELECT 1 FROM ops.quarantine_records q
                                        WHERE q.run_id = p_run_id AND q.record_key = d.rec_key)) AS e,
                   (SELECT sum(amount) FROM _dq_core WHERE last_run_id = p_run_id) AS a) t;

    -- 4. core 키 중복 (PK가 막지만, 재실행 중복 적재가 없다는 것을 결과로 남긴다)
    INSERT INTO _dq
    SELECT 'primary_key_unique', 'error', count(*) = count(DISTINCT rec_key), 0,
           count(*) - count(DISTINCT rec_key), NULL
      FROM _dq_core;

    -- 5. core 규칙 위반 (격리가 놓쳤거나, 예전에 규칙 없이 들어온 행)
    INSERT INTO _dq
    SELECT 'core_rule_violations', 'error', count(*) FILTER (WHERE violates) = 0, 0,
           count(*) FILTER (WHERE violates),
           (SELECT jsonb_agg(rec_key) FROM (SELECT rec_key FROM _dq_core WHERE violates
                                             ORDER BY 1 LIMIT 20) d)
      FROM _dq_core;

    -- 6. 격리
    INSERT INTO _dq
    SELECT 'quarantined_rows', 'warn', count(DISTINCT record_key) = 0, 0, count(DISTINCT record_key),
           (SELECT jsonb_agg(jsonb_build_object('key', record_key, 'rule', rule, 'detail', detail))
              FROM (SELECT record_key, rule, detail FROM ops.quarantine_records
                     WHERE run_id = p_run_id ORDER BY 1, 2 LIMIT 20) d)
      FROM ops.quarantine_records WHERE run_id = p_run_id;

    -- 7. 날짜 누락: 구간 안에 행이 하나도 없는 날
    INSERT INTO _dq
    SELECT 'missing_dates', 'error', count(*) = 0, v_days, v_days - count(*),
           jsonb_agg(d::date ORDER BY d)
      FROM generate_series(r.window_start, r.window_end, interval '1 day') g(d)
     WHERE NOT EXISTS (SELECT 1 FROM _dq_core c WHERE c.stat_date = g.d::date);

    -- 8. 캠페인 날짜 공백 (광고만): 그 캠페인이 구간 안에서 처음·마지막으로 나온 날 사이의 빈 날
    --    (시작 전·종료 후는 공백이 아니다. 격리로 빠진 날이 여기서 드러난다)
    IF r.source <> 'store_orders' THEN
        INSERT INTO _dq
        SELECT 'campaign_date_gaps', 'warn', count(*) = 0, 0, count(*),
               jsonb_agg(campaign_id || '|' || d::date ORDER BY campaign_id, d)
          FROM (SELECT campaign_id, min(stat_date) AS f, max(stat_date) AS l
                  FROM _dq_core GROUP BY campaign_id) span
          CROSS JOIN LATERAL generate_series(span.f, span.l, interval '1 day') g(d)
         WHERE NOT EXISTS (SELECT 1 FROM _dq_core c
                            WHERE c.campaign_id = span.campaign_id AND c.stat_date = g.d::date);
    END IF;

    -- 9. 이번 run이 갱신하지 않은 구간 내 행 (원본에서 사라진 캠페인·주문)
    INSERT INTO _dq
    SELECT 'stale_rows', 'warn', count(*) = 0, 0, count(*),
           (SELECT jsonb_agg(rec_key) FROM (SELECT rec_key FROM _dq_core c
                                             WHERE c.last_run_id <> p_run_id
                                               AND NOT EXISTS (SELECT 1 FROM ops.quarantine_records q
                                                                WHERE q.run_id = p_run_id AND q.record_key = c.rec_key)
                                             ORDER BY 1 LIMIT 20) d)
      FROM _dq_core c
     WHERE c.last_run_id <> p_run_id
       -- 격리된 키는 예전 값이 남아 있을 수 있다. 격리 경고로 이미 알렸으므로 여기서는 세지 않는다
       AND NOT EXISTS (SELECT 1 FROM ops.quarantine_records q
                        WHERE q.run_id = p_run_id AND q.record_key = c.rec_key);

    -- 기록 (같은 run을 다시 검사하면 덮어쓴다)
    DELETE FROM ops.data_quality_results WHERE run_id = p_run_id;
    INSERT INTO ops.data_quality_results (run_id, source, check_name, severity, passed, expected, actual, details)
    SELECT p_run_id, r.source, check_name, severity, passed, expected, actual, details FROM _dq;

    SELECT CASE WHEN bool_or(NOT passed AND severity = 'error') THEN 'fail'
                WHEN bool_or(NOT passed) THEN 'warn'
                ELSE 'pass' END
      INTO v_status FROM _dq;
    UPDATE ops.pipeline_runs
       SET dq_status = v_status,
           rows_quarantined = (SELECT count(DISTINCT record_key) FROM ops.quarantine_records WHERE run_id = p_run_id)
     WHERE run_id = p_run_id;

    RETURN QUERY SELECT * FROM _dq ORDER BY (severity = 'error') DESC, passed, check_name;
END;
$$;

COMMENT ON FUNCTION ops.run_quality_checks(bigint) IS '수집 run 1회의 정합성 검사 → ops.data_quality_results, pipeline_runs.dq_status';

-- 알림·리포트 문장용 포맷 함수
CREATE OR REPLACE FUNCTION mart.fmt_metric(p_metric text, p_value numeric)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN p_value IS NULL THEN '-'
        WHEN p_metric IN ('spend', 'conversion_value', 'cpa', 'cpc', 'cost')
            THEN to_char(round(p_value), 'FM999,999,999,990') || '원'
        WHEN p_metric = 'roas' THEN to_char(round(p_value * 100), 'FM999,999,990') || '%'
        WHEN p_metric IN ('ctr', 'cvr') THEN to_char(p_value * 100, 'FM990.00') || '%'
        ELSE to_char(p_value, 'FM999,999,999,990.##')
    END
$$;

CREATE OR REPLACE FUNCTION mart.fmt_change(p_rate numeric)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN p_rate IS NULL THEN '-'
        WHEN p_rate >= 0 THEN '+' || round(p_rate * 100)::text || '%'
        ELSE round(p_rate * 100)::text || '%'
    END
$$;

"""Phase 2 통합 테스트: 스키마 구성, 계정 권한, 멱등 UPSERT, 제약 조건, KPI 뷰."""

import psycopg
import pytest

from conftest import connect


def scalar(conn, sql, params=None):
    return conn.execute(sql, params).fetchone()[0]


# --- 구성 -------------------------------------------------------------------

def test_schemas_and_objects_exist_and_owned_by_etl():
    with connect("admin") as conn:
        rows = conn.execute("""
            SELECT n.nspname || '.' || c.relname, pg_get_userbyid(c.relowner)
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname IN ('raw', 'core', 'mart', 'ops') AND c.relkind IN ('r', 'v')
        """).fetchall()
    objects = dict(rows)
    assert set(objects) >= {
        "ops.pipeline_runs", "raw.raw_google_ads", "core.dim_campaigns",
        "core.fact_ad_performance", "mart.mart_daily_campaign_kpi",
    }
    assert set(objects.values()) == {"marketing_etl"}


def test_n8n_metadata_is_in_separate_database():
    with connect("n8n", dbname="n8n") as conn:
        assert scalar(conn, "SELECT to_regclass('public.workflow_entity') IS NOT NULL")
    with connect("etl") as conn:  # 업무 DB에는 n8n 테이블이 없다
        assert scalar(conn, "SELECT to_regclass('public.workflow_entity')") is None


def test_database_timezone_is_kst():
    with connect("etl") as conn:
        assert scalar(conn, "SHOW timezone") == "Asia/Seoul"


# --- 권한 (최소 권한 원칙) -----------------------------------------------------

def test_reader_can_read_mart(reader):
    scalar(reader, "SELECT count(*) FROM mart.mart_daily_campaign_kpi")


@pytest.mark.parametrize("sql", [
    "SELECT * FROM core.fact_ad_performance LIMIT 1",
    "SELECT * FROM raw.raw_google_ads LIMIT 1",
    "CREATE TABLE mart.should_fail (id int)",
])
def test_reader_cannot_touch_other_layers_or_write(reader, sql):
    # 쓰기는 두 겹으로 막힌다: 역할 기본값 default_transaction_read_only(Phase 9)가 먼저, 없으면 권한 부족
    with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction)):
        reader.execute(sql)


def test_reader_cannot_write_even_in_read_write_transaction(reader):
    """세션에서 읽기 전용을 풀어도 권한이 없어 쓰지 못한다 (두 번째 방어선이 따로 동작하는지)."""
    reader.execute("SET TRANSACTION READ WRITE")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        reader.execute("CREATE TABLE mart.should_fail (id int)")


def test_reader_cannot_connect_to_n8n_database():
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        connect("reader", dbname="n8n")


# --- 멱등 적재 / 제약 / 뷰 ----------------------------------------------------

def _seed_run(conn) -> int:
    return scalar(conn, """
        INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end)
        VALUES ('test', 'google_ads', '2026-11-10', '2026-11-04', '2026-11-10') RETURNING run_id
    """)


def _seed_campaign(conn):
    conn.execute("""
        INSERT INTO core.dim_campaigns (source, account_id, campaign_id, campaign_name, channel_type,
                                        status, first_seen_date, last_seen_date)
        VALUES ('google_ads', 'T', 'C1', '테스트캠페인', 'SEARCH', 'ENABLED', '2026-11-10', '2026-11-10')
    """)


UPSERT = """
    INSERT INTO core.fact_ad_performance AS f
        (stat_date, source, account_id, campaign_id, impressions, clicks, cost, conversions,
         conversion_value, last_run_id)
    VALUES ('2026-11-10', 'google_ads', 'T', 'C1', %(imp)s, %(clk)s, %(cost)s, %(conv)s, %(val)s, %(run)s)
    ON CONFLICT (source, account_id, campaign_id, stat_date) DO UPDATE SET
        impressions = EXCLUDED.impressions, clicks = EXCLUDED.clicks, cost = EXCLUDED.cost,
        conversions = EXCLUDED.conversions, conversion_value = EXCLUDED.conversion_value,
        last_run_id = EXCLUDED.last_run_id, updated_at = now()
"""


def test_upsert_is_idempotent_and_applies_late_conversions(etl):
    run1 = _seed_run(etl)
    _seed_campaign(etl)
    etl.execute(UPSERT, dict(imp=1000, clk=50, cost=50000, conv=2, val=100000, run=run1))
    # 같은 날짜를 다시 수집: 사후에 전환이 늘어난 값으로 덮어쓴다
    run2 = _seed_run(etl)
    etl.execute(UPSERT, dict(imp=1000, clk=50, cost=50000, conv=3, val=150000, run=run2))

    rows = etl.execute("""
        SELECT conversions, last_run_id FROM core.fact_ad_performance
        WHERE account_id = 'T' AND campaign_id = 'C1'
    """).fetchall()
    assert rows == [(3, run2)]  # 1행만 존재, 최신 값과 최신 run_id


def test_clicks_cannot_exceed_impressions(etl):
    run = _seed_run(etl)
    _seed_campaign(etl)
    with pytest.raises(psycopg.errors.CheckViolation):
        etl.execute(UPSERT, dict(imp=10, clk=11, cost=1000, conv=0, val=0, run=run))


def test_kpi_view_ratios_and_zero_denominators(etl):
    run = _seed_run(etl)
    _seed_campaign(etl)
    etl.execute(UPSERT, dict(imp=0, clk=0, cost=0, conv=0, val=0, run=run))  # 실제 성과 0인 날
    row = etl.execute("""
        SELECT ctr, cpc, cpm, cvr, cpa, roas FROM mart.mart_daily_campaign_kpi
        WHERE account_id = 'T' AND campaign_id = 'C1'
    """).fetchone()
    assert row == (None,) * 6  # 0으로 나누지 않고 NULL

    etl.execute(UPSERT, dict(imp=1000, clk=50, cost=50000, conv=2, val=100000, run=run))
    ctr, cpc, cpm, cvr, cpa, roas = etl.execute("""
        SELECT ctr, cpc, cpm, cvr, cpa, roas FROM mart.mart_daily_campaign_kpi
        WHERE account_id = 'T' AND campaign_id = 'C1'
    """).fetchone()
    assert (float(ctr), float(cpc), float(cpm), float(cvr), float(cpa), float(roas)) == \
        (0.05, 1000.0, 50000.0, 0.04, 25000.0, 2.0)

"""Phase 6: KPI 마트(채널·자사몰), 수집 상태(누락 vs 0), 이상 감지 보류 테스트.

트랜잭션 안에서 적재한 뒤 검사하고 rollback한다.
"""

import pytest

from test_quality_checks import google_page, ingest, order_page

DAY = "2026-11-10"
GENERIC = "21000000002"  # S2: 11/10 광고비 급등


@pytest.fixture(scope="module")
def api():
    try:
        return {"google": google_page("2026-11-01", DAY), "orders": order_page("2026-11-09", DAY)}
    except OSError as e:
        pytest.skip(f"Mock API에 접속할 수 없습니다: {e}")


@pytest.fixture
def db(etl, api):
    for source, window, payload in (("google_ads", ("2026-11-01", DAY), api["google"]),
                                    ("store_orders", ("2026-11-09", DAY), api["orders"])):
        run_id, _ = ingest(etl, source, window, [payload])
        etl.execute("UPDATE ops.pipeline_runs SET status = 'success' WHERE run_id = %s", (run_id,))
    return etl


def one(conn, sql: str, params=()) -> dict:
    cur = conn.execute(sql, params)
    return dict(zip([c.name for c in cur.description], cur.fetchone()))


# --- 채널 KPI -----------------------------------------------------------------------
def test_channel_ratio_is_ratio_of_sums(db):
    ch = one(db, "SELECT * FROM mart.mart_daily_channel_kpi WHERE stat_date = %s AND channel = 'google_ads'", (DAY,))
    camp = one(db, """
        SELECT sum(cost) AS cost, sum(conversion_value) AS value, avg(roas) AS avg_roas, count(*) AS n
          FROM mart.mart_daily_campaign_kpi WHERE stat_date = %s AND source = 'google_ads'
    """, (DAY,))
    assert ch["campaigns"] == camp["n"]
    assert ch["roas"] == pytest.approx(camp["value"] / camp["cost"])
    assert ch["roas"] != pytest.approx(camp["avg_roas"])  # 캠페인 ROAS의 평균과는 다르다


def test_channel_keeps_media_and_store_revenue_side_by_side(db):
    rows = {r[0]: r[1:] for r in db.execute("""
        SELECT channel, cost, conversion_value, roas, store_net_revenue, store_roas
          FROM mart.mart_daily_channel_kpi WHERE stat_date = %s
    """, (DAY,))}
    cost, media_value, _, store_value, store_roas = rows["google_ads"]
    assert media_value > 0 and store_value > 0 and media_value != store_value
    assert store_roas == pytest.approx(store_value / cost)
    # 광고 데이터를 수집하지 않는 채널: 광고 지표는 NULL(0이 아님), 자사몰 매출만 있다
    assert rows["naver_ads"][:3] == (None, None, None) and rows["naver_ads"][3] > 0
    assert "total" not in rows and "all" not in rows  # 매체 매출을 합산한 '전체' 행을 만들지 않는다


# --- 자사몰 KPI ---------------------------------------------------------------------
def test_store_kpi_definitions(db):
    k = one(db, "SELECT * FROM mart.mart_daily_store_kpi WHERE stat_date = %s", (DAY,))
    assert k["orders_total"] == k["orders_cancelled"] + k["orders_refunded"] + k["orders_paid"]
    assert k["net_revenue"] == k["gross_revenue"] - k["refund_amount"]
    assert k["aov"] == pytest.approx(k["net_revenue"] / k["orders_paid"])
    assert float(k["refund_rate"]) == pytest.approx(k["orders_refunded"] / (k["orders_total"] - k["orders_cancelled"]))
    paid = db.execute("SELECT sum(order_amount) FROM core.fact_orders WHERE order_date = %s AND status = 'PAID'",
                      (DAY,)).fetchone()[0]
    assert k["net_revenue"] == paid


# --- 수집 상태: 누락 vs 실제 0 -----------------------------------------------------
def test_zero_spend_is_real_zero_not_missing(etl):
    """S5(11/15 유튜브 광고비 0원)는 성공한 수집이 보고한 0 → status ok + zero_spend_campaigns."""
    run_id, _ = ingest(etl, "google_ads", ("2026-11-12", "2026-11-18"), [google_page("2026-11-12", "2026-11-18")])
    etl.execute("UPDATE ops.pipeline_runs SET status = 'success' WHERE run_id = %s", (run_id,))
    s = one(etl, "SELECT * FROM mart.mart_pipeline_daily_status WHERE stat_date = '2026-11-15' AND source = 'google_ads'")
    assert s["status"] == "ok" and s["zero_spend_campaigns"] >= 1


def test_missing_statuses(etl):
    """실제 데이터와 겹치지 않는 먼 미래 날짜로 실행 기록만 만들어 상태 분류를 확인한다."""
    for status, d in (("failed", "2027-01-20"), ("success", "2027-01-21"), ("running", "2027-01-22")):
        etl.execute("""
            INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end, status)
            VALUES ('test', 'meta_ads', %s, %s, %s, %s)
        """, (d, d, d, status))
    got = dict(etl.execute("""
        SELECT stat_date::text, status FROM mart.mart_pipeline_daily_status
         WHERE source = 'meta_ads' AND stat_date BETWEEN '2027-01-19' AND '2027-01-22'
    """).fetchall())
    assert got == {"2027-01-19": "not_collected",  # 그 날짜를 포함한 실행이 없다
                   "2027-01-20": "failed",         # 수집 실패
                   "2027-01-21": "no_rows",        # 성공했는데 행이 없다 → 누락
                   "2027-01-22": "running"}


# --- 이상 감지 보류 -----------------------------------------------------------------
def detect(conn, d: str) -> dict:
    return one(conn, "SELECT * FROM mart.detect_anomalies(%s)", (d,))


def test_detection_holds_source_without_successful_collection(db):
    db.execute("DELETE FROM mart.mart_anomaly_alerts WHERE stat_date = %s", (DAY,))
    detect(db, DAY)
    opened = db.execute("SELECT count(*) FROM mart.mart_anomaly_alerts WHERE stat_date = %s AND source = 'google_ads' "
                        "AND campaign_id = %s AND status = 'open'", (DAY, GENERIC)).fetchone()[0]
    assert opened == 1

    # 그날 Google 수집이 모두 실패했다고 가정 (rollback됨)
    db.execute("UPDATE ops.pipeline_runs SET status = 'failed' WHERE source = 'google_ads' "
               "AND %s BETWEEN window_start AND window_end", (DAY,))
    result = detect(db, DAY)
    assert result["cleared_alerts"] == 0  # 데이터를 믿을 수 없어 '못 본 것'이지 정상이 된 것이 아니다
    evaluated_google = db.execute("""
        SELECT count(*) FROM mart.mart_pipeline_daily_status
         WHERE stat_date = %s AND source = 'google_ads' AND status = 'ok'
    """, (DAY,)).fetchone()[0]
    assert evaluated_google == 0
    still_open = db.execute("SELECT status FROM mart.mart_anomaly_alerts WHERE stat_date = %s "
                            "AND campaign_id = %s", (DAY, GENERIC)).fetchone()[0]
    assert still_open == "open"

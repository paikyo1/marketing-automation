"""mart.detect_anomalies 통합 테스트 (트랜잭션 안에서 적재·평가 후 rollback, DB에 남기지 않음).

Mock 데이터는 결정적이므로 시나리오 날짜의 결과도 매번 같다 (.env의 MOCK_DATA_SEED 기준).
"""

import json
import urllib.request

import pytest

from conftest import ENV

GENERIC, PMAX, YOUTUBE = "21000000002", "21000000003", "21000000006"  # S2, S3, S5 대상
META_ADV_SHOPPING = "120200000000003"  # S6 대상


def fetch(date_from: str, date_to: str) -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:8000/api/google-ads/campaigns?date_from={date_from}&date_to={date_to}",
        headers={"X-API-Key": ENV["MOCK_API_KEY"]})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


@pytest.fixture(scope="module")
def payload():
    try:
        return fetch("2026-09-01", "2026-11-16")
    except OSError as e:
        pytest.skip(f"mock_api에 접속할 수 없습니다: {e}")


@pytest.fixture
def db(etl, payload):
    """ETL 연결에 9/1~11/16 데이터를 적재하고 기존 알림을 비운 상태 (테스트 후 rollback)."""
    run_id = etl.execute("""
        INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end, status)
        VALUES ('test', 'google_ads', '2026-11-16', '2026-09-01', '2026-11-16', 'success') RETURNING run_id
    """).fetchone()[0]
    etl.execute("INSERT INTO raw.raw_google_ads (run_id, page_no, request_params, payload) "
                "VALUES (%s, 1, '{}', %s::jsonb)", (run_id, json.dumps(payload, ensure_ascii=False)))
    etl.execute("SELECT core.load_google_ads(%s)", (run_id,))
    etl.execute("DELETE FROM mart.mart_anomaly_alerts")
    return etl


def fetch_meta_pages(since: str, until: str, as_of: str) -> list[dict]:
    """커서 페이지네이션: paging.next가 없을 때까지 따라간다. as_of를 고정해 전환 지연 결과를 재현 가능하게."""
    url = (f"http://127.0.0.1:8000/api/meta-ads/campaigns?since={since}&until={until}"
           f"&limit=100&as_of={as_of}")
    pages = []
    while url:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {ENV['MOCK_META_ACCESS_TOKEN']}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = json.load(resp)
        pages.append(body)
        url = body["paging"].get("next")
    return pages


@pytest.fixture
def meta_db(db):
    """db에 Meta 10/01~11/16(as_of 11/20, 전환 확정 후 시점)을 더 적재한다."""
    pages = fetch_meta_pages("2026-10-01", "2026-11-16", "2026-11-20")
    run_id = db.execute("""
        INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end, status)
        VALUES ('test', 'meta_ads', '2026-11-16', '2026-10-01', '2026-11-16', 'success') RETURNING run_id
    """).fetchone()[0]
    for no, page in enumerate(pages, 1):
        db.execute("INSERT INTO raw.raw_meta_ads (run_id, page_no, request_params, payload) "
                   "VALUES (%s, %s, '{}', %s::jsonb)", (run_id, no, json.dumps(page, ensure_ascii=False)))
    db.execute("SELECT core.load_meta_ads(%s)", (run_id,))
    return db


def detect(conn, d: str) -> dict:
    row = conn.execute("SELECT * FROM mart.detect_anomalies(%s)", (d,)).fetchone()
    return dict(zip(("evaluated", "open", "new", "cleared"), row))


def open_alerts(conn, d: str) -> dict[str, set[str]]:
    rows = conn.execute("SELECT campaign_id, metric FROM mart.mart_anomaly_alerts "
                        "WHERE stat_date = %s AND status = 'open'", (d,)).fetchall()
    out: dict[str, set[str]] = {}
    for cid, metric in rows:
        out.setdefault(cid, set()).add(metric)
    return out


def test_s2_bid_spike_detects_spend(db):
    detect(db, "2026-11-10")
    alerts = open_alerts(db, "2026-11-10")
    assert alerts == {GENERIC: {"spend"}}  # 시나리오 날짜에 해당 캠페인 하나만
    text, change = db.execute("""
        SELECT summary_text, change_rate FROM mart.mart_anomaly_alerts
         WHERE stat_date = '2026-11-10' AND campaign_id = %s AND metric = 'spend'
    """, (GENERIC,)).fetchone()
    assert 0.8 <= change <= 1.0
    assert text.startswith("일반키워드_검색 캠페인의 광고비가 직전 7일 일평균 대비 90% 증가했습니다")


def test_s3_cvr_drop_is_significant(db):
    detect(db, "2026-10-14")
    alerts = open_alerts(db, "2026-10-14")
    assert {"cvr", "cpa", "roas"} <= alerts[PMAX]
    sig = db.execute("""
        SELECT context->'significance' FROM mart.mart_anomaly_alerts
         WHERE stat_date = '2026-10-14' AND campaign_id = %s AND metric = 'cvr'
    """, (PMAX,)).fetchone()[0]
    assert sig["observed"] < sig["expected"] and sig["z"] <= -3


def test_s6_meta_pixel_drop_detected_with_same_rules(meta_db):
    # 매체가 달라도 core에서 표준화했으므로 같은 규칙·같은 함수로 탐지된다
    detect(meta_db, "2026-11-05")
    alerts = open_alerts(meta_db, "2026-11-05")
    assert {"cvr", "cpa", "roas"} <= alerts[META_ADV_SHOPPING]
    meta_hits = {cid for cid in alerts if cid.startswith("1202")}
    assert meta_hits == {META_ADV_SHOPPING}  # 다른 Meta 캠페인은 오탐 없음


def test_s5_zero_spend_is_not_an_anomaly_alert(db):
    # 광고비 0원(S5)은 guard(min_current_cost)에서 걸러진다. 누락·중단은 이상 감지가 아니라 운영 점검 대상
    detect(db, "2026-11-15")
    assert YOUTUBE not in open_alerts(db, "2026-11-15")


def test_not_enough_baseline_days_skips(db):
    result = detect(db, "2026-09-04")  # 기준 기간 3일뿐 (min_baseline_days 5)
    assert result["evaluated"] > 0 and result["open"] == 0


def test_rerun_is_idempotent(db):
    first = detect(db, "2026-10-14")
    second = detect(db, "2026-10-14")
    assert first["new"] == first["open"] > 0
    assert second == {**first, "new": 0}
    dup = db.execute("""
        SELECT count(*) - count(DISTINCT (campaign_id, metric)) FROM mart.mart_anomaly_alerts
         WHERE stat_date = '2026-10-14'
    """).fetchone()[0]
    assert dup == 0


def test_alert_is_cleared_when_rule_no_longer_matches(db):
    detect(db, "2026-11-10")
    db.execute("UPDATE ops.anomaly_rules SET threshold = 5 WHERE metric = 'spend'")  # rollback됨
    result = detect(db, "2026-11-10")
    assert result["cleared"] == 1 and result["open"] == 0
    status = db.execute("SELECT status FROM mart.mart_anomaly_alerts WHERE stat_date = '2026-11-10'"
                        " AND campaign_id = %s AND metric = 'spend'", (GENERIC,)).fetchone()[0]
    assert status == "cleared"

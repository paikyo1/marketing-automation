"""core.load_google_ads 함수 테스트.

실행 중인 Mock API에서 실제 응답을 받아 raw에 넣고 함수를 호출한다.
각 테스트는 트랜잭션 안에서 실행 후 rollback하므로 DB에 흔적을 남기지 않는다.
"""

import json
import urllib.request
from decimal import Decimal

import pytest

from conftest import ENV

WINDOW = {"date_from": "2026-11-04", "date_to": "2026-11-10"}


def fetch_google_ads(params: dict) -> dict:
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    req = urllib.request.Request(f"http://127.0.0.1:8000/api/google-ads/campaigns?{qs}",
                                 headers={"X-API-Key": ENV["MOCK_API_KEY"]})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


@pytest.fixture(scope="module")
def payload():
    try:
        return fetch_google_ads(WINDOW)
    except OSError as e:
        pytest.skip(f"Mock API에 접속할 수 없습니다: {e}")


def new_run(conn) -> int:
    return conn.execute("""
        INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end)
        VALUES ('test', 'google_ads', %s, %s, %s) RETURNING run_id
    """, (WINDOW["date_to"], WINDOW["date_from"], WINDOW["date_to"])).fetchone()[0]


def load_raw(conn, run_id: int, payload: dict, page_no: int = 1):
    conn.execute("""
        INSERT INTO raw.raw_google_ads (run_id, page_no, request_params, payload)
        VALUES (%s, %s, %s::jsonb, %s::jsonb)
    """, (run_id, page_no, json.dumps(WINDOW), json.dumps(payload, ensure_ascii=False)))


def call_load(conn, run_id: int):
    return conn.execute("SELECT * FROM core.load_google_ads(%s)", (run_id,)).fetchone()


def fact_rows(conn):
    return conn.execute("""
        SELECT stat_date, campaign_id, impressions, clicks, cost, conversions, conversion_value, last_run_id
        FROM core.fact_ad_performance
        WHERE source = 'google_ads' AND stat_date BETWEEN %s AND %s
        ORDER BY stat_date, campaign_id
    """, (WINDOW["date_from"], WINDOW["date_to"])).fetchall()


def test_load_counts_match_payload(etl, payload):
    run = new_run(etl)
    load_raw(etl, run, payload)
    n = len(payload["results"])
    rows_in_payload, facts, _, quarantined = call_load(etl, run)
    assert quarantined == 0
    assert rows_in_payload == facts == n
    assert len(fact_rows(etl)) == n


def test_values_are_standardized(etl, payload):
    run = new_run(etl)
    load_raw(etl, run, payload)
    call_load(etl, run)

    src = payload["results"][0]
    row = etl.execute("""
        SELECT impressions, clicks, cost, conversions, conversion_value
        FROM core.fact_ad_performance
        WHERE source = 'google_ads' AND account_id = %s AND campaign_id = %s AND stat_date = %s
    """, (src["customer"]["id"], src["campaign"]["id"], src["segments"]["date"])).fetchone()
    m = src["metrics"]
    assert row == (
        int(m["impressions"]),
        int(m["clicks"]),
        Decimal(m["costMicros"]) / 1_000_000,          # micros → 원
        Decimal(str(m["conversions"])),
        Decimal(str(m["conversionsValue"])),
    )


def test_total_cost_reconciles_with_source(etl, payload):
    run = new_run(etl)
    load_raw(etl, run, payload)
    call_load(etl, run)
    expected = sum(Decimal(r["metrics"]["costMicros"]) for r in payload["results"]) / 1_000_000
    loaded = etl.execute("""
        SELECT sum(cost) FROM core.fact_ad_performance
        WHERE source = 'google_ads' AND stat_date BETWEEN %s AND %s
    """, (WINDOW["date_from"], WINDOW["date_to"])).fetchone()[0]
    assert loaded == expected


def test_rerun_same_window_is_idempotent(etl, payload):
    run1 = new_run(etl)
    load_raw(etl, run1, payload)
    call_load(etl, run1)
    first = fact_rows(etl)

    run2 = new_run(etl)  # 같은 구간을 다시 수집
    load_raw(etl, run2, payload)
    call_load(etl, run2)
    second = fact_rows(etl)

    assert len(second) == len(first)                         # 행이 늘지 않는다
    assert [r[:7] for r in second] == [r[:7] for r in first]  # 값은 같다
    assert {r[7] for r in second} == {run2}                  # 마지막 실행으로 갱신


def test_duplicate_rows_within_one_run_are_collapsed(etl, payload):
    run = new_run(etl)
    load_raw(etl, run, payload, page_no=1)
    load_raw(etl, run, payload, page_no=2)  # 같은 행이 두 페이지에 겹쳐 들어온 상황
    rows_in_payload, facts, _, quarantined = call_load(etl, run)
    assert quarantined == 0
    assert rows_in_payload == 2 * len(payload["results"])
    assert facts == len(payload["results"])


def test_campaign_name_lives_in_dim(etl, payload):
    run = new_run(etl)
    load_raw(etl, run, payload)
    call_load(etl, run)
    names = dict(etl.execute("""
        SELECT campaign_id, campaign_name FROM core.dim_campaigns WHERE source = 'google_ads'
    """).fetchall())
    assert names["21000000001"] == "브랜드_검색"

"""core.load_meta_ads / core.load_store_orders 함수 테스트 (트랜잭션 안에서 실행 후 rollback).

실행 중인 Mock API에서 '여러 페이지'로 나눠 받은 응답을 raw에 페이지별로 넣고 함수를 호출한다.
"""

import json
import urllib.parse
import urllib.request
from decimal import Decimal

import pytest

from conftest import ENV

MOCK = "http://127.0.0.1:8000"
WEEK = ("2026-11-04", "2026-11-10")


def get(path: str, params: dict, headers: dict) -> dict:
    req = urllib.request.Request(f"{MOCK}{path}?{urllib.parse.urlencode(params)}", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def meta_pages(**extra) -> list[dict]:
    headers = {"Authorization": f"Bearer {ENV['MOCK_META_ACCESS_TOKEN']}"}
    params = {"since": WEEK[0], "until": WEEK[1], "limit": 10, **extra}
    pages = [get("/api/meta-ads/campaigns", params, headers)]
    while "next" in pages[-1].get("paging", {}):
        params["after"] = pages[-1]["paging"]["cursors"]["after"]
        pages.append(get("/api/meta-ads/campaigns", params, headers))
    return pages


def order_pages(as_of: str | None = None) -> list[dict]:
    params = {"date_from": WEEK[0], "date_to": WEEK[1], "page_size": 200, **({"as_of": as_of} if as_of else {})}
    first = get("/api/store/orders", params, {"X-API-Key": ENV["MOCK_API_KEY"]})
    return [first] + [get("/api/store/orders", {**params, "page": p}, {"X-API-Key": ENV["MOCK_API_KEY"]})
                      for p in range(2, first["pagination"]["total_pages"] + 1)]


@pytest.fixture(scope="module")
def pages():
    try:
        return {"meta": meta_pages(), "orders": order_pages(), "orders_early": order_pages("2026-11-11")}
    except OSError as e:
        pytest.skip(f"Mock API에 접속할 수 없습니다: {e}")


def load(conn, source: str, payloads: list[dict]) -> tuple:
    run_id = conn.execute("""
        INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end)
        VALUES ('test', %s, %s, %s, %s) RETURNING run_id
    """, (source, WEEK[1], WEEK[0], WEEK[1])).fetchone()[0]
    for no, p in enumerate(payloads, 1):
        conn.execute(f"INSERT INTO raw.raw_{source} (run_id, page_no, request_params, payload) "
                     "VALUES (%s, %s, '{}', %s::jsonb)", (run_id, no, json.dumps(p, ensure_ascii=False)))
    return run_id, conn.execute(f"SELECT * FROM core.load_{source}(%s)", (run_id,)).fetchone()


# --- Meta ---------------------------------------------------------------------
def test_meta_all_pages_loaded(etl, pages):
    assert len(pages["meta"]) == 3
    _, (rows, facts, camps, quarantined) = load(etl, "meta_ads", pages["meta"])
    assert (rows, facts, camps, quarantined) == (28, 28, 4, 0)


def test_meta_standardization(etl, pages):
    load(etl, "meta_ads", pages["meta"])
    src = pages["meta"][0]["data"][0]
    purchase = next(a for a in src["actions"] if a["action_type"] == "purchase")
    row = etl.execute("""
        SELECT account_id, cost, conversions FROM core.fact_ad_performance
         WHERE source = 'meta_ads' AND campaign_id = %s AND stat_date = %s
    """, (src["campaign_id"], src["date_start"])).fetchone()
    assert row[0] == "9876543210"  # act_ 접두사 제거
    assert row[1] == Decimal(src["spend"])
    assert row[2] == Decimal(purchase["value"])  # purchase만. 픽셀 purchase와 더하지 않는다
    channel = etl.execute("SELECT channel_type FROM core.dim_campaigns WHERE source = 'meta_ads' "
                          "AND campaign_id = %s", (src["campaign_id"],)).fetchone()[0]
    assert channel == "OUTCOME_SALES"


def test_meta_missing_actions_is_zero(etl):
    page = {"data": [{"account_id": "act_9876543210", "campaign_id": "120200000000004",
                      "campaign_name": "브랜드_도달", "objective": "OUTCOME_AWARENESS",
                      "date_start": "2026-11-04", "date_stop": "2026-11-04",
                      "impressions": "100", "clicks": "0", "spend": "300"}]}
    load(etl, "meta_ads", [page])
    conv, value = etl.execute("""
        SELECT conversions, conversion_value FROM core.fact_ad_performance
         WHERE source = 'meta_ads' AND campaign_id = '120200000000004' AND stat_date = '2026-11-04'
    """).fetchone()
    assert conv == 0 and value == 0


# --- 자사몰 ----------------------------------------------------------------------
def test_orders_all_pages_loaded(etl, pages):
    total = pages["orders"][0]["pagination"]["total_count"]
    _, (rows, upserted, dup, _) = load(etl, "store_orders", pages["orders"])
    assert rows == upserted == total and dup == 0


def test_orders_duplicate_across_pages_kept_once(etl, pages):
    first = pages["orders"][0]
    overlapped = {**first, "orders": first["orders"][-5:]}  # 페이지 경계에서 5건이 다시 온 상황
    _, (rows, upserted, dup, _) = load(etl, "store_orders", [first, overlapped])
    assert dup == 5 and upserted == len(first["orders"])


def test_utm_normalization(etl, pages):
    load(etl, "store_orders", pages["orders"])
    groups = dict(etl.execute("""
        SELECT utm_source_raw, array_agg(DISTINCT channel_group) FROM core.fact_orders
         WHERE order_date BETWEEN %s AND %s AND utm_medium_raw IN ('cpc', 'CPC', 'paid_social')
         GROUP BY 1
    """, WEEK).fetchall())
    assert groups["Google"] == groups["google"] == ["google_ads"]
    assert groups["fb"] == groups["facebook"] == ["meta_ads"]
    no_utm = etl.execute("SELECT count(*) FROM core.fact_orders WHERE order_date BETWEEN %s AND %s "
                         "AND utm_source_raw IS NULL AND channel_group <> 'no_utm'", WEEK).fetchone()[0]
    assert no_utm == 0
    assert etl.execute("SELECT core.channel_group(' GOOGLE ', 'CPC')").fetchone()[0] == "google_ads"


def test_refund_updates_on_recollection(etl, pages):
    load(etl, "store_orders", pages["orders_early"])  # 11/11에 받은 응답: 대부분 환불 전
    early = etl.execute("SELECT count(*) FILTER (WHERE status = 'REFUNDED') FROM core.fact_orders "
                        "WHERE order_date BETWEEN %s AND %s", WEEK).fetchone()[0]
    run_id, _ = load(etl, "store_orders", pages["orders"])  # 오늘 다시 받은 응답
    late, total, last = etl.execute("""
        SELECT count(*) FILTER (WHERE status = 'REFUNDED'), count(*), max(last_run_id)
          FROM core.fact_orders WHERE order_date BETWEEN %s AND %s
    """, WEEK).fetchone()
    assert late > early
    assert total == pages["orders"][0]["pagination"]["total_count"]  # 주문 수는 그대로 (중복 없음)
    assert last == run_id

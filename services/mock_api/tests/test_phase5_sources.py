"""Phase 5: Meta형·자사몰 API, 전환 지연(as_of), 장애 주입."""

from datetime import date

from app.data_generator.generator import generate_google_ads, generate_meta_ads
from tests.conftest import TEST_KEY

META = "/api/meta-ads/campaigns"
ORDERS = "/api/store/orders"
WEEK = {"since": "2026-11-04", "until": "2026-11-10"}


def walk_meta(client, headers, **params):
    """paging.next를 따라 끝까지 받는다 (n8n의 'Response Contains Next URL'과 같은 동작)."""
    url, pages = META, []
    query = {**WEEK, **params}
    while url:
        r = client.get(url, params=query, headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        pages.append(body)
        url, query = body.get("paging", {}).get("next"), None
    return pages


# --- Meta형 -----------------------------------------------------------------
def test_meta_requires_bearer(client, auth):
    r = client.get(META, params=WEEK, headers=auth)  # X-API-Key로는 안 된다
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Bearer")
    r = client.get(META, params=WEEK, headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401 and "invalid_token" in r.headers["WWW-Authenticate"]


def test_meta_cursor_pages_cover_all_rows_once(client, meta_auth):
    pages = walk_meta(client, meta_auth, limit=10)
    rows = [row for p in pages for row in p["data"]]
    assert [len(p["data"]) for p in pages] == [10, 10, 8]  # 7일 × 4캠페인 = 28행
    assert len({(r["campaign_id"], r["date_start"]) for r in rows}) == 28
    assert "next" not in pages[-1]["paging"]


def test_meta_row_shape(client, meta_auth):
    row = client.get(META, params=WEEK, headers=meta_auth).json()["data"][0]
    assert row["account_id"].startswith("act_")
    assert all(isinstance(row[k], str) for k in ("impressions", "clicks", "spend"))
    types = [a["action_type"] for a in row["actions"]]
    # 같은 구매가 두 이름으로 들어 있다 → 표준화에서 하나만 골라야 한다
    assert "purchase" in types and "offsite_conversion.fb_pixel_purchase" in types


def test_meta_cursor_from_other_query_is_rejected(client, meta_auth):
    after = client.get(META, params={**WEEK, "limit": 5}, headers=meta_auth).json()["paging"]["cursors"]["after"]
    r = client.get(META, params={"since": "2026-11-01", "until": "2026-11-10", "after": after},
                   headers=meta_auth)
    assert r.status_code == 400 and r.json()["error"]["details"][0]["field"] == "after"
    r = client.get(META, params={**WEEK, "after": "garbage"}, headers=meta_auth)
    assert r.status_code == 400


def test_meta_scenario_s6_pixel_drop():
    d = date(2026, 11, 5)
    rows = {(m.campaign.id, m.date): m for m in generate_meta_ads(date(2026, 10, 29), d, 42)}
    base = [m for (cid, day), m in rows.items() if cid == "120200000000003" and day < d]
    base_cvr = sum(m.conversions for m in base) / sum(m.clicks for m in base)
    s6 = rows[("120200000000003", d)]
    assert s6.conversions / s6.clicks < base_cvr * 0.5


# --- 자사몰 -------------------------------------------------------------------
def test_orders_offset_pages_are_complete(client, auth):
    first = client.get(ORDERS, params={"date_from": "2026-11-04", "date_to": "2026-11-10",
                                       "page_size": 200}, headers=auth).json()
    total, pages = first["pagination"]["total_count"], first["pagination"]["total_pages"]
    ids = []
    for page in range(1, pages + 1):
        body = client.get(ORDERS, params={"date_from": "2026-11-04", "date_to": "2026-11-10",
                                          "page_size": 200, "page": page}, headers=auth).json()
        ids += [o["order_id"] for o in body["orders"]]
    assert len(ids) == len(set(ids)) == total
    over = client.get(ORDERS, params={"date_from": "2026-11-04", "date_to": "2026-11-10",
                                      "page_size": 200, "page": pages + 1}, headers=auth).json()
    assert over["orders"] == []


def test_orders_have_messy_utm(client, auth):
    body = client.get(ORDERS, params={"date_from": "2026-11-01", "date_to": "2026-11-10",
                                      "page_size": 500}, headers=auth).json()
    sources = {o["utm"]["source"] for o in body["orders"]}
    assert {"google", "Google"} <= sources and {"facebook", "fb"} <= sources and None in sources


def test_refund_appears_later_with_as_of(client, auth):
    params = {"date_from": "2026-11-10", "date_to": "2026-11-10", "page_size": 500}
    early = client.get(ORDERS, params={**params, "as_of": "2026-11-11"}, headers=auth).json()["orders"]
    late = client.get(ORDERS, params={**params, "as_of": "2026-11-25"}, headers=auth).json()["orders"]
    assert [o["order_id"] for o in early] == [o["order_id"] for o in late]  # 같은 주문
    count = lambda rows: sum(o["status"] == "REFUNDED" for o in rows)  # noqa: E731
    assert count(early) == 0 < count(late)


# --- 전환 지연 -----------------------------------------------------------------
def test_conversion_lag_is_monotonic_and_matures():
    d = date(2026, 11, 10)
    totals = [sum(m.conversions for m in generate_google_ads(d, d, 42, as_of=date(2026, 11, 10 + k)))
              for k in range(1, 8)]
    assert totals == sorted(totals) and totals[0] < totals[-1]
    assert totals[-1] == sum(m.conversions for m in generate_google_ads(d, d, 42))  # 5일 뒤부터 확정
    # 광고비·클릭은 지연이 없다
    assert ([m.cost_krw for m in generate_google_ads(d, d, 42, as_of=date(2026, 11, 11))]
            == [m.cost_krw for m in generate_google_ads(d, d, 42)])


def test_as_of_limits_range(client, auth):
    r = client.get("/api/google-ads/campaigns", params={"date_from": "2026-11-01", "date_to": "2026-11-10",
                                                        "as_of": "2026-11-10"}, headers=auth)
    assert r.status_code == 400  # as_of의 '어제'(11/9)까지만 조회 가능
    r = client.get("/api/google-ads/campaigns", params={"date_from": "2026-11-01", "date_to": "2026-11-01",
                                                        "as_of": "2026-12-31"}, headers=auth)
    assert r.status_code == 400  # 미래 시점


# --- 장애 주입 -----------------------------------------------------------------
def test_fault_429_with_retry_after_then_recovers(client, meta_auth):
    client.post("/mock/faults", json={"target": "meta_ads", "status": 429, "count": 2, "retry_after": 3})
    codes = [client.get(META, params=WEEK, headers=meta_auth) for _ in range(3)]
    assert [r.status_code for r in codes] == [429, 429, 200]
    assert codes[0].headers["Retry-After"] == "3"
    assert codes[0].json()["error"]["code"] == "RESOURCE_EXHAUSTED"
    assert client.get("/mock/faults").json()["meta_ads"]["triggered"] == 2


def test_fault_skip_fails_middle_page_and_only_target(client, auth, meta_auth):
    client.post("/mock/faults", json={"target": "store_orders", "status": 500, "count": 1, "skip": 1})
    params = {"date_from": "2026-11-10", "date_to": "2026-11-10"}
    assert client.get(ORDERS, params={**params, "page": 1}, headers=auth).status_code == 200
    assert client.get(META, params=WEEK, headers=meta_auth).status_code == 200  # 다른 대상은 영향 없음
    assert client.get(ORDERS, params={**params, "page": 2}, headers=auth).status_code == 500
    assert client.get(ORDERS, params={**params, "page": 2}, headers=auth).status_code == 200


def test_fault_is_not_applied_before_auth(client):
    client.post("/mock/faults", json={"target": "google_ads", "status": 500, "count": 5})
    r = client.get("/api/google-ads/campaigns", params={"date_from": "2026-11-01", "date_to": "2026-11-01"},
                   headers={"X-API-Key": TEST_KEY + "x"})
    assert r.status_code == 401
    assert client.get("/mock/faults").json()["google_ads"]["triggered"] == 0

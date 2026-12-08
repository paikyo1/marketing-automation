"""HTTP 계층 테스트: 인증, 파라미터 검증, 오류 형식, 응답 구조."""

import pytest

from app.config import get_settings
from app.main import app

URL = "/api/google-ads/campaigns"
WEEK = {"date_from": "2026-11-01", "date_to": "2026-11-07"}


def assert_error(resp, status, code):
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]


# --- health ---------------------------------------------------------------

def test_health_needs_no_auth(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok", "service": "mock_api", "today_kst": "2026-12-08",
        "data_available_from": "2026-09-01", "data_available_to": "2026-12-07",
    }


# --- 인증 -----------------------------------------------------------------

def test_missing_api_key_is_401(client):
    assert_error(client.get(URL, params=WEEK), 401, "UNAUTHENTICATED")


def test_wrong_api_key_is_401(client):
    assert_error(client.get(URL, params=WEEK, headers={"X-API-Key": "wrong"}), 401, "UNAUTHENTICATED")


def test_api_key_in_query_string_is_not_accepted(client):
    params = {**WEEK, "api_key": "test-key"}
    assert_error(client.get(URL, params=params), 401, "UNAUTHENTICATED")


def test_auth_is_checked_before_parameters(client):
    # 인증되지 않은 호출자에게 파라미터 오류 내용을 알려 주지 않는다
    assert_error(client.get(URL, params={"date_from": "bad"}), 401, "UNAUTHENTICATED")


def test_other_customer_is_403(client, auth):
    params = {**WEEK, "customer_id": "9999999999"}
    assert_error(client.get(URL, params=params, headers=auth), 403, "PERMISSION_DENIED")


def test_server_refuses_to_start_without_api_key(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.delenv("MOCK_API_KEY", raising=False)
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="MOCK_API_KEY"):
        with TestClient(app):
            pass
    get_settings.cache_clear()


# --- 파라미터 검증 ----------------------------------------------------------

@pytest.mark.parametrize("params, field", [
    ({"date_to": "2026-11-07"}, "date_from"),                          # 필수 파라미터 누락
    ({"date_from": "2026/11/01", "date_to": "2026-11-07"}, "date_from"),  # 형식 오류
    ({"date_from": "2026-11-07", "date_to": "2026-11-01"}, "date_from"),  # 순서 역전
    ({"date_from": "2026-12-01", "date_to": "2026-12-08"}, "date_to"),    # 오늘(미확정) 포함
    ({"date_from": "2026-08-01", "date_to": "2026-11-30"}, "date_to"),    # 92일 초과
    ({**WEEK, "customer_id": "123"}, "customer_id"),                      # 계정 ID 형식 오류
])
def test_invalid_parameters_are_400(client, auth, params, field):
    err = assert_error(client.get(URL, params=params, headers=auth), 400, "INVALID_ARGUMENT")
    assert field in [d["field"] for d in err["details"]]


def test_unknown_path_uses_same_error_format(client, auth):
    assert_error(client.get("/api/unknown", headers=auth), 404, "NOT_FOUND")


# --- 정상 응답 --------------------------------------------------------------

def test_google_ads_response_shape(client, auth):
    resp = client.get(URL, params=WEEK, headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert int(body["totalResultsCount"]) == len(body["results"]) > 0

    row = body["results"][0]
    assert set(row) == {"customer", "campaign", "segments", "metrics"}
    assert row["customer"]["id"] == "1234567890"
    m = row["metrics"]
    # int64는 문자열, conversions·conversionsValue는 숫자 (표준화 단계에서 처리해야 할 차이)
    assert all(isinstance(m[k], str) for k in ("impressions", "clicks", "costMicros"))
    assert isinstance(m["conversions"], float) and isinstance(m["conversionsValue"], float)
    assert int(m["costMicros"]) % 1_000_000 == 0


def test_same_request_returns_same_data(client, auth):
    a = client.get(URL, params=WEEK, headers=auth).json()
    b = client.get(URL, params=WEEK, headers=auth).json()
    assert a == b


def test_split_ranges_equal_full_range(client, auth):
    full = client.get(URL, params=WEEK, headers=auth).json()["results"]
    first = client.get(URL, params={"date_from": "2026-11-01", "date_to": "2026-11-03"}, headers=auth).json()["results"]
    second = client.get(URL, params={"date_from": "2026-11-04", "date_to": "2026-11-07"}, headers=auth).json()["results"]
    assert full == first + second


def test_ended_campaign_status_is_paused(client, auth):
    params = {"date_from": "2026-11-20", "date_to": "2026-11-20"}
    rows = client.get(URL, params=params, headers=auth).json()["results"]
    promo = [r for r in rows if r["campaign"]["id"] == "21000000008"]
    assert promo and promo[0]["campaign"]["status"] == "PAUSED"


def test_scenarios_endpoint(client):
    body = client.get("/mock/scenarios").json()
    ids = {s["id"] for s in body["google_ads"]}
    assert {"S2_generic_bid_spike", "S3_pmax_cvr_drop", "S5_youtube_paused_day"} <= ids


def test_openapi_has_api_key_security(client):
    spec = client.get("/openapi.json").json()
    assert "APIKeyHeader" in spec["components"]["securitySchemes"]

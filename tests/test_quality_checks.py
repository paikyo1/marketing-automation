"""Phase 6: 격리(core.quarantine_*)와 정합성 검증(ops.run_quality_checks) 테스트.

트랜잭션 안에서 적재·검사 후 rollback한다. 실제 Mock 응답(S7 결함 포함)과, 일부러 망가뜨린 응답을 함께 쓴다.
"""

import copy
import json
import urllib.parse
import urllib.request

import pytest

from conftest import ENV

MOCK = "http://127.0.0.1:8000"
S7_KEY = "120200000000004|2026-11-12"


def get(path: str, params: dict, headers: dict) -> dict:
    req = urllib.request.Request(f"{MOCK}{path}?{urllib.parse.urlencode(params)}", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def meta_pages(since: str, until: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {ENV['MOCK_META_ACCESS_TOKEN']}"}
    params = {"since": since, "until": until, "limit": 10, "as_of": "2026-11-20"}
    pages = [get("/api/meta-ads/campaigns", params, headers)]
    while "next" in pages[-1].get("paging", {}):
        pages.append(get("/api/meta-ads/campaigns", {**params, "after": pages[-1]["paging"]["cursors"]["after"]},
                         headers))
    return pages


def google_page(date_from: str, date_to: str) -> dict:
    return get("/api/google-ads/campaigns", {"date_from": date_from, "date_to": date_to, "as_of": "2026-11-20"},
               {"X-API-Key": ENV["MOCK_API_KEY"]})


def order_page(date_from: str, date_to: str) -> dict:
    return get("/api/store/orders", {"date_from": date_from, "date_to": date_to, "page_size": 500,
                                     "as_of": "2026-11-20"}, {"X-API-Key": ENV["MOCK_API_KEY"]})


@pytest.fixture(scope="module")
def api():
    try:
        return {
            "meta_s7": meta_pages("2026-11-08", "2026-11-14"),
            "google": google_page("2026-11-04", "2026-11-10"),
            "google_early": google_page("2026-08-29", "2026-09-04"),
            "orders": order_page("2026-11-09", "2026-11-10"),
        }
    except OSError as e:
        pytest.skip(f"Mock API에 접속할 수 없습니다: {e}")


def ingest(conn, source: str, window: tuple[str, str], payloads: list[dict]) -> tuple[int, tuple]:
    """n8n WF1과 같은 순서: 실행 기록 → raw 페이지 적재 → core 표준화. (run_id, 적재 함수 결과)"""
    run_id = conn.execute("""
        INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end)
        VALUES ('test', %s, %s, %s, %s) RETURNING run_id
    """, (source, window[1], window[0], window[1])).fetchone()[0]
    for no, p in enumerate(payloads, 1):
        conn.execute(f"INSERT INTO raw.raw_{source} (run_id, page_no, request_params, payload) "
                     "VALUES (%s, %s, '{}', %s::jsonb)", (run_id, no, json.dumps(p, ensure_ascii=False)))
    fn = {"google_ads": "load_google_ads", "meta_ads": "load_meta_ads", "store_orders": "load_store_orders"}[source]
    return run_id, conn.execute(f"SELECT * FROM core.{fn}(%s)", (run_id,)).fetchone()


def checks(conn, run_id: int) -> dict[str, dict]:
    cur = conn.execute("SELECT * FROM ops.run_quality_checks(%s)", (run_id,))
    cols = [c.name for c in cur.description]
    return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def failed(result: dict[str, dict]) -> set[str]:
    return {name for name, c in result.items() if not c["passed"]}


def dq_status(conn, run_id: int) -> tuple:
    return conn.execute("SELECT dq_status, rows_quarantined FROM ops.pipeline_runs WHERE run_id = %s",
                        (run_id,)).fetchone()


# --- 격리 --------------------------------------------------------------------------
def test_s7_row_is_quarantined_and_rest_loaded(etl, api):
    run_id, (rows, facts, _, quarantined) = ingest(etl, "meta_ads", ("2026-11-08", "2026-11-14"), api["meta_s7"])
    assert (rows, facts, quarantined) == (28, 27, 1)
    rule, detail = etl.execute("SELECT rule, detail FROM ops.quarantine_records WHERE run_id = %s AND record_key = %s",
                               (run_id, S7_KEY)).fetchone()
    assert rule == "clicks_gt_impressions" and detail.startswith("클릭 ")
    in_core = etl.execute("SELECT count(*) FROM core.fact_ad_performance WHERE last_run_id = %s "
                          "AND campaign_id = '120200000000004' AND stat_date = '2026-11-12'", (run_id,)).fetchone()[0]
    assert in_core == 0


def test_s7_checks_warn_not_fail(etl, api):
    run_id, _ = ingest(etl, "meta_ads", ("2026-11-08", "2026-11-14"), api["meta_s7"])
    result = checks(etl, run_id)
    # 대사는 '적재 + 격리 = 원본'으로 맞는다 → error 없음. 격리 행과, 그 결과 생긴 캠페인 공백(11/12)은 경고
    assert failed(result) == {"quarantined_rows", "campaign_date_gaps"}
    assert result["campaign_date_gaps"]["details"] == [S7_KEY]
    assert result["row_count_reconciliation"]["details"] == {"raw_keys": 28, "loaded": 27, "quarantined": 1}
    assert dq_status(etl, run_id) == ("warn", 1)


def test_reload_same_run_is_idempotent(etl, api):
    run_id, _ = ingest(etl, "meta_ads", ("2026-11-08", "2026-11-14"), api["meta_s7"])
    first = checks(etl, run_id)
    again = etl.execute("SELECT * FROM core.load_meta_ads(%s)", (run_id,)).fetchone()
    assert again[1:] == (27, 4, 1)
    assert checks(etl, run_id).keys() == first.keys()
    counts = etl.execute("""
        SELECT (SELECT count(*) FROM ops.quarantine_records WHERE run_id = %(r)s),
               (SELECT count(*) FROM ops.data_quality_results WHERE run_id = %(r)s)
    """, {"r": run_id}).fetchone()
    assert counts == (1, len(first))  # 격리·검사 결과 모두 중복 없음


def test_broken_google_rows_are_quarantined_by_rule(etl, api):
    payload = copy.deepcopy(api["google"])
    rows = payload["results"]
    mid = [r for r in rows if r["segments"]["date"] == "2026-11-07"]      # 구간 한가운데 날짜
    mid[0]["metrics"]["costMicros"] = "-1000000"                           # 음수 광고비
    mid[1]["metrics"]["clicks"] = str(int(mid[1]["metrics"]["impressions"]) + 1)  # 클릭 > 노출
    rows.append(copy.deepcopy(mid[2]))                                     # 같은 키 중복 (페이지 경계 중복 가정)
    run_id, (n, facts, _, quarantined) = ingest(etl, "google_ads", ("2026-11-04", "2026-11-10"), [payload])
    assert (n, facts, quarantined) == (50, 47, 2)
    rules = dict(etl.execute("SELECT rule, count(*) FROM ops.quarantine_records WHERE run_id = %s GROUP BY 1",
                             (run_id,)).fetchall())
    assert rules == {"negative_value": 1, "clicks_gt_impressions": 1}
    result = checks(etl, run_id)
    assert {"quarantined_rows", "payload_duplicate_keys"} <= failed(result)
    # 격리된 키에 core의 예전 값이 남아 있으면(이전 실행이 적재) 공백이 아니고, 없으면 공백 경고가 추가된다.
    # 어느 쪽이든 error는 없다: 적재 + 격리 = 원본 고유 키
    assert not {n for n in failed(result) if result[n]["severity"] == "error"}
    assert dq_status(etl, run_id) == ("warn", 2)


def test_broken_orders_are_quarantined_by_rule(etl, api):
    payload = copy.deepcopy(api["orders"])
    orders = payload["orders"]
    orders[0]["order_amount"] += 1000      # 단가 × 수량 - 할인과 불일치
    orders[1]["status"] = "SHIPPED"        # 모르는 상태
    run_id, (n, upserted, dup, quarantined) = ingest(etl, "store_orders", ("2026-11-09", "2026-11-10"), [payload])
    assert (upserted, dup, quarantined) == (n - 2, 0, 2)
    rules = {r for (r,) in etl.execute("SELECT rule FROM ops.quarantine_records WHERE run_id = %s", (run_id,))}
    assert rules == {"amount_mismatch", "invalid_status"}
    result = checks(etl, run_id)
    assert failed(result) == {"quarantined_rows"}
    assert result["amount_reconciliation"]["passed"]


# --- error 등급 ---------------------------------------------------------------------
def test_reconciliation_detects_changed_core_value(etl, api):
    """적재 함수에 단위 변환 버그가 있었던 것처럼 core 값을 바꾸면 금액 대사가 실패한다."""
    run_id, _ = ingest(etl, "google_ads", ("2026-11-04", "2026-11-10"), [api["google"]])
    etl.execute("UPDATE core.fact_ad_performance SET cost = cost * 1.1 WHERE last_run_id = %s "
                "AND stat_date = '2026-11-10'", (run_id,))
    result = checks(etl, run_id)
    assert failed(result) == {"cost_reconciliation"}
    assert result["cost_reconciliation"]["severity"] == "error"
    assert dq_status(etl, run_id)[0] == "fail"


def test_missing_dates_before_data_start(etl, api):
    """데이터가 없는 날짜(9/1 이전)가 구간에 있으면 그날은 '누락'이다. 0으로 채우지 않는다."""
    run_id, (n, *_) = ingest(etl, "google_ads", ("2026-08-29", "2026-09-04"), [api["google_early"]])
    result = checks(etl, run_id)
    assert "missing_dates" in failed(result)
    missing = result["missing_dates"]
    assert missing["details"] == ["2026-08-29", "2026-08-30", "2026-08-31"]
    assert (missing["expected"], missing["actual"]) == (7, 4)
    assert dq_status(etl, run_id)[0] == "fail"


def test_stale_rows_warn_when_row_disappears_from_api(etl, api):
    """예전 run에는 있었는데 이번 응답에서 사라진 행 → 갱신되지 않은 채 남는다 → 경고."""
    _, _ = ingest(etl, "google_ads", ("2026-11-04", "2026-11-10"), [api["google"]])
    payload = copy.deepcopy(api["google"])
    payload["results"] = [r for r in payload["results"]
                          if not (r["campaign"]["id"] == "21000000001" and r["segments"]["date"] == "2026-11-07")]
    run_id, _ = ingest(etl, "google_ads", ("2026-11-04", "2026-11-10"), [payload])
    result = checks(etl, run_id)
    assert failed(result) == {"stale_rows"}
    assert result["stale_rows"]["details"] == ["21000000001|2026-11-07"]

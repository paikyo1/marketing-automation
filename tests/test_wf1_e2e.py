"""WF1(Google) E2E 테스트: 실제 n8n에서 워크플로우를 두 번 실행해 멱등성과 원본 대사를 확인한다.

- 사본 import·CLI 실행 방식은 tests/n8n_cli.py 참고
- 실행 결과는 실제 DB에 남는다. Mock 데이터는 결정적이라 운영 실행과 같은 값이 들어간다.
"""

import json
import urllib.request
from decimal import Decimal

import pytest

from conftest import ENV, connect
from n8n_cli import execute, import_copy, n8n_running, node_output

TEST_WF_ID = "WF1E2ETest000001"
RUN_DATE, WINDOW_START = "2026-11-10", "2026-11-04"


@pytest.fixture(scope="module")
def two_runs():
    if not n8n_running():
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    import_copy("wf1_ingest_google_ads.json", TEST_WF_ID, RUN_DATE)
    return execute(TEST_WF_ID), execute(TEST_WF_ID)


def test_both_runs_succeed(two_runs):
    run_ids = [int(node_output(ex, "실행 기록 완료")[0]["run_id"]) for ex in two_runs]
    with connect("etl") as conn:
        rows = conn.execute("""
            SELECT run_id, status, run_date::text, window_start::text, rows_fetched, rows_loaded
            FROM ops.pipeline_runs WHERE run_id = ANY(%s) ORDER BY run_id
        """, (run_ids,)).fetchall()
    assert [r[1:4] for r in rows] == [("success", RUN_DATE, WINDOW_START)] * 2
    assert all(r[4] == r[5] == 49 for r in rows)  # 7일 × 활성 캠페인 7개


def test_rerun_creates_no_duplicates(two_runs):
    second_run_id = int(node_output(two_runs[1], "실행 기록 완료")[0]["run_id"])
    with connect("etl") as conn:
        total, distinct_keys, last_runs = conn.execute("""
            SELECT count(*), count(DISTINCT (account_id, campaign_id, stat_date)), array_agg(DISTINCT last_run_id)
            FROM core.fact_ad_performance
            WHERE source = 'google_ads' AND stat_date BETWEEN %s AND %s
        """, (WINDOW_START, RUN_DATE)).fetchone()
    assert total == distinct_keys == 49
    assert last_runs == [second_run_id]  # 두 번째 실행 값으로 갱신됨


def test_raw_keeps_one_snapshot_per_run(two_runs):
    run_ids = [int(node_output(ex, "실행 기록 완료")[0]["run_id"]) for ex in two_runs]
    with connect("etl") as conn:
        n = conn.execute("SELECT count(*) FROM raw.raw_google_ads WHERE run_id = ANY(%s)",
                         (run_ids,)).fetchone()[0]
    assert n == 2


def test_loaded_cost_reconciles_with_mock_api(two_runs):
    req = urllib.request.Request(
        f"http://127.0.0.1:8000/api/google-ads/campaigns?date_from={WINDOW_START}&date_to={RUN_DATE}",
        headers={"X-API-Key": ENV["MOCK_API_KEY"]})
    with urllib.request.urlopen(req, timeout=10) as resp:
        source = json.load(resp)
    expected = sum(Decimal(r["metrics"]["costMicros"]) for r in source["results"]) / 1_000_000
    with connect("etl") as conn:
        loaded = conn.execute("""
            SELECT sum(cost) FROM core.fact_ad_performance
            WHERE source = 'google_ads' AND stat_date BETWEEN %s AND %s
        """, (WINDOW_START, RUN_DATE)).fetchone()[0]
    assert loaded == expected


def test_mart_preview_shows_scenario_day(two_runs):
    preview = node_output(two_runs[1], "mart 확인")
    generic = next(r for r in preview if r["campaign_name"] == "일반키워드_검색")
    # 시나리오 S2(입찰가 급등) 날짜: 평소 CPC 약 714원 → 약 1,327원
    assert 1250 <= float(generic["cpc"]) <= 1400


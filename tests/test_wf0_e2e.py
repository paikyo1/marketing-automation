"""WF0 일일 파이프라인 E2E: 소스 3개 수집 → 이상 감지, 그리고 장애 시나리오.

완료 기준 (Phase 5): 오류 시나리오에서 재시도 후 성공하거나, 끝내 실패하면 실패가 기록되고 알림이 간다.
- Meta형 429 × 2 → HTTP 노드 Retry On Fail(최대 3번)로 성공
- 자사몰 500 계속 → 3번 시도 후 실패 → Error Workflow(WF9)가 pipeline_runs를 failed로 바꾸고 Slack 알림
- 한 소스가 실패해도 오케스트레이터는 다음 소스와 이상 감지를 계속 실행한다
"""

import time

import pytest

from conftest import ENV, connect
from n8n_cli import execute, import_copy, mock, n8n_running, node_output, report_csv_only, run_data

TEST_WF_ID = "WF0E2ETest000001"
RUN_DATE, WINDOW_START = "2026-11-10", "2026-11-04"
SOURCES = ("google_ads", "meta_ads", "store_orders")


def max_run_id() -> int:
    with connect("etl") as conn:
        return conn.execute("SELECT coalesce(max(run_id), 0) FROM ops.pipeline_runs").fetchone()[0]


def runs_after(run_id: int, wait_for_finish: float = 0) -> dict:
    """run_id 이후에 생긴 수집 실행 기록 (소스별 마지막 1건). Error Workflow는 비동기라 잠시 기다릴 수 있다."""
    deadline = time.time() + wait_for_finish
    while True:
        with connect("etl") as conn:
            rows = conn.execute("""
                SELECT DISTINCT ON (source) source, status, rows_fetched, rows_loaded, error_message
                  FROM ops.pipeline_runs
                 WHERE workflow = 'wf1_ingest' AND run_id > %s
                 ORDER BY source, run_id DESC
            """, (run_id,)).fetchall()
        result = {r[0]: {"status": r[1], "fetched": r[2], "loaded": r[3], "error": r[4]} for r in rows}
        if all(r["status"] != "running" for r in result.values()) or time.time() > deadline:
            return result
        time.sleep(1)


def core_counts() -> dict:
    with connect("etl") as conn:
        ads = dict(conn.execute("""
            SELECT source, count(*) FROM core.fact_ad_performance
             WHERE stat_date BETWEEN %s AND %s GROUP BY source
        """, (WINDOW_START, RUN_DATE)).fetchall())
        orders = conn.execute("SELECT count(*) FROM core.fact_orders WHERE order_date BETWEEN %s AND %s",
                              (WINDOW_START, RUN_DATE)).fetchone()[0]
    return {**ads, "store_orders": orders}


def expected_orders() -> int:
    body = mock("GET", f"/api/store/orders?date_from={WINDOW_START}&date_to={RUN_DATE}&page_size=1",
                headers={"X-API-Key": ENV["MOCK_API_KEY"]})
    return body["pagination"]["total_count"]


@pytest.fixture(scope="module")
def normal_runs():
    if not n8n_running():
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    mock("DELETE", "/mock/faults")
    import_copy("wf0_daily_pipeline.json", TEST_WF_ID, RUN_DATE, patch=report_csv_only)
    results = []
    for _ in range(2):
        before = max_run_id()
        execution = execute(TEST_WF_ID)
        results.append((execution, runs_after(before), core_counts()))
    return results


@pytest.fixture(scope="module")
def fault_run(normal_runs):
    mock("DELETE", "/mock/slack/messages")
    mock("POST", "/mock/faults", {"target": "meta_ads", "status": 429, "count": 2, "retry_after": 1})
    mock("POST", "/mock/faults", {"target": "store_orders", "status": 500, "count": 10})
    try:
        before = max_run_id()
        execution = execute(TEST_WF_ID)
        faults = mock("GET", "/mock/faults")
    finally:
        mock("DELETE", "/mock/faults")  # 남은 장애가 다른 테스트·운영 실행에 영향을 주지 않게
    runs = runs_after(before, wait_for_finish=30)
    time.sleep(1)
    messages = mock("GET", "/mock/slack/messages?limit=50")["messages"]
    return execution, runs, faults, messages


# --- 정상 ---------------------------------------------------------------------
def test_all_sources_succeed(normal_runs):
    _, runs, _ = normal_runs[0]
    assert {s: r["status"] for s, r in runs.items()} == {s: "success" for s in SOURCES}
    assert runs["google_ads"]["fetched"] == runs["google_ads"]["loaded"] == 49   # 7일 × 7캠페인
    assert runs["meta_ads"]["fetched"] == runs["meta_ads"]["loaded"] == 28       # 7일 × 4캠페인 (3페이지)
    assert runs["store_orders"]["fetched"] == runs["store_orders"]["loaded"] == expected_orders()


def test_rerun_creates_no_duplicates(normal_runs):
    (_, _, first), (_, _, second) = normal_runs
    assert first == second
    assert first == {"google_ads": 49, "meta_ads": 28, "store_orders": expected_orders()}


def test_orchestrator_summary(normal_runs):
    execution, _, _ = normal_runs[0]
    summary = node_output(execution, "실행 결과")
    assert sorted(r["source"] for r in summary) == sorted(SOURCES)
    assert "이상 감지·알림" in run_data(execution)
    assert "리포트 갱신" in run_data(execution)          # Phase 8: WF3 (CSV)


def test_report_runs_csv_only(normal_runs):
    """사본은 WF3에 csv_only=true를 넘긴다 → Sheets를 켠 환경에서도 테스트가 실제 시트로 보내지 않는다 (Phase 9)."""
    with connect("admin", dbname="n8n") as conn:
        data = conn.execute(
            """SELECT d.data FROM execution_entity e JOIN execution_data d ON d."executionId" = e.id
                WHERE e."workflowId" = 'WF3ReportSync001' ORDER BY e.id DESC LIMIT 1""").fetchone()[0]
    assert "CSV 저장" in data and "Sheets Daily Summary" not in data


# --- 장애 ---------------------------------------------------------------------
def test_meta_recovers_after_429(fault_run):
    _, runs, faults, _ = fault_run
    assert faults["meta_ads"]["triggered"] == 2
    assert runs["meta_ads"]["status"] == "success" and runs["meta_ads"]["loaded"] == 28


def test_store_fails_after_retries_and_is_recorded(fault_run):
    _, runs, faults, _ = fault_run
    assert faults["store_orders"]["triggered"] == 3  # maxTries = 3
    store = runs["store_orders"]
    assert store["status"] == "failed"  # running으로 남지 않는다 (WF9)
    assert "자사몰 주문 조회" in store["error"] and "HTTP 500" in store["error"]


def test_failure_alert_is_sent(fault_run):
    _, _, _, messages = fault_run
    failures = [m for m in messages if m["text"].startswith("[파이프라인 실패]")]
    assert len(failures) == 1 and "자사몰" in failures[0]["text"]


def test_pipeline_continues_after_source_failure(fault_run):
    execution, runs, _, _ = fault_run
    assert execution["status"] == "success"  # 오케스트레이터 자체는 끝까지 실행
    assert runs["google_ads"]["status"] == "success"
    assert "이상 감지·알림" in run_data(execution)

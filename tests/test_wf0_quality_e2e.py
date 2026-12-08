"""WF0 E2E (Phase 6): 정합성 검증 결과에 따른 분기.

- warn: Meta S7(11/12 클릭 > 노출) → 그 행만 격리, 실행은 성공(dq_status warn), WF0 끝에서 Slack 품질 경고
- error: 기준일 9/2 → 구간 8/27~9/2 중 Mock 데이터 시작(9/1) 전 5일이 비어 있음(missing_dates)
         → 품질 판정 노드가 throw → Error Workflow(WF9)가 failed 기록·실패 알림 → 그날은 이상 감지 보류
"""

import pytest

from conftest import connect
from n8n_cli import execute, import_copy, mock, n8n_running, node_output
from test_wf0_e2e import max_run_id, runs_after

TEST_WF_ID = "WF0E2ETest000002"


def slack_texts() -> list[str]:
    return [m.get("text", "") for m in mock("GET", "/mock/slack/messages?limit=50")["messages"]]


def dq_runs_after(run_id: int) -> dict:
    with connect("etl") as conn:
        rows = conn.execute("""
            SELECT DISTINCT ON (source) source, run_id, status, dq_status, rows_quarantined
              FROM ops.pipeline_runs WHERE workflow = 'wf1_ingest' AND run_id > %s
             ORDER BY source, run_id DESC
        """, (run_id,)).fetchall()
    return {r[0]: {"run_id": r[1], "status": r[2], "dq": r[3], "quarantined": r[4]} for r in rows}


def run(run_date: str) -> dict:
    mock("DELETE", "/mock/faults")
    mock("DELETE", "/mock/slack/messages")
    import_copy("wf0_daily_pipeline.json", TEST_WF_ID, run_date)
    before = max_run_id()
    execution = execute(TEST_WF_ID)
    runs_after(before, wait_for_finish=30)  # 실패 처리는 Error Workflow가 비동기로 한다
    return {"execution": execution, "runs": dq_runs_after(before), "slack": slack_texts()}


@pytest.fixture(scope="module")
def warn_run():
    if not n8n_running():
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    return run("2026-11-14")


@pytest.fixture(scope="module")
def fail_run(warn_run):
    return run("2026-09-02")


def test_warn_quarantines_s7_and_continues(warn_run):
    runs = warn_run["runs"]
    assert {s: (r["status"], r["dq"]) for s, r in runs.items()} == {
        "google_ads": ("success", "pass"), "meta_ads": ("success", "warn"), "store_orders": ("success", "pass")}
    assert runs["meta_ads"]["quarantined"] == 1
    with connect("etl") as conn:
        key, rule = conn.execute("SELECT record_key, rule FROM ops.quarantine_records WHERE run_id = %s",
                                 (runs["meta_ads"]["run_id"],)).fetchone()
    assert (key, rule) == ("120200000000004|2026-11-12", "clicks_gt_impressions")


def test_warn_sends_one_quality_message(warn_run):
    quality = [t for t in warn_run["slack"] if t.startswith("[데이터 품질 경고]")]
    assert quality == ["[데이터 품질 경고] 2026-11-14 2건"]  # 격리 + 그로 인한 캠페인 날짜 공백
    assert not any(t.startswith("[파이프라인 실패]") for t in warn_run["slack"])
    summary = node_output(warn_run["execution"], "실행 결과")
    assert {r["source"]: r["dq_status"] for r in summary}["meta_ads"] == "warn"


def test_error_fails_runs_and_alerts(fail_run):
    runs = fail_run["runs"]
    assert {s: (r["status"], r["dq"]) for s, r in runs.items()} == {s: ("failed", "fail") for s in runs}
    assert len(runs) == 3
    with connect("etl") as conn:
        errors = [e for (e,) in conn.execute("SELECT error_message FROM ops.pipeline_runs WHERE run_id = ANY(%s)",
                                             ([r["run_id"] for r in runs.values()],))]
    assert all("품질 판정" in e and "missing_dates" in e for e in errors)
    failures = [t for t in fail_run["slack"] if t.startswith("[파이프라인 실패]")]
    assert len(failures) == 3 and all("정합성 검증 실패" in t for t in failures)


def test_error_day_is_marked_missing_and_detection_holds(fail_run):
    with connect("etl") as conn:
        status = dict(conn.execute("""
            SELECT source, status FROM mart.mart_pipeline_daily_status WHERE stat_date = '2026-09-02'
        """).fetchall())
    assert status == {"google_ads": "failed", "meta_ads": "failed", "store_orders": "failed"}
    # WF0은 계속 진행해 WF2를 호출했지만, 평가할 소스가 없다
    assert "품질 경고 조회" in fail_run["execution"]["data"]["resultData"]["runData"]
    assert node_output(fail_run["execution"], "품질 경고 조회") == []

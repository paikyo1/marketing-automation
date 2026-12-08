"""WF1 E2E 테스트: 실제 n8n에서 워크플로우를 두 번 실행해 멱등성과 원본 대사를 확인한다.

- 운영용 WF1은 건드리지 않고, run_date_override를 고정한 '테스트용 사본'을 import해 실행한다.
  (n8n CLI의 execute는 입력값을 받을 수 없기 때문)
- 실행 결과는 실제 DB에 남는다. Mock 데이터는 결정적이라 운영 실행과 같은 값이 들어간다.
- n8n 서버가 이미 Task Broker 포트(5679)를 쓰고 있어 CLI 실행에는 다른 포트를 지정한다.
"""

import json
import os
import subprocess
import tempfile
import urllib.request
from decimal import Decimal
from pathlib import Path

import pytest

from conftest import ENV, connect

ROOT = Path(__file__).resolve().parents[1]
WF1 = ROOT / "n8n" / "workflows" / "wf1_ingest_google_ads.json"
TEST_WF_ID = "WF1E2ETest000001"
RUN_DATE, WINDOW_START = "2026-11-10", "2026-11-04"


def compose(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "MSYS_NO_PATHCONV": "1"}
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=180)


def import_test_workflow():
    wf = json.loads(WF1.read_text(encoding="utf-8"))
    wf["id"], wf["name"] = TEST_WF_ID, "[E2E 테스트용] WF1 (자동 생성, 수정 금지)"
    params = next(n for n in wf["nodes"] if n["name"] == "실행 파라미터")
    params["parameters"]["assignments"]["assignments"][0]["value"] = RUN_DATE

    fd, tmp = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(wf, f, ensure_ascii=False)
    try:
        assert compose("cp", tmp, "n8n:/tmp/wf1_e2e.json").returncode == 0
        result = compose("exec", "-T", "n8n", "n8n", "import:workflow", "--input=/tmp/wf1_e2e.json")
        assert "Successfully imported" in result.stdout + result.stderr, result.stderr
    finally:
        os.remove(tmp)


def execute_workflow() -> dict:
    result = compose("exec", "-T", "-e", "N8N_RUNNERS_BROKER_PORT=5690", "n8n",
                     "n8n", "execute", f"--id={TEST_WF_ID}", "--rawOutput")
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    out = result.stdout
    return json.loads(out[out.find("{"):])


def node_output(execution: dict, node: str) -> list[dict]:
    run_data = execution["data"]["resultData"]["runData"]
    return [item["json"] for item in run_data[node][0]["data"]["main"][0]]


@pytest.fixture(scope="module")
def two_runs():
    if compose("exec", "-T", "n8n", "true").returncode != 0:
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    import_test_workflow()
    return execute_workflow(), execute_workflow()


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


def test_calls_wf2_after_load(two_runs):
    # 적재가 끝나면 WF2(이상 감지·알림)를 run_date와 함께 호출한다 (waitForSubWorkflow: 실패하면 WF1도 실패)
    run_data = two_runs[0]["data"]["resultData"]["runData"]
    assert "이상 감지·알림 호출" in run_data
    assert run_data["이상 감지·알림 호출"][0]["executionStatus"] == "success"

"""WF2 E2E 테스트: 실제 n8n에서 이상 감지·알림 워크플로우를 두 번 실행한다.

완료 기준 (Phase 4)
- 시나리오 날짜(2026-11-10, S2 일반키워드_검색 입찰가 급등)에 Slack 메시지 1건
- 같은 날짜로 다시 실행해도 메시지가 추가되지 않는다 (ops.notification_log)

준비: 대상 날짜의 알림(발송 기록은 CASCADE)과 Mock Slack 수신함을 비우고,
평가에 필요한 core 데이터(기준 7일 + 평가일)를 Mock API에서 직접 적재해 둔다.
"""

import json
import os
import tempfile
import urllib.request

import pytest

from conftest import ENV, connect
from test_wf1_e2e import ROOT, compose, node_output

WF2 = ROOT / "n8n" / "workflows" / "wf2_detect_alert.json"
TEST_WF_ID = "WF2E2ETest000001"
RUN_DATE, BASE_START = "2026-11-10", "2026-11-03"
MOCK = "http://127.0.0.1:8000"


def http(method: str, path: str, headers: dict | None = None):
    req = urllib.request.Request(MOCK + path, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def load_core(date_from: str, date_to: str):
    payload = http("GET", f"/api/google-ads/campaigns?date_from={date_from}&date_to={date_to}",
                   {"X-API-Key": ENV["MOCK_API_KEY"]})
    with connect("etl") as conn:
        run_id = conn.execute("""
            INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end, status)
            VALUES ('wf2_e2e_setup', 'google_ads', %s, %s, %s, 'success') RETURNING run_id
        """, (date_to, date_from, date_to)).fetchone()[0]
        conn.execute("INSERT INTO raw.raw_google_ads (run_id, page_no, request_params, payload) "
                     "VALUES (%s, 1, '{}', %s::jsonb)", (run_id, json.dumps(payload, ensure_ascii=False)))
        conn.execute("SELECT core.load_google_ads(%s)", (run_id,))


def import_test_workflow():
    wf = json.loads(WF2.read_text(encoding="utf-8"))
    wf["id"], wf["name"] = TEST_WF_ID, "[E2E 테스트용] WF2 (자동 생성, 수정 금지)"
    params = next(n for n in wf["nodes"] if n["name"] == "실행 파라미터")
    params["parameters"]["assignments"]["assignments"][0]["value"] = RUN_DATE
    # 트리거가 둘이면 CLI execute가 Execute Workflow Trigger 쪽으로 시작할 수 있어 사본에서는 제거한다
    wf["nodes"] = [n for n in wf["nodes"] if n["type"] != "n8n-nodes-base.executeWorkflowTrigger"]
    wf["connections"].pop("WF1에서 호출", None)
    fd, tmp = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(wf, f, ensure_ascii=False)
    try:
        assert compose("cp", tmp, "n8n:/tmp/wf2_e2e.json").returncode == 0
        result = compose("exec", "-T", "n8n", "n8n", "import:workflow", "--input=/tmp/wf2_e2e.json")
        assert "Successfully imported" in result.stdout + result.stderr, result.stderr
    finally:
        os.remove(tmp)


def execute_workflow() -> dict:
    result = compose("exec", "-T", "-e", "N8N_RUNNERS_BROKER_PORT=5690", "n8n",
                     "n8n", "execute", f"--id={TEST_WF_ID}", "--rawOutput")
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    out = result.stdout
    return json.loads(out[out.find("{"):])


def slack_messages() -> list[dict]:
    return http("GET", "/mock/slack/messages?limit=500")["messages"]


@pytest.fixture(scope="module")
def two_runs():
    if compose("exec", "-T", "n8n", "true").returncode != 0:
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    load_core(BASE_START, RUN_DATE)
    with connect("etl") as conn:
        conn.execute("DELETE FROM mart.mart_anomaly_alerts WHERE stat_date = %s", (RUN_DATE,))
    http("DELETE", "/mock/slack/messages")
    import_test_workflow()

    first = execute_workflow()
    after_first = slack_messages()
    second = execute_workflow()
    return first, after_first, second, slack_messages()


def test_first_run_sends_one_message_for_scenario_campaign(two_runs):
    _, messages, _, _ = two_runs
    assert len(messages) == 1
    body = messages[0]
    assert "일반키워드_검색" in body["text"]
    assert body["blocks"][0]["type"] == "header"
    # 광고비 +90% (S2: spend ×1.9)
    assert any("광고비" in json.dumps(b, ensure_ascii=False) for b in body["blocks"])


def test_rerun_sends_nothing(two_runs):
    _, after_first, second, after_second = two_runs
    assert len(after_second) == len(after_first) == 1
    detect = node_output(second, "이상 감지")[0]
    assert detect["new_alerts"] == 0 and detect["open_alerts"] >= 1
    # 두 번째 실행은 미발송 알림이 없어 Slack 전송 노드까지 가지 않는다
    assert "Slack 전송" not in second["data"]["resultData"]["runData"]


def test_notification_log_matches_open_alerts(two_runs):
    with connect("etl") as conn:
        open_ids, logged = conn.execute("""
            SELECT array_agg(a.alert_id ORDER BY a.alert_id),
                   array_agg(n.alert_id ORDER BY a.alert_id) FILTER (WHERE n.response = 'ok')
              FROM mart.mart_anomaly_alerts a
              LEFT JOIN ops.notification_log n ON n.alert_id = a.alert_id AND n.channel = 'slack'
             WHERE a.stat_date = %s AND a.status = 'open'
        """, (RUN_DATE,)).fetchone()
    assert open_ids and logged == open_ids

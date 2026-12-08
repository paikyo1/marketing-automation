"""WF2 E2E 테스트: 실제 n8n에서 이상 감지·알림 워크플로우를 두 번 실행한다.

완료 기준 (Phase 4)
- 시나리오 날짜(2026-11-10, S2 일반키워드_검색 입찰가 급등)에 Slack 메시지 1건
- 같은 날짜로 다시 실행해도 메시지가 추가되지 않는다 (ops.notification_log)

준비: 대상 날짜의 알림(발송 기록은 CASCADE)과 Mock Slack 수신함을 비우고,
평가에 필요한 core 데이터(기준 7일 + 평가일)를 Mock API에서 직접 적재해 둔다.
"""

import json

import pytest

from conftest import ENV, connect
from n8n_cli import execute, import_copy, mock, n8n_running, node_output, run_data

TEST_WF_ID = "WF2E2ETest000001"
RUN_DATE, BASE_START = "2026-11-10", "2026-11-03"


def load_core(date_from: str, date_to: str):
    payload = mock("GET", f"/api/google-ads/campaigns?date_from={date_from}&date_to={date_to}",
                   headers={"X-API-Key": ENV["MOCK_API_KEY"]})
    with connect("etl") as conn:
        run_id = conn.execute("""
            INSERT INTO ops.pipeline_runs (workflow, source, run_date, window_start, window_end, status)
            VALUES ('wf2_e2e_setup', 'google_ads', %s, %s, %s, 'success') RETURNING run_id
        """, (date_to, date_from, date_to)).fetchone()[0]
        conn.execute("INSERT INTO raw.raw_google_ads (run_id, page_no, request_params, payload) "
                     "VALUES (%s, 1, '{}', %s::jsonb)", (run_id, json.dumps(payload, ensure_ascii=False)))
        conn.execute("SELECT core.load_google_ads(%s)", (run_id,))


def slack_messages() -> list[dict]:
    return mock("GET", "/mock/slack/messages?limit=500")["messages"]


@pytest.fixture(scope="module")
def two_runs():
    if not n8n_running():
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    load_core(BASE_START, RUN_DATE)
    with connect("etl") as conn:
        conn.execute("DELETE FROM mart.mart_anomaly_alerts WHERE stat_date = %s", (RUN_DATE,))
    mock("DELETE", "/mock/slack/messages")
    import_copy("wf2_detect_alert.json", TEST_WF_ID, RUN_DATE)

    first = execute(TEST_WF_ID)
    after_first = slack_messages()
    second = execute(TEST_WF_ID)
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
    assert "Slack 전송" not in run_data(second)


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

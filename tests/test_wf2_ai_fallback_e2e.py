"""WF2 E2E: analytics_api에 닿지 못해도 알림은 나간다 (2단계 대체 경로).

사본 워크플로우의 'AI 요약 요청' URL을 없는 포트로 바꿔 장애를 재현한다 (운영 워크플로우·컨테이너는 그대로).
기대: Slack 메시지는 SQL 문장으로 1건 발송, ops.ai_summaries에는 sql_template으로 1행.
"""

import json

import pytest

from conftest import connect
from n8n_cli import execute, import_copy, mock, n8n_running
from test_wf2_e2e import BASE_START, RUN_DATE, load_core, slack_messages

TEST_WF_ID = "WF2E2ETest000002"


def break_analytics_api(wf: dict) -> None:
    node = next(n for n in wf["nodes"] if n["name"] == "AI 요약 요청")
    node["parameters"]["url"] = "http://analytics_api:8999/v1/anomaly-summaries"   # 아무도 듣지 않는 포트


@pytest.fixture(scope="module")
def run():
    if not n8n_running():
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    load_core(BASE_START, RUN_DATE)
    with connect("etl") as conn:
        conn.execute("DELETE FROM mart.mart_anomaly_alerts WHERE stat_date = %s", (RUN_DATE,))
        conn.execute("DELETE FROM ops.ai_summaries WHERE stat_date = %s", (RUN_DATE,))
    mock("DELETE", "/mock/slack/messages")
    import_copy("wf2_detect_alert.json", TEST_WF_ID, RUN_DATE, patch=break_analytics_api)
    return execute(TEST_WF_ID), slack_messages()


def test_alert_still_sent_with_rule_summary(run):
    execution, messages = run
    assert execution["status"] == "success"
    assert len(messages) == 1
    text = json.dumps(messages[0]["blocks"], ensure_ascii=False)
    assert "analytics_api 응답 없음" in text
    assert "광고비가 직전 7일 일평균 대비" in text            # SQL이 만든 summary_text
    assert "원인 가설" not in text                           # 가설은 요약 서비스가 있을 때만


def test_fallback_recorded_as_sql_template(run):
    with connect("etl") as conn:
        rows = conn.execute("SELECT summary_source, fallback_reason, summary FROM ops.ai_summaries "
                            "WHERE stat_date = %s", (RUN_DATE,)).fetchall()
    assert len(rows) == 1
    source, reason, summary = rows[0]
    assert source == "sql_template" and summary is None
    assert reason.startswith("analytics_api_error")

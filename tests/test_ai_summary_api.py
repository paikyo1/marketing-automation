"""analytics_api 통합 테스트: DB 뷰가 만든 llm_input을 실행 중인 analytics_api가 그대로 받아들이는지 (계약 테스트).

- ops.v_pending_slack_alerts.llm_input (화이트리스트 1단계) → POST /v1/anomaly-summaries (2단계 검증)
- LLM은 기본 꺼짐이라 과금 없이 템플릿 요약이 돌아와야 한다.
- 발송 기록을 트랜잭션 안에서만 지워 '미발송' 상태를 만들고, 끝나면 rollback한다.
"""

import json
import urllib.error
import urllib.request

import pytest

from conftest import connect

BASE = "http://127.0.0.1:8001"
RUN_DATE = "2026-11-10"
ALLOWED_TOP = {"stat_date", "source", "channel_type", "campaign_name", "baseline_period",
               "alerts", "current", "baseline", "changes"}


def post(path: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture(scope="module")
def llm_inputs():
    try:
        urllib.request.urlopen(BASE + "/health", timeout=2)
    except OSError:
        pytest.skip("analytics_api가 실행 중이 아닙니다 (docker compose up)")
    with connect("etl") as conn:
        conn.execute("DELETE FROM ops.notification_log n USING mart.mart_anomaly_alerts a "
                     "WHERE a.alert_id = n.alert_id AND a.stat_date = %s", (RUN_DATE,))
        rows = [r[0] for r in conn.execute(
            "SELECT llm_input FROM ops.v_pending_slack_alerts WHERE stat_date = %s", (RUN_DATE,))]
        conn.rollback()
    if not rows:
        pytest.skip(f"{RUN_DATE} 알림이 없습니다 (test_wf2_e2e를 먼저 실행)")
    return rows


def test_view_builds_only_whitelisted_fields(llm_inputs):
    for li in llm_inputs:
        assert set(li) == ALLOWED_TOP
        assert "account_id" not in json.dumps(li) and "campaign_id" not in json.dumps(li)


def test_api_accepts_view_output_and_returns_template(llm_inputs):
    status, body = post("/v1/anomaly-summaries", llm_inputs[0])
    assert status == 200, body
    assert body["meta"]["source"] == "template"
    assert body["meta"]["cost_usd"] == 0 and body["meta"]["provider"] is None
    assert set(body["summary"]) == {"summary", "observations", "hypotheses", "metrics_to_check",
                                    "recommended_checks"}


def test_api_rejects_extra_field(llm_inputs):
    status, _ = post("/v1/anomaly-summaries", {**llm_inputs[0], "account_id": "1234567890"})
    assert status == 422

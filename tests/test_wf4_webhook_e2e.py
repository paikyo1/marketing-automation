"""WF4 E2E 테스트: 게시된 '리포트 요청' Webhook을 HTTP로 호출한다 (Phase 9).

완료 기준
- 올바른 토큰 + 본문 → 200, WF3가 CSV를 갱신한다 (요청한 run_date 행이 CSV에 있다)
- 토큰이 없거나 틀리면 403, 본문이 잘못되면 400 + 오류 목록. 두 경우 모두 WF3는 실행되지 않는다
- csv_only=true면 WF3의 Sheets 노드가 실행되지 않는다 → 이 테스트는 실제 Google 시트로 보내지 않는다

사본이 아니라 게시된 운영 WF4를 부른다 (Webhook은 게시된 버전만 응답). 필요 조건:
    scripts/n8n_setup.py 실행 (WF4 게시 + n8n 재시작) / .env의 REPORT_WEBHOOK_TOKEN
"""

import csv
import datetime as dt
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from conftest import ENV, connect
from n8n_cli import n8n_running

URL = "http://127.0.0.1:5678/webhook/report-request"
RUN_DATE = "2026-11-05"
REPORTS = Path(__file__).resolve().parents[1] / "output" / "reports"
TOKEN = ENV.get("REPORT_WEBHOOK_TOKEN")


def post(body, token=TOKEN, raw: bytes | None = None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Report-Token"] = token
    data = raw if raw is not None else json.dumps(body).encode()
    req = urllib.request.Request(URL, method="POST", data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def wf3_executions() -> list[tuple[int, str]]:
    """n8n 메타데이터 DB에서 WF3 실행 기록 (id, 실행 데이터). 실행된 노드 이름만 runData에 남는다."""
    with connect("admin", dbname="n8n") as conn:
        return conn.execute(
            """SELECT e.id, d.data FROM execution_entity e
                 JOIN execution_data d ON d."executionId" = e.id
                WHERE e."workflowId" = 'WF3ReportSync001' ORDER BY e.id""").fetchall()


@pytest.fixture(scope="module", autouse=True)
def _require_webhook():
    if not n8n_running():
        pytest.skip("n8n이 떠 있지 않습니다")
    if not TOKEN:
        pytest.skip(".env에 REPORT_WEBHOOK_TOKEN이 없습니다")
    status, body = post({}, token="probe")
    if status == 404:
        pytest.skip("WF4 Webhook이 등록돼 있지 않습니다: scripts/n8n_setup.py 실행")


@pytest.fixture(scope="module")
def completed():
    before = {i for i, _ in wf3_executions()}
    started = time.time()
    status, body = post({"run_date": RUN_DATE, "window_days": 3, "csv_only": True})
    new = [(i, d) for i, d in wf3_executions() if i not in before]
    return status, json.loads(body), new, started


def test_valid_request_runs_report(completed):
    status, body, new, _ = completed
    assert status == 200, body
    assert body["status"] == "completed" and body["run_date"] == RUN_DATE
    assert body["window_days"] == 3 and body["sheets"] == "skipped"
    assert len(new) == 1


def test_csv_updated_for_requested_dates(completed):
    _, _, _, started = completed
    path = REPORTS / "daily_summary.csv"
    assert path.stat().st_mtime >= started - 1
    with path.open(encoding="utf-8-sig", newline="") as f:
        keys = {r["row_key"] for r in csv.DictReader(f)}
    assert {"2026-11-03", "2026-11-04", "2026-11-05"} <= keys


def test_csv_only_skips_sheets_nodes(completed):
    _, _, new, _ = completed
    data = new[0][1]
    assert "CSV 저장" in data
    assert "Sheets Daily Summary" not in data and "Daily Summary 행" not in data


@pytest.mark.parametrize("token", [None, "wrong-token"])
def test_bad_token_is_rejected_before_workflow(token):
    before = len(wf3_executions())
    status, _ = post({"run_date": RUN_DATE, "csv_only": True}, token=token)
    assert status == 403
    assert len(wf3_executions()) == before


TOMORROW = (dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date() + dt.timedelta(days=1)).isoformat()


@pytest.mark.parametrize("body, message", [
    ({}, "run_date는 YYYY-MM-DD"),
    ({"run_date": "2026/11/05"}, "run_date는 YYYY-MM-DD"),
    ({"run_date": "2026-02-30"}, "올바른 날짜가 아닙니다"),
    ({"run_date": TOMORROW}, "오늘(KST) 이후"),
    ({"run_date": RUN_DATE, "window_days": 0}, "window_days는 1~31"),
    ({"run_date": RUN_DATE, "window_days": 2.5}, "window_days는 1~31"),
    ({"run_date": RUN_DATE, "csv_only": "yes"}, "csv_only는 true/false"),
    ({"run_date": RUN_DATE, "sql": "DROP TABLE x"}, "알 수 없는 필드: sql"),
    ([RUN_DATE], "JSON 객체 본문"),
])
def test_invalid_body_returns_400(body, message):
    before = len(wf3_executions())
    status, text = post(body)
    assert status == 400, text
    out = json.loads(text)
    assert out["status"] == "invalid_request"
    assert any(message in e for e in out["errors"]), out["errors"]
    assert len(wf3_executions()) == before

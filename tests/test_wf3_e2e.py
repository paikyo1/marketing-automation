"""WF3 E2E 테스트: 실제 n8n에서 리포트 갱신 워크플로우를 두 번 실행한다 (Phase 8).

완료 기준
- 시트 4종이 analytics_api를 거쳐 output/reports/*.csv에 저장된다 (Google Sheets가 꺼진 기본 상태)
- 같은 기준일로 다시 실행해도 행이 늘지 않는다 (row_key 기준 덮어쓰기 = Sheets의 Append or Update와 같은 규칙)
- CSV 내용이 SQL(mart.report_sheets)과 같다
- Sheets 분기가 꺼져 있으면 Sheets 노드는 실행되지 않는다

테스트 사본은 .env의 GOOGLE_SHEETS_ENABLED와 상관없이 'Sheets 사용?' 조건을 false로 고정한다
→ pytest가 실제 Google 시트로 데이터를 보내지 않는다. (실제 Sheets 확인은 docs/sheets_report.md §3-4대로 수동)

CSV는 실제 리포트 폴더(output/reports, 커밋 안 됨)에 쓴다. 구간 밖 날짜의 행은 건드리지 않는다.
"""

import csv
from pathlib import Path

import pytest

from conftest import connect
from n8n_cli import execute, import_copy, n8n_running, node_output, run_data

TEST_WF_ID = "WF3E2ETest000001"
RUN_DATE = "2026-11-10"
REPORTS = Path(__file__).resolve().parents[1] / "output" / "reports"
FILES = {
    "Daily Summary": "daily_summary.csv",
    "Channel Performance": "channel_performance.csv",
    "Campaign Performance": "campaign_performance.csv",
    "Anomaly Alerts": "anomaly_alerts.csv",
}


def read_csv(sheet: str) -> list[dict]:
    with (REPORTS / FILES[sheet]).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def expected():
    with connect("etl") as conn:
        rows = conn.execute("SELECT sheet, columns, row_count, rows FROM mart.report_sheets(%s, 7)", (RUN_DATE,)).fetchall()
    return {sheet: {"columns": cols, "count": n, "rows": data} for sheet, cols, n, data in rows}


def disable_sheets(wf: dict) -> None:
    node = next(n for n in wf["nodes"] if n["name"] == "Sheets 사용?")
    node["parameters"]["conditions"]["conditions"][0]["leftValue"] = "={{ false }}"


@pytest.fixture(scope="module")
def two_runs():
    if not n8n_running():
        pytest.skip("n8n 컨테이너가 실행 중이 아닙니다")
    import_copy("wf3_report_sync.json", TEST_WF_ID, RUN_DATE, patch=disable_sheets)
    first = execute(TEST_WF_ID)
    files_after_first = {s: read_csv(s) for s in FILES}
    second = execute(TEST_WF_ID)
    return first, files_after_first, second


def test_all_sheets_saved_as_csv(two_runs, expected):
    first, _, _ = two_runs
    assert first["status"] == "success"
    saved = {r["sheet"]: r for r in node_output(first, "CSV 저장")}
    assert set(saved) == set(FILES)
    for sheet, r in saved.items():
        assert r["file"] == FILES[sheet]
        assert r["inserted"] + r["updated"] == expected[sheet]["count"]
    assert expected["Campaign Performance"]["count"] > 0 and expected["Anomaly Alerts"]["count"] >= 1


def test_csv_matches_sql(two_runs, expected):
    for sheet, exp in expected.items():
        rows = read_csv(sheet)
        assert list(rows[0].keys())[: len(exp["columns"])] == exp["columns"]     # 열 순서 = SQL 뷰 순서
        by_key = {r["row_key"]: r for r in rows}
        for row in exp["rows"]:
            got = by_key[row["row_key"]]
            for col, value in row.items():
                if value is None:
                    assert got[col] == "", (sheet, col)
                elif isinstance(value, (int, float)):
                    assert float(got[col]) == pytest.approx(float(value)), (sheet, col)
                else:
                    assert got[col] == str(value), (sheet, col)


def test_rerun_updates_without_duplicates(two_runs, expected):
    _, after_first, second = two_runs
    assert second["status"] == "success"
    for r in node_output(second, "CSV 저장"):
        assert r["inserted"] == 0 and r["updated"] == expected[r["sheet"]]["count"]
    for sheet in FILES:
        rows = read_csv(sheet)
        keys = [r["row_key"] for r in rows]
        assert len(keys) == len(set(keys)), sheet                                 # 키 중복 없음
        assert len(rows) == len(after_first[sheet]), sheet                         # 행 수 그대로


def test_daily_summary_keeps_media_and_store_revenue_apart(expected):
    row = next(r for r in expected["Daily Summary"]["rows"] if r["row_key"] == RUN_DATE)
    # 두 매출은 정의가 달라 다르다. 더한 값(합계 열)은 시트에 없다
    assert row["media_conversion_value"] != row["store_net_revenue"]
    assert "total_revenue" not in expected["Daily Summary"]["columns"]
    assert row["anomaly_count"] >= 1                                                # S2 일반키워드_검색 광고비 급등


def test_sheets_nodes_not_run_when_disabled(two_runs):
    first, _, _ = two_runs
    ran = run_data(first)
    assert "Sheets 사용?" in ran
    assert not [name for name in ran if name.startswith("Sheets ") and name != "Sheets 사용?"]

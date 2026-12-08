"""MCP 서버 통합 테스트: 실제 Postgres에 marketing_reader로 붙어 고정 SQL과 권한 경계를 확인한다.

데모 데이터의 알려진 시나리오를 정답으로 쓴다.
  S6_meta_pixel_drop: 2026-11-05 Meta '어드밴티지_쇼핑'(120200000000003) 전환율 급감 → cvr·roas·cpa 이상

DB 내용은 다른 E2E 테스트가 바꾼다. 시나리오 검증은 데모 데이터가 있을 때만 하고, 없으면 skip한다.
    .venv/Scripts/python.exe scripts/seed_demo_data.py   # 9/1~12/7 수집 + 시나리오 날짜 이상 감지
"""

import sys
from pathlib import Path

import anyio
import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "mcp_server"))

from mcp.client import Client  # noqa: E402

from marketing_mcp.config import load_settings  # noqa: E402
from marketing_mcp.db import Database  # noqa: E402
from marketing_mcp.server import create_server  # noqa: E402

from conftest import connect  # noqa: E402


@pytest.fixture(scope="module")
def server():
    return create_server(Database(load_settings()))


def call(server, name, args):
    async def run():
        async with Client(server) as c:
            return await c.call_tool(name, args)
    r = anyio.run(run)
    assert not r.is_error, r.content[0].text
    return r.structured_content


def test_settings_use_reader_account():
    s = load_settings()
    assert s.user == "marketing_reader" and s.port == 5442


STATUSES = {"ok", "no_rows", "failed", "running", "not_collected"}


@pytest.fixture(scope="module")
def demo_data(server):
    """Meta 2026-10-29~11-07이 수집돼 있고 11-05 이상 감지가 돌았는지 확인한다."""
    st = call(server, "get_pipeline_status", {"date": "2026-11-07", "days": 10})
    meta_ok = all(r["status"] == "ok" for r in st["statuses"] if r["source"] == "meta_ads")
    alerts = call(server, "get_anomalies", {"date": "2026-11-05", "source": "meta_ads"})
    if not (meta_ok and alerts["alert_count"]):
        pytest.skip("데모 데이터가 없습니다: scripts/seed_demo_data.py 실행 후 다시 테스트하세요")
    return alerts


def test_meta_roas_drop_explained_by_anomalies(demo_data):
    out = demo_data
    by_metric = {a["metric"]: a for a in out["alerts"] if a["campaign_id"] == "120200000000003"}
    assert {"cvr", "roas", "cpa"} <= set(by_metric)
    roas = by_metric["roas"]
    assert roas["direction"] == "down" and roas["change_rate"] < -0.3
    assert roas["campaign_name"] == "어드밴티지_쇼핑"
    # 판단 근거: CTR은 거의 그대로, CVR이 크게 떨어졌다
    assert abs(roas["metric_changes"]["ctr"]) < 0.3 and roas["metric_changes"]["cvr"] < -0.5
    assert out["data_coverage"][0]["source"] == "meta_ads"


def test_channel_kpi_totals_recomputed_from_sums(server, demo_data):
    out = call(server, "get_channel_kpi", {"start_date": "2026-11-01", "end_date": "2026-11-07",
                                           "channel": "meta_ads"})
    t = out["totals"][0]
    assert t["days"] == 7 and len(out["daily"]) == 7
    assert t["roas"] == pytest.approx(t["conversion_value"] / t["cost"], rel=1e-5)
    assert t["cost"] == pytest.approx(sum(d["cost"] for d in out["daily"]), rel=1e-9)


def test_campaign_kpi_by_partial_name(server, demo_data):
    out = call(server, "get_campaign_kpi", {"campaign": "어드밴티지", "start_date": "2026-11-01",
                                            "end_date": "2026-11-07"})
    assert [m["campaign_id"] for m in out["matched"]] == ["120200000000003"]
    day = {d["stat_date"]: d for d in out["daily"]}
    assert day["2026-11-05"]["cvr"] < day["2026-11-04"]["cvr"] * 0.5


def test_campaign_kpi_wildcards_are_literal(server):
    out = call(server, "get_campaign_kpi", {"campaign": "%", "start_date": "2026-11-01", "end_date": "2026-11-07"})
    assert out["matched"] == [] and len(out["candidates"]) >= 11


def test_pipeline_status_covers_every_day_and_source(server):
    out = call(server, "get_pipeline_status", {"date": "2026-12-07", "days": 2})
    status = {(r["stat_date"], r["source"]): r["status"] for r in out["statuses"]}
    assert len(status) == 6 and set(status.values()) <= STATUSES
    latest = {r["source"]: r["latest_ok_date"] for r in out["latest_ok_date"]}
    assert set(latest) == {"google_ads", "meta_ads", "store_orders"}


def test_outside_pipeline_calendar_is_not_collected(server):
    out = call(server, "get_pipeline_status", {"date": "2025-01-31", "days": 3})
    assert {r["status"] for r in out["statuses"]} == {"not_collected"}


# ---------- 권한 경계 (서버 코드가 아니라 DB 계정이 막는다) ----------

@pytest.mark.parametrize("sql", [
    "SELECT * FROM core.fact_orders LIMIT 1",
    "SELECT * FROM ops.ai_summaries LIMIT 1",
    "SELECT * FROM raw.raw_meta_ads LIMIT 1",
])
def test_reader_cannot_read_outside_mart(sql):
    with connect("reader") as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(sql)


def test_reader_session_is_read_only_by_default():
    with connect("reader") as conn:
        assert conn.execute("SHOW default_transaction_read_only").fetchone()[0] == "on"
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("CREATE TEMP TABLE t (x int)")

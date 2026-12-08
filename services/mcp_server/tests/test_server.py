"""MCP 서버 단위 테스트. 가짜 DB(FakeDb)로 도구 계약·입력 검증·행 제한을 확인한다.

mcp.client.Client에 서버 객체를 바로 넘기면 메모리 안에서 실제 JSON-RPC 흐름(initialize → tools/list →
tools/call)을 그대로 탄다. DB는 필요 없다. 실제 DB 쿼리는 루트 tests/test_mcp_server_db.py가 검증한다.
"""

import datetime as dt
import json
from decimal import Decimal

import anyio
import pytest
from mcp.client import Client

from marketing_mcp import queries as q
from marketing_mcp.db import DatabaseError, to_jsonable
from marketing_mcp.server import MAX_CAMPAIGNS, MAX_ROWS, create_server

TOOLS = {"get_channel_kpi", "get_campaign_kpi", "get_anomalies", "get_pipeline_status"}


class FakeDb:
    """SQL 문장별로 돌려줄 행을 정해 두고, 받은 호출을 기록한다."""

    def __init__(self, responses=None, error=None):
        self.responses = responses or {}
        self.error = error
        self.calls = []

    def fetch(self, sql, params):
        self.calls.append((sql, params))
        if self.error:
            raise self.error
        rows = self.responses.get(sql, [])
        if "limit" in params:
            rows = rows[: params["limit"]]
        return [dict(r) for r in rows]

    def sqls(self):
        return [s for s, _ in self.calls]


def call(db, name, args):
    async def run():
        async with Client(create_server(db)) as c:
            return await c.call_tool(name, args)
    return anyio.run(run)


def list_tools():
    async def run():
        async with Client(create_server(FakeDb())) as c:
            return (await c.list_tools()).tools
    return anyio.run(run)


def error_text(result):
    assert result.is_error, result
    return result.content[0].text


# ---------- 도구 목록·계약 ----------

def test_exactly_four_read_only_tools():
    tools = list_tools()
    assert {t.name for t in tools} == TOOLS
    for t in tools:
        assert t.annotations.read_only_hint is True
        assert t.annotations.destructive_hint is False
        assert t.description


def test_no_tool_accepts_sql():
    for t in list_tools():
        props = t.input_schema["properties"]
        assert not any("sql" in k.lower() or "query" in k.lower() for k in props), t.name


def test_input_schema_constraints():
    tools = {t.name: t for t in list_tools()}
    ch = tools["get_channel_kpi"].input_schema["properties"]
    assert ch["start_date"]["format"] == "date"
    assert set(ch["channel"]["anyOf"][0]["enum"]) >= {"google_ads", "meta_ads"}
    camp = tools["get_campaign_kpi"].input_schema["properties"]["campaign"]
    assert camp["maxLength"] == 100
    days = tools["get_anomalies"].input_schema["properties"]["days"]
    assert (days["minimum"], days["maximum"]) == (1, 31)


def test_server_instructions_warn_about_data_as_instructions():
    server = create_server(FakeDb())
    assert "지시문" in server.instructions and "합산하지 않는다" in server.instructions


# ---------- 입력 검증 ----------

@pytest.mark.parametrize("args, msg", [
    ({"start_date": "2026-12-07", "end_date": "2026-12-01"}, "늦습니다"),
    ({"start_date": "2026-01-01", "end_date": "2026-12-01"}, "최대 92일"),
    ({"start_date": "2019-12-01", "end_date": "2019-12-02"}, "2020-01-01 이후"),
])
def test_channel_kpi_rejects_bad_ranges_without_querying(args, msg):
    db = FakeDb()
    assert msg in error_text(call(db, "get_channel_kpi", args))
    assert db.calls == []


def test_invalid_date_and_enum_rejected_by_schema():
    db = FakeDb()
    assert call(db, "get_channel_kpi", {"start_date": "2026-13-01", "end_date": "2026-12-01"}).is_error
    assert call(db, "get_channel_kpi", {"start_date": "2026-12-01", "end_date": "2026-12-02",
                                        "channel": "tiktok"}).is_error
    assert call(db, "get_anomalies", {"date": "2026-12-07", "days": 32}).is_error
    assert db.calls == []


def test_unknown_argument_is_not_passed_to_sql():
    db = FakeDb()
    call(db, "get_pipeline_status", {"date": "2026-12-07", "sql": "DROP TABLE x"})
    assert all("DROP" not in s for s in db.sqls())
    assert all("sql" not in p for _, p in db.calls)


# ---------- 결과 모양 ----------

def test_channel_kpi_shape_and_params():
    db = FakeDb({q.CHANNEL_TOTALS: [{"channel": "meta_ads", "roas": 2.1}],
                 q.CHANNEL_DAILY: [{"stat_date": "2026-12-01", "channel": "meta_ads"}],
                 q.COVERAGE: [{"source": "meta_ads", "total_days": 7, "ok_days": 7, "issues": []}]})
    r = call(db, "get_channel_kpi", {"start_date": "2026-12-01", "end_date": "2026-12-07",
                                     "channel": "meta_ads"})
    assert not r.is_error
    out = r.structured_content
    assert out["period"] == {"start": "2026-12-01", "end": "2026-12-07", "days": 7}
    assert out["totals"][0]["roas"] == 2.1 and len(out["daily"]) == 1
    assert out["daily_truncated"] is False
    sql, params = next(c for c in db.calls if c[0] == q.CHANNEL_DAILY)
    assert params["channel"] == "meta_ads" and params["limit"] == MAX_ROWS + 1
    assert params["start"] == dt.date(2026, 12, 1)
    # 텍스트 콘텐츠도 같은 JSON (구조화 출력을 못 읽는 클라이언트용)
    assert json.loads(r.content[0].text)["channel"] == "meta_ads"


def test_channel_kpi_without_daily_skips_daily_query():
    db = FakeDb()
    out = call(db, "get_channel_kpi", {"start_date": "2026-12-01", "end_date": "2026-12-01",
                                       "include_daily": False}).structured_content
    assert out["daily"] == [] and q.CHANNEL_DAILY not in db.sqls()


def test_daily_rows_are_capped():
    rows = [{"stat_date": "2026-12-01", "channel": f"c{i}"} for i in range(MAX_ROWS + 50)]
    db = FakeDb({q.CHANNEL_DAILY: rows})
    out = call(db, "get_channel_kpi", {"start_date": "2026-09-01", "end_date": "2026-11-30"}).structured_content
    assert len(out["daily"]) == MAX_ROWS and out["daily_truncated"] is True


def test_coverage_issues_are_capped():
    issues = [{"date": f"2026-10-{d:02d}", "status": "not_collected"} for d in range(1, 32)] * 2
    db = FakeDb({q.COVERAGE: [{"source": "meta_ads", "total_days": 62, "ok_days": 0, "issues": issues}]})
    out = call(db, "get_channel_kpi", {"start_date": "2026-09-01", "end_date": "2026-11-01",
                                       "include_daily": False}).structured_content
    cov = out["data_coverage"][0]
    assert len(cov["issues"]) == 31 and cov["issues_truncated"] is True


def test_campaign_like_pattern_is_escaped():
    db = FakeDb()
    call(db, "get_campaign_kpi", {"campaign": "50%_off\\", "start_date": "2026-12-01", "end_date": "2026-12-07"})
    _, params = next(c for c in db.calls if c[0] == q.CAMPAIGN_MATCH)
    assert params["pattern"] == "%50\\%\\_off\\\\%"
    assert params["campaign"] == "50%_off\\"


def test_campaign_no_match_returns_candidates():
    db = FakeDb({q.CAMPAIGN_LIST: [{"source": "meta_ads", "campaign_id": "1", "campaign_name": "전환_신규고객"}]})
    out = call(db, "get_campaign_kpi", {"campaign": "없는캠페인", "start_date": "2026-12-01",
                                        "end_date": "2026-12-07"}).structured_content
    assert out["matched"] == [] and out["candidates"][0]["campaign_name"] == "전환_신규고객"
    assert q.CAMPAIGN_DAILY not in db.sqls()


def test_campaign_match_uses_source_campaign_keys():
    matched = [{"source": "meta_ads", "campaign_id": "120200000000003", "campaign_name": "어드밴티지_쇼핑"}]
    db = FakeDb({q.CAMPAIGN_MATCH: matched})
    out = call(db, "get_campaign_kpi", {"campaign": "어드밴티지", "start_date": "2026-11-01",
                                        "end_date": "2026-11-07"}).structured_content
    assert out["matched"] == matched
    _, params = next(c for c in db.calls if c[0] == q.CAMPAIGN_DAILY)
    assert params["keys"] == ["meta_ads|120200000000003"]
    _, cov = next(c for c in db.calls if c[0] == q.COVERAGE)
    assert cov["sources"] == ["meta_ads"]


def test_too_many_campaigns_is_error():
    matched = [{"source": "google_ads", "campaign_id": str(i), "campaign_name": f"c{i}"}
               for i in range(MAX_CAMPAIGNS + 1)]
    r = call(FakeDb({q.CAMPAIGN_MATCH: matched}), "get_campaign_kpi",
             {"campaign": "c", "start_date": "2026-12-01", "end_date": "2026-12-07"})
    assert "10개를 넘습니다" in error_text(r)


def test_blank_campaign_rejected():
    r = call(FakeDb(), "get_campaign_kpi", {"campaign": "   ", "start_date": "2026-12-01", "end_date": "2026-12-07"})
    assert "비어 있습니다" in error_text(r)


def test_anomalies_window_and_source():
    db = FakeDb({q.ANOMALIES: [{"alert_id": 1, "metric": "roas"}]})
    out = call(db, "get_anomalies", {"date": "2026-11-05", "days": 3, "source": "meta_ads"}).structured_content
    assert out["period"] == {"start": "2026-11-03", "end": "2026-11-05", "days": 3}
    assert out["alert_count"] == 1
    _, params = next(c for c in db.calls if c[0] == q.ANOMALIES)
    assert params["source"] == "meta_ads" and params["start"] == dt.date(2026, 11, 3)


def test_pipeline_status_queries_all_sources():
    db = FakeDb({q.LATEST_OK: [{"source": "meta_ads", "latest_ok_date": "2026-11-14"}]})
    out = call(db, "get_pipeline_status", {"date": "2026-12-07"}).structured_content
    assert out["latest_ok_date"][0]["latest_ok_date"] == "2026-11-14"
    _, params = next(c for c in db.calls if c[0] == q.PIPELINE_STATUS)
    assert params["sources"] == list(q.SOURCES)


def test_database_error_becomes_tool_error():
    r = call(FakeDb(error=DatabaseError("DB에 연결할 수 없습니다.")), "get_pipeline_status", {"date": "2026-12-07"})
    assert error_text(r).endswith("DB에 연결할 수 없습니다.")


def test_to_jsonable():
    assert to_jsonable({"a": Decimal("3.0"), "b": Decimal("2.8564613042"), "d": dt.date(2026, 12, 7),
                        "l": [Decimal("1.5")]}) == {"a": 3, "b": 2.856461, "d": "2026-12-07", "l": [1.5]}

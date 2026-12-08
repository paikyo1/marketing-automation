"""MCP 서버를 .mcp.json과 같은 방식(자식 프로세스 + stdio JSON-RPC)으로 띄워 확인한다.

stdout에 프로토콜 외의 출력(print, 경고 등)이 섞이면 initialize부터 실패하므로 이 테스트가 잡아낸다.
환경변수는 MCP 클라이언트 기본값(PATH 등 최소)만 넘어간다 → 서버가 .env를 직접 읽는지도 함께 검증된다.
"""

import json
import sys
from pathlib import Path

import anyio
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]


def mcp_json_params() -> StdioServerParameters:
    cfg = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["marketing-mart"]
    assert "env" not in cfg, ".mcp.json은 커밋된다: 비밀값·환경변수를 넣지 않는다"
    return StdioServerParameters(command=sys.executable, args=cfg["args"], cwd=str(ROOT))


def test_stdio_server_lists_tools_and_answers():
    async def run():
        async with Client(mcp_json_params(), read_timeout_seconds=30) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            result = await c.call_tool("get_pipeline_status", {"date": "2026-11-05"})
            return tools, result
    tools, result = anyio.run(run)
    assert tools == {"get_channel_kpi", "get_campaign_kpi", "get_anomalies", "get_pipeline_status"}
    assert not result.is_error, result.content[0].text
    assert len(result.structured_content["statuses"]) == 3

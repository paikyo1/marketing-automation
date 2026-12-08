"""MCP 서버 실행 진입점 (stdio).

Claude Code(.mcp.json)·Claude Desktop이 이 파일을 자식 프로세스로 띄운다.
    .venv/Scripts/python.exe services/mcp_server/run.py
stdout은 MCP 프로토콜 전용이다. print() 금지, 로그는 stderr로만.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from marketing_mcp.server import main  # noqa: E402

if __name__ == "__main__":
    main()

"""DB 접속 설정. 프로세스 환경변수 → 저장소 루트 .env 순으로 읽는다.

.mcp.json에 비밀번호를 적지 않기 위해 서버가 .env를 직접 읽는다 (.mcp.json은 커밋된다).
접속 계정은 항상 읽기 전용 marketing_reader다. 다른 계정으로 바꾸는 설정은 두지 않는다.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[3]
READER_USER = "marketing_reader"


@dataclass(frozen=True)
class DbSettings:
    host: str
    port: int
    dbname: str
    password: str
    user: str = READER_USER
    statement_timeout_ms: int = 5000


def load_settings(env_file: Path | None = None) -> DbSettings:
    path = env_file or Path(os.environ.get("MCP_ENV_FILE") or REPO_ROOT / ".env")
    file_values = dotenv_values(path) if path.is_file() else {}

    def get(key: str, default: str | None = None) -> str | None:
        return os.environ.get(key) or file_values.get(key) or default

    password = get("MARKETING_READER_PASSWORD")
    if not password:
        raise RuntimeError(f"MARKETING_READER_PASSWORD가 없습니다 (환경변수 또는 {path})")
    return DbSettings(
        host=get("MCP_DB_HOST", "127.0.0.1"),
        port=int(get("MCP_DB_PORT") or get("POSTGRES_HOST_PORT") or 5442),
        dbname=get("MCP_DB_NAME", "marketing"),
        password=password,
    )

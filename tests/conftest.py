"""통합 테스트 공통 설정. docker compose로 띄운 Postgres에 접속한다.

실행: 저장소 루트에서  .\\.venv\\Scripts\\python.exe -m pytest
DB가 떠 있지 않으면 통합 테스트는 skip된다.
"""

from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values

ENV = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
HOST, PORT = "127.0.0.1", int(ENV.get("POSTGRES_HOST_PORT") or 5442)

USERS = {
    "admin": (ENV.get("POSTGRES_ADMIN_USER"), ENV.get("POSTGRES_ADMIN_PASSWORD")),
    "etl": ("marketing_etl", ENV.get("MARKETING_ETL_PASSWORD")),
    "reader": ("marketing_reader", ENV.get("MARKETING_READER_PASSWORD")),
    "n8n": ("n8n", ENV.get("N8N_DB_PASSWORD")),
}


def connect(role: str, dbname: str = "marketing") -> psycopg.Connection:
    user, password = USERS[role]
    return psycopg.connect(host=HOST, port=PORT, dbname=dbname, user=user, password=password,
                           connect_timeout=3)


@pytest.fixture(scope="session", autouse=True)
def _require_db():
    try:
        connect("admin").close()
    except psycopg.OperationalError as e:
        pytest.skip(f"Postgres에 접속할 수 없어 통합 테스트를 건너뜁니다 (docker compose up 필요): {e}")


@pytest.fixture
def etl():
    """ETL 계정 연결. 테스트가 끝나면 rollback해 데이터를 남기지 않는다."""
    with connect("etl") as conn:
        yield conn
        conn.rollback()


@pytest.fixture
def reader():
    with connect("reader") as conn:
        yield conn
        conn.rollback()

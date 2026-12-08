"""읽기 전용 DB 접근. 호출마다 짧게 연결하고 결과를 JSON으로 보낼 수 있는 값으로 바꾼다.

방어를 두 겹으로 둔다.
  1) DB 계정: marketing_reader는 mart 스키마 SELECT만 가능 (core/ops/raw 접근 불가)
  2) 세션: default_transaction_read_only=on + statement_timeout → 쓰기·긴 쿼리 차단
SQL은 queries.py의 고정 문장만 실행한다. 값은 항상 바인딩 파라미터로 넘긴다.
"""

import datetime as dt
import logging
from decimal import Decimal
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row

from .config import DbSettings

log = logging.getLogger(__name__)


class DatabaseError(Exception):
    """사용자(모델)에게 보여 줘도 되는 DB 오류 메시지."""


class Fetcher(Protocol):
    def fetch(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]: ...


def to_jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        f = float(value)
        return int(f) if f.is_integer() else round(f, 6)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return [to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: to_jsonable(v) for k, v in value.items()}
    return value


class Database:
    def __init__(self, settings: DbSettings):
        self._s = settings

    def _connect(self) -> psycopg.Connection:
        s = self._s
        return psycopg.connect(
            host=s.host, port=s.port, dbname=s.dbname, user=s.user, password=s.password,
            connect_timeout=5, row_factory=dict_row, application_name="marketing_mcp",
            options=f"-c default_transaction_read_only=on -c statement_timeout={s.statement_timeout_ms}",
        )

    def fetch(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            with self._connect() as conn:
                conn.read_only = True
                try:
                    rows = conn.execute(sql, params).fetchall()
                finally:
                    conn.rollback()
        except psycopg.errors.QueryCanceled as e:  # OperationalError의 하위 클래스라 먼저 잡는다
            raise DatabaseError("조회 시간이 제한(statement_timeout)을 넘었습니다. 기간을 줄여 주세요.") from e
        except psycopg.OperationalError as e:
            log.warning("DB 연결 실패: %s", e)
            raise DatabaseError("DB에 연결할 수 없습니다. docker compose로 postgres가 떠 있는지 확인하세요.") from e
        except psycopg.Error as e:
            log.exception("조회 실패")
            raise DatabaseError(f"조회 중 DB 오류가 났습니다 ({type(e).__name__}).") from e
        return [to_jsonable(dict(r)) for r in rows]

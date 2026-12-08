"""API Key 인증.

- 키는 헤더(X-API-Key)로 받는다. 쿼리스트링(?api_key=...)은 서버 접근 로그, 프록시 로그,
  브라우저 기록에 그대로 남기 때문에 피한다.
- APIKeyHeader를 쓰면 Swagger UI에 'Authorize' 버튼이 생겨 키를 넣고 바로 호출해 볼 수 있다.
- 비교는 secrets.compare_digest로 한다. 일반 == 비교는 앞 글자부터 다르면 바로 끝나서
  응답 시간 차이로 키를 추측하는 타이밍 공격에 노출될 수 있다.
"""

import secrets

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader

from .config import Settings, get_settings
from .errors import ApiError

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,  # 누락 시 FastAPI 기본 응답 대신 우리 오류 형식(401)으로 돌려주기 위해
    description="Mock API 인증 키 (.env의 MOCK_API_KEY)",
)


def require_api_key(
    api_key: str | None = Security(api_key_header),
    settings: Settings = Depends(get_settings),
) -> None:
    if not api_key:
        raise ApiError(401, "X-API-Key 헤더가 없습니다.")
    if not secrets.compare_digest(api_key.encode(), settings.api_key.encode()):
        raise ApiError(401, "API Key가 올바르지 않습니다.")

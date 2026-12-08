"""API Key 인증.

- 키는 헤더(X-API-Key)로 받는다. 쿼리스트링(?api_key=...)은 서버 접근 로그, 프록시 로그,
  브라우저 기록에 그대로 남기 때문에 피한다.
- APIKeyHeader를 쓰면 Swagger UI에 'Authorize' 버튼이 생겨 키를 넣고 바로 호출해 볼 수 있다.
- 비교는 secrets.compare_digest로 한다. 일반 == 비교는 앞 글자부터 다르면 바로 끝나서
  응답 시간 차이로 키를 추측하는 타이밍 공격에 노출될 수 있다.
"""

import secrets

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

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


# --- Meta형 API: Bearer 토큰 -------------------------------------------------
# "Authorization: Bearer <토큰>"은 OAuth 2.0에서 발급받은 액세스 토큰을 보내는 표준 방식(RFC 6750)이다.
# API Key와 달리 토큰은 보통 만료 시간이 있고 권한 범위(scope)가 붙는다. 여기서는 고정 토큰으로 흉내만 낸다.
bearer = HTTPBearer(auto_error=False, description="Meta형 API 액세스 토큰 (.env의 MOCK_META_ACCESS_TOKEN)")
BEARER_CHALLENGE = {"WWW-Authenticate": 'Bearer realm="mock-meta"'}


def require_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer),
    settings: Settings = Depends(get_settings),
) -> None:
    # 401 응답에 WWW-Authenticate 헤더로 '어떤 방식으로 인증해야 하는지' 알려 주는 것이 HTTP 규약이다
    if credentials is None:
        raise ApiError(401, "Authorization: Bearer 헤더가 없습니다.", headers=BEARER_CHALLENGE)
    expected = settings.meta_access_token
    if not expected or not secrets.compare_digest(credentials.credentials.encode(), expected.encode()):
        raise ApiError(401, "액세스 토큰이 올바르지 않습니다.",
                       headers={"WWW-Authenticate": 'Bearer realm="mock-meta", error="invalid_token"'})

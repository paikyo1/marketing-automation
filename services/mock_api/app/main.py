from contextlib import asynccontextmanager

from fastapi import FastAPI

from .config import get_settings
from .errors import register_error_handlers
from .routes import google_ads, health, mock_meta, mock_slack


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_settings()  # 시작 시점에 설정을 검증해 필수 환경변수가 없으면 바로 실패시킨다
    yield


app = FastAPI(
    title="Marketing Mock API (학습용)",
    version="0.1.0",
    description=(
        "광고 매체·자사몰 API를 흉내 낸 **학습용 가상 API**입니다. "
        "공식 Google Ads / Meta Marketing API를 복제한 것이 아니며, 모든 데이터는 결정적으로 생성된 가상 데이터입니다.\n\n"
        "인증이 필요한 엔드포인트는 우측 상단 **Authorize**에 `X-API-Key` 값을 넣고 호출하세요."
    ),
    lifespan=lifespan,
    openapi_tags=[
        {"name": "google-ads", "description": "Google Ads형 캠페인 성과 (중첩 구조, costMicros, int64 문자열)"},
        {"name": "health", "description": "서버 상태 확인"},
        {"name": "mock-meta", "description": "Mock 전용: 심어 둔 시나리오(정답지) 조회"},
        {"name": "mock-slack", "description": "Mock 전용: Slack Incoming Webhook 수신기와 받은 메시지 조회"},
    ],
)

register_error_handlers(app)
app.include_router(health.router)
app.include_router(google_ads.router)
app.include_router(mock_meta.router)
app.include_router(mock_slack.router)

"""헬스 체크.

인증 없이 열어 둔다. Docker healthcheck, 로드밸런서, n8n이 '서버가 살아 있는지'만
확인할 때 쓰므로 비밀값이 필요하면 안 되고, 민감한 정보도 내보내지 않는다.
"""

from fastapi import APIRouter, Depends

from ..config import Settings, get_settings
from ..data_generator.campaigns import DATA_START_DATE

router = APIRouter(tags=["health"])


@router.get("/health", summary="서버 상태 확인 (인증 불필요)")
def health(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "status": "ok",
        "service": "mock_api",
        "today_kst": settings.today_kst().isoformat(),
        "data_available_from": DATA_START_DATE.isoformat(),
        "data_available_to": settings.latest_available_date().isoformat(),
    }

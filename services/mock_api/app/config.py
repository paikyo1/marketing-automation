"""환경변수 기반 설정.

비밀값(API Key)은 코드에 두지 않고 환경변수로 주입한다.
- 로컬: uvicorn --env-file ../../.env
- Docker(Phase 2): docker-compose의 env_file / environment
"""

import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

# 한국은 서머타임이 없으므로 고정 오프셋으로 충분하다.
# (zoneinfo("Asia/Seoul")은 Windows에서 tzdata 패키지가 추가로 필요하다)
KST = timezone(timedelta(hours=9), name="KST")

MAX_RANGE_DAYS = 92  # 한 번에 조회할 수 있는 최대 기간


@dataclass(frozen=True)
class Settings:
    api_key: str
    data_seed: int
    today_override: date | None  # 테스트·데모용으로 '오늘'을 고정할 때 사용
    slack_webhook_token: str | None = None  # Mock Slack Webhook URL의 비밀 경로. 없으면 수신기 비활성
    meta_access_token: str | None = None  # Meta형 API의 Bearer 토큰. 없으면 Meta형 API는 항상 401

    def today_kst(self) -> date:
        return self.today_override or datetime.now(KST).date()

    def latest_available_date(self) -> date:
        """조회 가능한 마지막 날짜 = 어제(KST). 오늘 데이터는 아직 하루가 끝나지 않았다."""
        return self.today_kst() - timedelta(days=1)


@lru_cache
def get_settings() -> Settings:
    api_key = os.environ.get("MOCK_API_KEY", "").strip()
    if not api_key:
        # 기본값을 두지 않는다: 키 없이 서버가 뜨면 '인증 없는 API'가 되기 때문 (fail fast)
        raise RuntimeError("MOCK_API_KEY 환경변수가 설정되지 않았습니다. .env.example을 참고하세요.")
    today = os.environ.get("MOCK_TODAY")
    return Settings(
        api_key=api_key,
        data_seed=int(os.environ.get("MOCK_DATA_SEED", "42")),
        today_override=date.fromisoformat(today) if today else None,
        slack_webhook_token=os.environ.get("MOCK_SLACK_WEBHOOK_TOKEN", "").strip() or None,
        meta_access_token=os.environ.get("MOCK_META_ACCESS_TOKEN", "").strip() or None,
    )

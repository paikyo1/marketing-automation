import copy

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

# 실제 알림(2026-11-10 일반키워드_검색 광고비 +90%)과 같은 모양의 입력
SAMPLE = {
    "stat_date": "2026-11-10",
    "source": "google_ads",
    "channel_type": "SEARCH",
    "campaign_name": "일반키워드_검색",
    "baseline_period": ["2026-11-03", "2026-11-09"],
    "alerts": [{
        "metric": "spend", "label": "광고비", "direction": "up",
        "current_value": 737637.0, "baseline_value": 387787.71, "change_rate": 0.9022, "threshold": 0.5,
        "rule_summary": "일반키워드_검색 캠페인의 광고비가 직전 7일 일평균 대비 90% 증가했습니다 (387,788원 → 737,637원).",
        "check_items": ["예산·입찰가 설정 변경 이력", "CPM 상승(경쟁 심화) 여부", "의도한 증액인지 담당자 확인"],
        "significance": None,
    }],
    "current": {"cpa": 67057.91, "cpc": 1326.69, "ctr": 0.032522, "cvr": 0.019784, "roas": 1.031454,
                "spend": 737637.0, "clicks": 556, "conversions": 11.0, "impressions": 17096,
                "conversion_value": 760838.42},
    "baseline": {"cpa": 34801.46, "cpc": 752.99, "ctr": 0.034625, "cvr": 0.021637, "roas": 1.608721,
                 "spend": 387787.71, "clicks": 515.0, "conversions": 11.14, "impressions": 14873.86,
                 "conversion_value": 623842.30},
    "changes": {"cpa": 0.9269, "cpc": 0.7619, "ctr": -0.0607, "cvr": -0.0856, "roas": -0.3588,
                "spend": 0.9022, "clicks": 0.0796, "conversions": -0.0126, "conversion_value": 0.2196},
}


@pytest.fixture
def sample():
    return copy.deepcopy(SAMPLE)


@pytest.fixture
def env(monkeypatch):
    """환경변수를 바꾸고 설정 캐시를 비운다. 기본은 LLM 꺼짐·Key 없음."""
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "LLM_ENABLED", "LLM_PROVIDER", "LLM_MODEL", "LLM_EFFORT",
                 "LLM_TIMEOUT_SECONDS", "CODEX_HOME", "CODEX_BIN"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()

    def _set(**values):
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield _set
    get_settings.cache_clear()


@pytest.fixture
def client(env):
    return TestClient(app)

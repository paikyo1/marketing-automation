import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.routes import mock_faults

TEST_KEY = "test-key"
TODAY = "2026-12-08"  # '오늘'을 고정해 날짜에 따라 테스트 결과가 바뀌지 않게 한다
SLACK_TOKEN = "test-slack-token"
META_TOKEN = "test-meta-token"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MOCK_API_KEY", TEST_KEY)
    monkeypatch.setenv("MOCK_DATA_SEED", "42")
    monkeypatch.setenv("MOCK_TODAY", TODAY)
    monkeypatch.setenv("MOCK_SLACK_WEBHOOK_TOKEN", SLACK_TOKEN)
    monkeypatch.setenv("MOCK_META_ACCESS_TOKEN", META_TOKEN)
    get_settings.cache_clear()  # lru_cache에 남은 이전 설정 제거
    with TestClient(app) as c:  # with 블록이어야 lifespan(시작 시 설정 검증)이 실행된다
        yield c
    get_settings.cache_clear()
    mock_faults._faults.clear()  # 장애 주입 상태는 모듈 전역이라 테스트 사이에 비운다


@pytest.fixture
def auth():
    return {"X-API-Key": TEST_KEY}


@pytest.fixture
def meta_auth():
    return {"Authorization": f"Bearer {META_TOKEN}"}

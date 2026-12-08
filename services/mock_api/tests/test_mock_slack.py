"""Mock Slack Incoming Webhook 테스트."""

import pytest

from tests.conftest import SLACK_TOKEN

URL = f"/mock/slack/webhook/{SLACK_TOKEN}"


@pytest.fixture(autouse=True)
def _clear(client):
    client.delete("/mock/slack/messages")


def test_valid_message_returns_plain_ok(client):
    resp = client.post(URL, json={"text": "ROAS 하락 알림"})
    assert resp.status_code == 200
    assert resp.text == "ok"
    assert resp.headers["content-type"].startswith("text/plain")


def test_message_is_stored_newest_first(client):
    client.post(URL, json={"text": "첫 번째"})
    client.post(URL, json={"text": "두 번째", "blocks": [{"type": "section"}]})
    body = client.get("/mock/slack/messages").json()
    assert body["count"] == 2
    assert [m["text"] for m in body["messages"]] == ["두 번째", "첫 번째"]
    assert body["messages"][0]["blocks"] == [{"type": "section"}]


def test_blocks_without_text_is_accepted(client):
    assert client.post(URL, json={"blocks": [{"type": "divider"}]}).text == "ok"


def test_wrong_token_is_403_plain_text(client):
    resp = client.post("/mock/slack/webhook/wrong", json={"text": "x"})
    assert (resp.status_code, resp.text) == (403, "invalid_token")
    assert client.get("/mock/slack/messages").json()["count"] == 0


@pytest.mark.parametrize("kwargs, expected", [
    ({"json": {}}, "no_text"),
    ({"json": {"text": ""}}, "no_text"),
    ({"content": b"not json", "headers": {"content-type": "application/json"}}, "invalid_payload"),
    ({"json": ["list"]}, "invalid_payload"),
])
def test_bad_payload_is_400_plain_text(client, kwargs, expected):
    resp = client.post(URL, **kwargs)
    assert (resp.status_code, resp.text) == (400, expected)


def test_disabled_without_token(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.delenv("MOCK_SLACK_WEBHOOK_TOKEN")
    get_settings.cache_clear()
    resp = client.post(URL, json={"text": "x"})
    assert (resp.status_code, resp.text) == (404, "no_service")

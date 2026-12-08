"""Mock Slack Incoming Webhook 수신기.

실제 Slack Incoming Webhook의 동작을 흉내 낸다 (공식 구현의 복제가 아니다).
- URL 자체가 비밀값이다: https://hooks.slack.com/services/T.../B.../XXXX 의 마지막 부분처럼
  경로에 토큰이 들어가고, 별도 인증 헤더는 없다. URL이 유출되면 누구나 채널에 글을 쓸 수 있다.
- 요청: POST, JSON 본문에 text 또는 blocks 중 하나 이상.
- 응답: 성공 시 200 text/plain "ok". 실패 시에도 JSON이 아닌 평문 오류 코드(invalid_token, no_text ...).
  → 이 프로젝트의 Google형 API(JSON 오류 형식)와 다르다. 외부 서비스마다 오류 형식이 제각각이다.

받은 메시지는 메모리에 보관하고 GET /mock/slack/messages로 확인한다 (컨테이너 재시작 시 사라짐).
"""

import json
import logging
import secrets
from collections import deque
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse

from ..config import KST, Settings, get_settings

router = APIRouter(prefix="/mock/slack", tags=["mock-slack"])
log = logging.getLogger("uvicorn.error")

MAX_MESSAGES = 500
_messages: deque[dict] = deque(maxlen=MAX_MESSAGES)


def _plain(status: int, body: str) -> PlainTextResponse:
    return PlainTextResponse(body, status_code=status)


@router.post(
    "/webhook/{token}",
    summary="Slack Incoming Webhook 흉내 (URL 경로의 token이 비밀값)",
    response_class=PlainTextResponse,
    responses={200: {"content": {"text/plain": {"example": "ok"}}},
               400: {"content": {"text/plain": {"example": "no_text"}}},
               403: {"content": {"text/plain": {"example": "invalid_token"}}}},
)
async def receive_webhook(token: str, request: Request,
                          settings: Settings = Depends(get_settings)) -> PlainTextResponse:
    expected = settings.slack_webhook_token
    if not expected:
        return _plain(404, "no_service")
    if not secrets.compare_digest(token.encode(), expected.encode()):
        return _plain(403, "invalid_token")

    try:
        payload = json.loads(await request.body())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _plain(400, "invalid_payload")
    if not isinstance(payload, dict):
        return _plain(400, "invalid_payload")
    if not payload.get("text") and not payload.get("blocks"):
        return _plain(400, "no_text")

    message = {
        "received_at": datetime.now(KST).isoformat(timespec="seconds"),
        "text": payload.get("text"),
        "blocks": payload.get("blocks"),
    }
    _messages.append(message)
    log.info("[mock-slack] 메시지 수신: %s", (message["text"] or "")[:120].replace("\n", " "))
    return _plain(200, "ok")


@router.get("/messages", summary="받은 메시지 조회 (Mock 전용, 최신순)")
def list_messages(limit: int = Query(50, ge=1, le=MAX_MESSAGES)) -> dict:
    items = list(reversed(_messages))[:limit]
    return {"count": len(_messages), "messages": items}


@router.delete("/messages", summary="받은 메시지 비우기 (Mock 전용)")
def clear_messages() -> dict:
    n = len(_messages)
    _messages.clear()
    return {"cleared": n}

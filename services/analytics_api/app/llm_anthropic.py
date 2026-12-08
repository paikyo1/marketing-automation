"""Anthropic Claude (Messages API) 공급자.

client.messages.parse() 대신 create() + 직접 검증을 쓰는 이유:
  parse()는 JSON 검증에 실패하면 예외만 남기고 응답(usage)을 잃는다. 실패한 호출도 과금되므로
  토큰·비용을 기록하려면 응답을 먼저 받고, stop_reason을 확인한 뒤 검증해야 한다.
"""

import time

import anthropic

from .config import Settings
from .llm import SYSTEM_PROMPT, LLMFailure, build_user_message, price_for, validate_output
from .schemas import AnomalyInput, AnomalySummary

PROVIDER = "anthropic"

# USD / 1M tokens (입력, 출력). 2026-12 기준 Anthropic 1st-party 가격. 표에 없는 모델은 비용 0으로 기록
PRICES_PER_MTOK = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


def estimate_cost_usd(model: str, usage) -> float:
    price = price_for(model, PRICES_PER_MTOK)
    if price is None:
        return 0.0
    in_price, out_price = price
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cost = (usage.input_tokens * in_price
            + cache_write * in_price * 1.25      # 캐시 쓰기(5분 TTL)는 입력 단가의 1.25배
            + cache_read * in_price * 0.10       # 캐시 읽기는 0.1배
            + usage.output_tokens * out_price) / 1_000_000
    return round(cost, 6)


def _usage_fields(message, latency_ms: int) -> dict:
    usage = message.usage
    return {
        "model": message.model,
        "input_tokens": usage.input_tokens + (usage.cache_creation_input_tokens or 0) + (usage.cache_read_input_tokens or 0),
        "output_tokens": usage.output_tokens,
        "cost_usd": estimate_cost_usd(message.model, usage),
        "latency_ms": latency_ms,
        "request_id": getattr(message, "_request_id", None),
    }


def call(data: AnomalyInput, settings: Settings, client=None) -> tuple[AnomalySummary, dict]:
    # api_key를 명시한다: 생략하면 SDK가 호스트의 다른 인증(ant auth 프로필 등)을 찾아 쓸 수 있다
    client = client or anthropic.Anthropic(api_key=settings.api_key,
                                           timeout=settings.llm_timeout_seconds, max_retries=2)
    started = time.monotonic()
    try:
        message = client.beta.messages.create(
            model=settings.llm_model,
            max_tokens=settings.llm_max_tokens,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_user_message(data)}],
            output_config={
                "effort": settings.llm_effort,
                # 응답을 이 JSON 스키마로 강제한다 (Pydantic 모델 → API가 받는 형식으로 변환)
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(AnomalySummary)},
            },
            # 정책상 거절(refusal) 시 서버가 같은 요청을 대체 모델로 다시 실행한다
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    # 구체적인 예외부터 잡는다. SDK가 429·5xx·연결 오류는 max_retries만큼 이미 재시도한 뒤다
    except anthropic.AuthenticationError as e:
        raise LLMFailure("auth_error") from e
    except anthropic.PermissionDeniedError as e:
        raise LLMFailure("permission_denied") from e
    except anthropic.NotFoundError as e:
        raise LLMFailure("model_not_found") from e
    except anthropic.RateLimitError as e:
        raise LLMFailure("rate_limited") from e
    except anthropic.BadRequestError as e:
        raise LLMFailure("bad_request") from e
    except anthropic.APIStatusError as e:
        raise LLMFailure(f"api_error_{e.status_code}") from e
    except anthropic.APITimeoutError as e:
        raise LLMFailure("timeout") from e
    except anthropic.APIConnectionError as e:
        raise LLMFailure("connection_error") from e

    usage = _usage_fields(message, int((time.monotonic() - started) * 1000))

    # 응답 본문을 읽기 전에 왜 멈췄는지부터 확인한다
    if message.stop_reason == "refusal":
        raise LLMFailure("refusal", usage)
    if message.stop_reason == "max_tokens":
        raise LLMFailure("max_tokens", usage)

    text = next((b.text for b in message.content if b.type == "text"), None)
    return validate_output(text, usage), usage

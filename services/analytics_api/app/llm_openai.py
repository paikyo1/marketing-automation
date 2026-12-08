"""OpenAI (Responses API) 공급자.

Claude 공급자와 흐름은 같고 '모양'만 다르다.
| 개념            | Anthropic Messages API            | OpenAI Responses API                         |
|-----------------|-----------------------------------|----------------------------------------------|
| 시스템 프롬프트 | system=                           | instructions=                                |
| 응답 형식 강제  | output_config.format (json_schema)| text.format (json_schema, name, strict=True) |
| 생각 깊이       | output_config.effort              | reasoning.effort                             |
| 길이 상한       | max_tokens                        | max_output_tokens                            |
| 잘림            | stop_reason == "max_tokens"       | status == "incomplete" (+ incomplete_details)|
| 거절            | stop_reason == "refusal"          | 출력 메시지 안의 "refusal" 조각              |
| 사고 토큰       | output_tokens에 포함              | output_tokens에 포함 (reasoning_tokens 별도) |

client.responses.parse() 대신 create() + 직접 검증을 쓰는 이유는 Claude와 같다:
잘린 JSON을 parse()가 검증하다 예외를 던지면 응답의 usage(과금된 토큰)를 잃는다.
"""

import time

import openai

from .config import Settings
from .llm import (SYSTEM_PROMPT, LLMFailure, build_user_message, price_for, strict_json_schema,
                  validate_output)
from .schemas import AnomalyInput, AnomalySummary

PROVIDER = "openai"

# USD / 1M tokens (입력, 캐시된 입력, 출력). 2026-12 기준 Standard 등급, 입력 272K 이하 가격.
# 표에 없는 모델은 비용 0으로 기록하고 토큰 수만 남긴다
PRICES_PER_MTOK = {
    "gpt-6.2-astra": (8.00, 0.40, 40.00),
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-5.3-codex": (1.75, 0.175, 14.00),
}

INCOMPLETE_REASONS = {"max_output_tokens": "max_tokens", "content_filter": "refusal"}


def estimate_cost_usd(model: str, usage) -> float:
    price = price_for(model, PRICES_PER_MTOK)
    if price is None or usage is None:
        return 0.0
    in_price, cached_price, out_price = price
    cached = (usage.input_tokens_details.cached_tokens or 0) if usage.input_tokens_details else 0
    cost = ((usage.input_tokens - cached) * in_price
            + cached * cached_price               # 자동 프롬프트 캐시에 맞은 입력은 싸다
            + usage.output_tokens * out_price) / 1_000_000
    return round(cost, 6)


def _usage_fields(response, latency_ms: int) -> dict:
    usage = response.usage
    return {
        "model": response.model,
        "input_tokens": usage.input_tokens if usage else 0,
        "output_tokens": usage.output_tokens if usage else 0,   # 사고(reasoning) 토큰 포함
        "cost_usd": estimate_cost_usd(response.model, usage),
        "latency_ms": latency_ms,
        "request_id": getattr(response, "_request_id", None),
    }


def _refused(response) -> bool:
    for item in response.output or []:
        if item.type == "message":
            if any(part.type == "refusal" for part in item.content):
                return True
    return False


def call(data: AnomalyInput, settings: Settings, client=None) -> tuple[AnomalySummary, dict]:
    # api_key를 명시한다: 생략하면 SDK가 OPENAI_API_KEY 등 다른 곳의 인증을 찾아 쓸 수 있다
    client = client or openai.OpenAI(api_key=settings.api_key,
                                     timeout=settings.llm_timeout_seconds, max_retries=2)
    started = time.monotonic()
    try:
        response = client.responses.create(
            model=settings.llm_model,
            instructions=SYSTEM_PROMPT,
            input=build_user_message(data),
            max_output_tokens=settings.llm_max_tokens,
            reasoning={"effort": settings.llm_effort},
            # 응답을 이 JSON 스키마로 강제한다. strict=True면 스키마에 맞지 않는 JSON은 생성되지 않는다
            text={"format": {"type": "json_schema", "name": "anomaly_summary",
                             "schema": strict_json_schema(AnomalySummary), "strict": True}},
            # 데이터 최소화: 응답을 OpenAI 쪽에 보관하지 않는다 (기본값은 보관. 대화 이어 가기에 쓰는 기능)
            store=False,
        )
    # 구체적인 예외부터 잡는다. SDK가 429·5xx·연결 오류는 max_retries만큼 이미 재시도한 뒤다
    except openai.AuthenticationError as e:
        raise LLMFailure("auth_error") from e
    except openai.PermissionDeniedError as e:
        raise LLMFailure("permission_denied") from e
    except openai.NotFoundError as e:
        raise LLMFailure("model_not_found") from e
    except openai.RateLimitError as e:
        # 429는 두 종류다: 잠시 뒤 풀리는 속도 제한, 그리고 크레딧·결제 한도 소진(기다려도 안 풀림)
        raise LLMFailure("insufficient_quota" if e.code == "insufficient_quota" else "rate_limited") from e
    except openai.BadRequestError as e:
        raise LLMFailure("bad_request") from e
    except openai.APIStatusError as e:
        raise LLMFailure(f"api_error_{e.status_code}") from e
    except openai.APITimeoutError as e:
        raise LLMFailure("timeout") from e
    except openai.APIConnectionError as e:
        raise LLMFailure("connection_error") from e

    usage = _usage_fields(response, int((time.monotonic() - started) * 1000))

    # 응답 본문을 읽기 전에 왜 끝났는지부터 확인한다
    if response.status == "incomplete":
        reason = response.incomplete_details.reason if response.incomplete_details else None
        raise LLMFailure(INCOMPLETE_REASONS.get(reason, f"incomplete_{reason}"), usage)
    if _refused(response):
        raise LLMFailure("refusal", usage)
    if response.status != "completed":
        raise LLMFailure(f"status_{response.status}", usage)

    return validate_output(response.output_text, usage), usage

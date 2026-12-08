"""OpenAI(Responses API) 공급자 단위 테스트. 가짜 클라이언트만 쓴다 (실제 호출·과금 없음)."""

import json
from types import SimpleNamespace

import httpx2
import openai
import pytest

from app.config import get_settings
from app.llm import LLMFailure, strict_json_schema, summarize_with_llm
from app.llm_openai import estimate_cost_usd
from app.schemas import AnomalyInput, AnomalySummary

from .test_summaries import GOOD_OUTPUT


class FakeResponses:
    def __init__(self, result):
        self.result, self.calls = result, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def fake_client(result):
    responses = FakeResponses(result)
    return SimpleNamespace(responses=responses), responses


def fake_response(text="", status="completed", refusal=False, incomplete=None, model="gpt-6.2-sol-2026-10-01",
                  input_tokens=2000, cached=0, output_tokens=1200):
    part = SimpleNamespace(type="refusal", refusal="거절") if refusal else SimpleNamespace(type="output_text", text=text)
    usage = SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                            input_tokens_details=SimpleNamespace(cached_tokens=cached),
                            output_tokens_details=SimpleNamespace(reasoning_tokens=500))
    resp = SimpleNamespace(
        status=status, model=model, usage=usage,
        incomplete_details=SimpleNamespace(reason=incomplete) if incomplete else None,
        output=[SimpleNamespace(type="reasoning"), SimpleNamespace(type="message", content=[part])],
        output_text="" if refusal else text,
    )
    resp._request_id = "req_openai_test"
    return resp


def status_error(cls, code, body=None):
    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    return cls("error", response=httpx2.Response(code, request=request), body=body)


@pytest.fixture
def settings(env):
    env(LLM_ENABLED="true", OPENAI_API_KEY="sk-test-not-real")
    return get_settings()


@pytest.fixture
def data(sample):
    return AnomalyInput.model_validate(sample)


def test_success_request_shape_and_meta(settings, data):
    client, responses = fake_client(fake_response(json.dumps(GOOD_OUTPUT, ensure_ascii=False)))
    summary, meta = summarize_with_llm(data, settings, client)

    assert len(summary.hypotheses) == 3
    assert meta.source == "llm" and meta.provider == "openai"
    assert meta.model == "gpt-6.2-sol-2026-10-01"            # 실제 응답한 스냅샷 이름을 기록
    assert meta.cost_usd == pytest.approx((2000 * 2.00 + 1200 * 10.00) / 1_000_000)
    assert meta.request_id == "req_openai_test"

    call = responses.calls[0]
    assert call["model"] == "gpt-6.2-sol"
    assert call["reasoning"] == {"effort": "medium"}
    assert call["store"] is False                             # OpenAI 쪽에 응답을 보관하지 않음
    fmt = call["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert "<anomaly_input>" in call["input"] and "account_id" not in call["input"]


@pytest.mark.parametrize("response, reason", [
    (fake_response(refusal=True), "refusal"),
    (fake_response('{"summary": "잘', status="incomplete", incomplete="max_output_tokens"), "max_tokens"),
    (fake_response("", status="incomplete", incomplete="content_filter"), "refusal"),
    (fake_response('{"summary": "필드 누락"}'), "invalid_output"),
    (fake_response("", status="failed"), "status_failed"),
])
def test_bad_responses_keep_usage(settings, data, response, reason):
    client, _ = fake_client(response)
    with pytest.raises(LLMFailure) as e:
        summarize_with_llm(data, settings, client)
    assert e.value.reason == reason
    assert e.value.usage["output_tokens"] == 1200


@pytest.mark.parametrize("error, reason", [
    (status_error(openai.AuthenticationError, 401), "auth_error"),
    (status_error(openai.NotFoundError, 404), "model_not_found"),
    (status_error(openai.RateLimitError, 429, {"code": "rate_limit_exceeded"}), "rate_limited"),
    (status_error(openai.RateLimitError, 429, {"code": "insufficient_quota"}), "insufficient_quota"),
    (status_error(openai.InternalServerError, 500), "api_error_500"),
    (openai.APITimeoutError(request=httpx2.Request("POST", "https://api.openai.com")), "timeout"),
    (openai.APIConnectionError(request=httpx2.Request("POST", "https://api.openai.com")), "connection_error"),
])
def test_api_errors_map_to_reason(settings, data, error, reason):
    client, _ = fake_client(error)
    with pytest.raises(LLMFailure) as e:
        summarize_with_llm(data, settings, client)
    assert e.value.reason == reason


def test_strict_schema_matches_sdk_helper():
    # 직접 만든 변환이 OpenAI SDK 내부 변환(parse()가 쓰는 것)과 같은 스키마를 만드는지 교차 확인
    from openai.lib._parsing._responses import type_to_text_format_param
    assert strict_json_schema(AnomalySummary) == type_to_text_format_param(AnomalySummary)["schema"]


def test_cached_input_is_cheaper():
    usage = SimpleNamespace(input_tokens=2000, output_tokens=0,
                            input_tokens_details=SimpleNamespace(cached_tokens=1000))
    assert estimate_cost_usd("gpt-6.2-sol", usage) == pytest.approx((1000 * 2.00 + 1000 * 0.10) / 1_000_000)
    assert estimate_cost_usd("unknown-model", usage) == 0.0

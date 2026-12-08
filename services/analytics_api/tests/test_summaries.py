"""analytics_api 단위 테스트 (공통 + Anthropic 공급자). 실제 LLM을 호출하지 않는다 (가짜 클라이언트 주입)."""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from app import main
from app.config import get_settings
from app.llm import LLMFailure, build_user_message, input_hash, summarize_with_llm
from app.llm_anthropic import estimate_cost_usd
from app.schemas import AnomalyInput
from app.template import build_template_summary

URL = "/v1/anomaly-summaries"

GOOD_OUTPUT = {
    "summary": "일반키워드_검색 캠페인의 광고비가 90% 늘었지만 전환은 거의 그대로였습니다.",
    "observations": ["광고비 387,788원 → 737,637원 (+90%)", "CPC +76%", "전환 -1%"],
    "hypotheses": [
        {"hypothesis": "입찰가가 올랐을 수 있습니다.", "evidence": "CPC +76%, 클릭 +8%", "confidence": "medium"},
        {"hypothesis": "h2", "evidence": "e2", "confidence": "low"},
        {"hypothesis": "h3", "evidence": "e3", "confidence": "low"},
        {"hypothesis": "h4 (상한 초과분)", "evidence": "e4", "confidence": "low"},
    ],
    "metrics_to_check": ["경매 통계(노출 점유율)"],
    "recommended_checks": ["입찰 전략 변경 이력 확인"],
}


class FakeMessages:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def fake_client(result):
    messages = FakeMessages(result)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def fake_message(text, stop_reason="end_turn", model="claude-opus-5-5", input_tokens=1500, output_tokens=900):
    usage = SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                            cache_creation_input_tokens=0, cache_read_input_tokens=0)
    msg = SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking=""),
                                   SimpleNamespace(type="text", text=text)],
                          stop_reason=stop_reason, model=model, usage=usage)
    msg._request_id = "req_test"
    return msg


def status_error(cls, code):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("error", response=httpx2.Response(code, request=request), body=None)


def llm_settings(env):
    env(LLM_ENABLED="true", LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="sk-test-not-real")
    return get_settings()


# ---------------------------------------------------------------- Key 없이 동작 (템플릿)


def test_no_key_returns_template(client, sample):
    r = client.post(URL, json=sample)
    assert r.status_code == 200
    body = r.json()
    assert body["meta"]["source"] == "template"
    assert body["meta"]["fallback_reason"] == "disabled"
    assert body["meta"]["cost_usd"] == 0
    assert body["summary"]["summary"].startswith("일반키워드_검색 캠페인의 광고비가")
    assert "예산·입찰가 설정 변경 이력" in body["summary"]["recommended_checks"]


def test_enabled_without_key_returns_template(client, env, sample):
    env(LLM_ENABLED="true")
    assert client.post(URL, json=sample).json()["meta"]["fallback_reason"] == "no_api_key"


def test_template_content(sample):
    s = build_template_summary(AnomalyInput.model_validate(sample))
    assert s.observations[0] == "광고비: 387,788원 → 737,637원 (+90%)"
    # 알림 지표(spend)를 뺀 나머지 중 변화가 큰 순서: CPA +93%, CPC +76%, ROAS -36%
    assert s.metrics_to_check == ["CPA (+93%)", "CPC (+76%)", "ROAS (-36%)"]
    assert all(h.confidence == "low" for h in s.hypotheses)


def test_health_never_exposes_key(client, env):
    env(LLM_ENABLED="true", OPENAI_API_KEY="sk-secret-value")
    body = client.get("/health").json()
    assert body["llm_provider"] == "openai" and body["llm_model"] == "gpt-6.2-sol"
    assert body["llm_key_configured"] is True
    assert "sk-secret-value" not in json.dumps(body)


# ---------------------------------------------------------------- 화이트리스트


@pytest.mark.parametrize("path, extra", [
    ((), {"account_id": "1234567890"}),                       # 최상위 필드 추가
    (("alerts", 0), {"customer_email": "a@example.com"}),     # 중첩 필드 추가
])
def test_unknown_fields_rejected(client, sample, path, extra):
    target = sample
    for p in path:
        target = target[p]
    target.update(extra)
    assert client.post(URL, json=sample).status_code == 422


def test_unknown_metric_key_rejected(client, sample):
    sample["current"]["user_id"] = 1
    assert client.post(URL, json=sample).status_code == 422


def test_prompt_contains_only_whitelisted_input(sample):
    data = AnomalyInput.model_validate(sample)
    msg = build_user_message(data)
    sent = json.loads(msg.split("<anomaly_input>")[1].split("</anomaly_input>")[0])
    assert set(sent) == set(AnomalyInput.model_fields)
    assert "account_id" not in msg and "campaign_id" not in msg


def test_input_hash_is_stable(sample):
    a = input_hash(AnomalyInput.model_validate(sample))
    # dict 키 순서가 달라도 같은 내용이면 같은 해시 (sort_keys)
    reordered = dict(reversed(list(sample.items())))
    assert a == input_hash(AnomalyInput.model_validate(reordered))
    sample["alerts"][0]["change_rate"] = 0.95
    assert a != input_hash(AnomalyInput.model_validate(sample))  # 내용이 바뀌면 해시도 바뀐다
    assert len(a) == 64


# ---------------------------------------------------------------- LLM 경로 (가짜 클라이언트)


def test_llm_success_parses_and_trims(env, sample):
    settings = llm_settings(env)
    client, messages = fake_client(fake_message(json.dumps(GOOD_OUTPUT, ensure_ascii=False)))
    summary, meta = summarize_with_llm(AnomalyInput.model_validate(sample), settings, client)

    assert summary.summary == GOOD_OUTPUT["summary"]
    assert len(summary.hypotheses) == 3                     # 4개 → 상한 3개로 자름
    assert meta.source == "llm" and meta.model == "claude-opus-5-5"
    assert meta.input_tokens == 1500 and meta.output_tokens == 900
    assert meta.cost_usd == pytest.approx((1500 * 4 + 900 * 20) / 1_000_000)
    assert meta.request_id == "req_test"

    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["output_config"]["effort"] == "medium"
    assert call["fallbacks"] == "default"
    assert "thinking" not in call and "temperature" not in call


@pytest.mark.parametrize("message, reason", [
    (fake_message("", stop_reason="refusal"), "refusal"),
    (fake_message('{"summary": "잘린', stop_reason="max_tokens"), "max_tokens"),
    (fake_message('{"summary": "필드 누락"}'), "invalid_output"),
    (fake_message("not json"), "invalid_output"),
])
def test_bad_responses_keep_usage(env, sample, message, reason):
    client, _ = fake_client(message)
    with pytest.raises(LLMFailure) as e:
        summarize_with_llm(AnomalyInput.model_validate(sample), llm_settings(env), client)
    assert e.value.reason == reason
    assert e.value.usage["output_tokens"] == 900            # 실패해도 과금된 토큰은 기록 대상


@pytest.mark.parametrize("error, reason", [
    (status_error(anthropic.AuthenticationError, 401), "auth_error"),
    (status_error(anthropic.RateLimitError, 429), "rate_limited"),
    (status_error(anthropic.InternalServerError, 500), "api_error_500"),
    (anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com")), "timeout"),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")), "connection_error"),
])
def test_api_errors_map_to_reason(env, sample, error, reason):
    client, _ = fake_client(error)
    with pytest.raises(LLMFailure) as e:
        summarize_with_llm(AnomalyInput.model_validate(sample), llm_settings(env), client)
    assert e.value.reason == reason


def test_endpoint_falls_back_on_llm_failure(client, env, sample, monkeypatch):
    env(LLM_ENABLED="true", OPENAI_API_KEY="sk-test-not-real")

    def boom(data, settings):
        raise LLMFailure("rate_limited", {"model": "gpt-6.2-sol", "input_tokens": 10, "output_tokens": 0,
                                          "cost_usd": 0.00004, "latency_ms": 5, "request_id": None})

    monkeypatch.setattr(main, "summarize_with_llm", boom)
    body = client.post(URL, json=sample).json()
    assert body["meta"]["source"] == "template"
    assert body["meta"]["fallback_reason"] == "rate_limited"
    assert body["meta"]["input_tokens"] == 10              # 실패 호출의 토큰도 응답에 남긴다
    assert body["meta"]["provider"] == "openai"
    assert body["summary"]["recommended_checks"]


def test_cost_unknown_model_is_zero():
    usage = SimpleNamespace(input_tokens=100, output_tokens=100, cache_creation_input_tokens=0,
                            cache_read_input_tokens=0)
    assert estimate_cost_usd("unknown-model", usage) == 0.0


def test_other_provider_key_is_not_used(client, env, sample):
    # OpenAI가 선택됐는데 Anthropic Key만 있으면 → Key 없음으로 보고 호출하지 않는다
    env(LLM_ENABLED="true", ANTHROPIC_API_KEY="sk-test-not-real")
    assert client.post(URL, json=sample).json()["meta"]["fallback_reason"] == "no_api_key"


def test_unknown_provider_rejected(env):
    env(LLM_PROVIDER="gemini")
    with pytest.raises(ValueError):
        get_settings()

"""Codex CLI 공급자 단위 테스트. 가짜 subprocess.run만 쓴다 (codex 실행·구독 한도 차감 없음)."""

import json
import subprocess
from pathlib import Path

import pytest

from app import config
from app.config import get_settings
from app.llm import LLMFailure, summarize_with_llm
from app.llm_codex import build_command, classify_failure, parse_events
from app.schemas import AnomalyInput

from .test_summaries import GOOD_OUTPUT

URL = "/v1/anomaly-summaries"
THREAD_ID = "01a254c3-0000-7000-8000-000000000000"


def events(*items, usage=None, failed=None):
    lines = [{"type": "thread.started", "thread_id": THREAD_ID}, {"type": "turn.started"}]
    # 회복 가능한 오류 이벤트·오류 항목은 실패로 보지 않아야 한다
    lines.append({"type": "error", "message": "Reconnecting... 1/5"})
    lines.append({"type": "item.completed", "item": {"id": "item_0", "type": "error", "message": "Code Mode is unavailable"}})
    lines += [{"type": "item.completed", "item": {"id": f"item_{i + 1}", "type": "agent_message", "text": t}}
              for i, t in enumerate(items)]
    if failed is not None:
        lines.append({"type": "turn.failed", "error": {"message": failed}})
    elif usage is not None:
        lines.append({"type": "turn.completed", "usage": usage})
    return "WARNING: 비 JSON 줄도 섞여 나온다\n" + "\n".join(json.dumps(x, ensure_ascii=False) for x in lines)


USAGE = {"input_tokens": 9000, "cached_input_tokens": 3000, "output_tokens": 800, "reasoning_output_tokens": 300}


class FakeRun:
    """subprocess.run 대역. 호출 인자를 기록하고, -o 파일에 '마지막 메시지'를 써 준다."""

    def __init__(self, output=None, stdout="", returncode=0, stderr="", raises=None):
        self.output, self.stdout, self.returncode, self.stderr, self.raises = output, stdout, returncode, stderr, raises
        self.calls = []

    def __call__(self, cmd, **kwargs):
        schema = json.loads(Path(cmd[cmd.index("--output-schema") + 1]).read_text(encoding="utf-8"))
        self.calls.append({"cmd": cmd, "schema": schema, **kwargs})
        if self.raises:
            raise self.raises
        if self.output is not None:
            Path(cmd[cmd.index("-o") + 1]).write_text(self.output, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, self.returncode, self.stdout, self.stderr)


GOOD = json.dumps(GOOD_OUTPUT, ensure_ascii=False)


@pytest.fixture
def settings(env, tmp_path, monkeypatch):
    (tmp_path / "auth.json").write_text("{}", encoding="utf-8")    # 가짜 로그인 파일 (내용은 읽지 않는다)
    monkeypatch.setattr(config.shutil, "which", lambda name: f"/usr/local/bin/{name}")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("DATABASE_PASSWORD", "should-not-leak")
    env(LLM_ENABLED="true", LLM_PROVIDER="codex", CODEX_HOME=str(tmp_path))
    return get_settings()


def run(sample, settings, fake):
    return summarize_with_llm(AnomalyInput.model_validate(sample), settings, fake)


def test_success_records_usage_without_cost(sample, settings):
    fake = FakeRun(output=GOOD, stdout=events(GOOD, usage=USAGE))
    summary, meta = run(sample, settings, fake)

    assert summary.summary == GOOD_OUTPUT["summary"] and len(summary.hypotheses) == 3
    assert meta.source == "llm" and meta.provider == "codex" and meta.model == "gpt-6.2-sol"
    assert (meta.input_tokens, meta.output_tokens, meta.cost_usd) == (9000, 800, 0.0)   # 구독 → 비용 0
    assert meta.request_id == THREAD_ID


def test_command_is_locked_down(sample, settings):
    fake = FakeRun(output=GOOD, stdout=events(usage=USAGE))
    run(sample, settings, fake)
    call = fake.calls[0]
    cmd = call["cmd"]

    assert cmd[:2] == ["codex", "exec"] and cmd[-1] == "-"
    for flag in ("--json", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config"):
        assert flag in cmd
    assert cmd[cmd.index("--sandbox") + 1] == "read-only"
    assert cmd[cmd.index("-m") + 1] == "gpt-6.2-sol"
    assert 'model_reasoning_effort="medium"' in cmd and 'approval_policy="never"' in cmd
    disabled = {cmd[i + 1] for i, x in enumerate(cmd) if x == "--disable"}
    assert {"shell_tool", "unified_exec", "browser_use", "computer_use"} <= disabled
    # 출력 스키마는 엄격 모드 (모든 객체 additionalProperties: false)
    assert call["schema"]["additionalProperties"] is False
    assert call["timeout"] == 100.0
    # 프롬프트는 stdin으로, 화이트리스트 입력만 들어 있다
    assert "<anomaly_input>" in call["input"] and "일반키워드_검색" in call["input"]


def test_child_env_is_minimal(sample, settings):
    fake = FakeRun(output=GOOD, stdout=events(usage=USAGE))
    run(sample, settings, fake)
    env = fake.calls[0]["env"]

    assert env["CODEX_HOME"] == settings.codex_home
    assert "OPENAI_API_KEY" not in env and "DATABASE_PASSWORD" not in env and "CODEX_API_KEY" not in env


def test_falls_back_to_agent_message_when_output_file_missing(sample, settings):
    summary, _ = run(sample, settings, FakeRun(output=None, stdout=events(GOOD, usage=USAGE)))
    assert summary.summary == GOOD_OUTPUT["summary"]


@pytest.mark.parametrize("message, reason", [
    ("You've hit your usage limit. Upgrade to Pro or try again later.", "usage_limit"),
    ("unexpected status 429 Too Many Requests: rate limit reached", "rate_limited"),
    ("unexpected status 401 Unauthorized", "auth_error"),
    ("Your access token could not be refreshed. Please log in again.", "auth_error"),
    ("The 'gpt-x' model is not supported when using Codex with a ChatGPT account.", "model_not_found"),
    ("stream disconnected before completion", "cli_error"),
])
def test_classify_failure(message, reason):
    assert classify_failure(message) == reason


def test_turn_failed_keeps_thread_id(sample, settings):
    fake = FakeRun(stdout=events(failed="You've hit your usage limit."), returncode=1)
    with pytest.raises(LLMFailure) as e:
        run(sample, settings, fake)
    assert e.value.reason == "usage_limit" and e.value.usage["request_id"] == THREAD_ID


@pytest.mark.parametrize("fake, reason", [
    (FakeRun(raises=subprocess.TimeoutExpired("codex", 100)), "timeout"),
    (FakeRun(raises=FileNotFoundError("codex")), "codex_not_installed"),
    (FakeRun(stdout="", returncode=2), "cli_exit_2"),
    (FakeRun(output=GOOD, stdout=events()), "incomplete"),               # turn.completed 없이 끝남
    (FakeRun(output="{\"summary\": \"잘린 JSON", stdout=events(usage=USAGE)), "invalid_output"),
    (FakeRun(output="", stdout=events(usage=USAGE)), "empty_output"),
])
def test_failures(sample, settings, fake, reason):
    with pytest.raises(LLMFailure) as e:
        run(sample, settings, fake)
    assert e.value.reason == reason


def test_invalid_output_still_records_tokens(sample, settings):
    with pytest.raises(LLMFailure) as e:
        run(sample, settings, FakeRun(output="not json", stdout=events(usage=USAGE)))
    assert e.value.usage["input_tokens"] == 9000 and e.value.usage["cost_usd"] == 0.0


def test_parse_events_ignores_noise():
    usage, failures, thread_id, last = parse_events(events("첫 답", "마지막 답", usage=USAGE))
    assert usage == USAGE and failures == [] and thread_id == THREAD_ID and last == "마지막 답"


def test_build_command_uses_configured_model(env, tmp_path):
    env(LLM_PROVIDER="codex", LLM_MODEL="gpt-6-luna", LLM_EFFORT="low", CODEX_BIN="/opt/codex")
    cmd = build_command(get_settings(), tmp_path, tmp_path / "s.json", tmp_path / "o.json")
    assert cmd[0] == "/opt/codex" and cmd[cmd.index("-m") + 1] == "gpt-6-luna"
    assert 'model_reasoning_effort="low"' in cmd


# --- 엔드포인트: 준비 상태 확인과 템플릿 대체 -------------------------------------

def test_not_logged_in_returns_template(client, env, sample, tmp_path, monkeypatch):
    monkeypatch.setattr(config.shutil, "which", lambda name: "/usr/local/bin/codex")
    env(LLM_ENABLED="true", LLM_PROVIDER="codex", CODEX_HOME=str(tmp_path))     # auth.json 없음
    body = client.post(URL, json=sample).json()
    assert body["meta"]["source"] == "template" and body["meta"]["fallback_reason"] == "codex_not_logged_in"
    assert client.get("/health").json()["llm_key_configured"] is False


def test_not_installed_returns_template(client, env, sample, tmp_path, monkeypatch):
    monkeypatch.setattr(config.shutil, "which", lambda name: None)
    (tmp_path / "auth.json").write_text("{}", encoding="utf-8")
    env(LLM_ENABLED="true", LLM_PROVIDER="codex", CODEX_HOME=str(tmp_path))
    assert client.post(URL, json=sample).json()["meta"]["fallback_reason"] == "codex_not_installed"


def test_endpoint_uses_codex_and_falls_back(client, settings, sample, monkeypatch):
    health = client.get("/health").json()
    assert health["llm_provider"] == "codex" and health["llm_key_configured"] is True

    fake = FakeRun(stdout=events(failed="You've hit your usage limit."), returncode=1)
    monkeypatch.setattr(subprocess, "run", fake)
    meta = client.post(URL, json=sample).json()["meta"]
    assert meta["source"] == "template" and meta["fallback_reason"] == "usage_limit"
    assert meta["provider"] == "codex" and meta["cost_usd"] == 0.0

    monkeypatch.setattr(subprocess, "run", FakeRun(output=GOOD, stdout=events(usage=USAGE)))
    meta = client.post(URL, json=sample).json()["meta"]
    assert meta["source"] == "llm" and meta["provider"] == "codex"

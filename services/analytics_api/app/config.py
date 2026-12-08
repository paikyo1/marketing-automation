"""환경변수 설정. LLM은 두 조건이 모두 맞을 때만 호출한다.

1) LLM_ENABLED=true  (사용자가 비용·데이터 전송에 동의하고 직접 켠 경우)
2) 선택한 공급자(LLM_PROVIDER)의 인증 정보가 있음
   - openai / anthropic: API Key 환경변수가 비어 있지 않음
   - codex: Codex CLI가 설치돼 있고 CODEX_HOME에 로그인 파일(auth.json)이 있음
     (파일이 '있는지'만 본다. 내용은 읽지 않는다 = 구독 계정의 비밀번호와 같은 값)

둘 중 하나라도 아니면 템플릿 요약만 쓴다 → Key 없이도 전체 흐름이 동작한다.
"""

import os
import shutil
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# 공급자별 기본 모델. LLM_MODEL로 바꿀 수 있다
DEFAULT_MODELS = {
    "openai": "gpt-6.2-sol",          # OpenAI가 "일상 업무용"으로 권장하는 범용 모델
    "anthropic": "claude-opus-5-5",
    "codex": "gpt-6.2-sol",           # ChatGPT 로그인으로 Codex에서 쓸 수 있는 모델 중 하나
}
# API Key로 인증하는 공급자만. codex는 Key 대신 `codex login`으로 만든 로그인 파일을 쓴다
API_KEY_ENV = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
# 공급자별 기본 제한 시간(초). codex exec는 에이전트를 띄우는 시간이 더해져 API 직접 호출보다 느리다.
# n8n의 'AI 요약 요청' 제한(120초)보다 짧아야 템플릿 대체가 n8n 쪽 시간 초과보다 먼저 일어난다
DEFAULT_TIMEOUTS = {"openai": 60.0, "anthropic": 60.0, "codex": 100.0}


@dataclass(frozen=True)
class Settings:
    llm_enabled: bool
    llm_provider: str
    api_key: str            # 선택한 공급자의 Key (다른 공급자의 Key는 읽지 않는다)
    llm_model: str
    llm_effort: str
    llm_max_tokens: int
    llm_timeout_seconds: float
    codex_bin: str = "codex"
    codex_home: str = ""

    def credentials_configured(self) -> bool:
        """선택한 공급자로 호출할 준비가 됐는가. 값은 돌려주지 않고 있는지만 본다.

        codex 로그인은 컨테이너가 떠 있는 동안 바뀔 수 있어서(codex login) 매번 파일을 확인한다.
        """
        if self.llm_provider == "codex":
            return shutil.which(self.codex_bin) is not None and (Path(self.codex_home) / "auth.json").is_file()
        return bool(self.api_key)

    @property
    def llm_ready(self) -> bool:
        return self.llm_enabled and self.credentials_configured()

    @property
    def missing_credentials_reason(self) -> str:
        """인증 정보가 없을 때 템플릿 meta.fallback_reason에 남길 코드."""
        if self.llm_provider != "codex":
            return "no_api_key"
        if shutil.which(self.codex_bin) is None:
            return "codex_not_installed"
        return "codex_not_logged_in"


@lru_cache
def get_settings() -> Settings:
    provider = os.getenv("LLM_PROVIDER", "openai").strip().lower()
    if provider not in DEFAULT_MODELS:
        raise ValueError(f"LLM_PROVIDER는 {sorted(DEFAULT_MODELS)} 중 하나여야 합니다: {provider!r}")
    return Settings(
        llm_enabled=os.getenv("LLM_ENABLED", "false").strip().lower() == "true",
        llm_provider=provider,
        api_key=os.getenv(API_KEY_ENV[provider], "").strip() if provider in API_KEY_ENV else "",
        llm_model=os.getenv("LLM_MODEL", "").strip() or DEFAULT_MODELS[provider],
        # 생각(reasoning)을 얼마나 깊게 할지. 높을수록 출력 토큰(비용)이 늘어난다.
        # 세 공급자 모두 low | medium | high | xhigh | max 를 받는다 (codex는 model_reasoning_effort로 전달)
        llm_effort=os.getenv("LLM_EFFORT", "medium").strip(),
        llm_max_tokens=int(os.getenv("LLM_MAX_TOKENS", "16000")),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "") or DEFAULT_TIMEOUTS[provider]),
        codex_bin=os.getenv("CODEX_BIN", "codex").strip() or "codex",
        codex_home=os.getenv("CODEX_HOME", "").strip() or str(Path.home() / ".codex"),
    )

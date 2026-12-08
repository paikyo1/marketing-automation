"""환경변수 설정. LLM은 두 조건이 모두 맞을 때만 호출한다.

1) LLM_ENABLED=true  (사용자가 비용에 동의하고 직접 켠 경우)
2) 선택한 공급자(LLM_PROVIDER)의 API Key가 비어 있지 않음

둘 중 하나라도 아니면 템플릿 요약만 쓴다 → Key 없이도 전체 흐름이 동작한다.
"""

import os
from dataclasses import dataclass
from functools import lru_cache

# 공급자별 기본 모델. LLM_MODEL로 바꿀 수 있다
DEFAULT_MODELS = {
    "openai": "gpt-6.2-sol",          # OpenAI가 "일상 업무용"으로 권장하는 범용 모델
    "anthropic": "claude-opus-5-5",
}
API_KEY_ENV = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


@dataclass(frozen=True)
class Settings:
    llm_enabled: bool
    llm_provider: str
    api_key: str            # 선택한 공급자의 Key (다른 공급자의 Key는 읽지 않는다)
    llm_model: str
    llm_effort: str
    llm_max_tokens: int
    llm_timeout_seconds: float

    @property
    def llm_ready(self) -> bool:
        return self.llm_enabled and bool(self.api_key)


@lru_cache
def get_settings() -> Settings:
    provider = os.getenv("LLM_PROVIDER", "openai").strip().lower()
    if provider not in DEFAULT_MODELS:
        raise ValueError(f"LLM_PROVIDER는 {sorted(DEFAULT_MODELS)} 중 하나여야 합니다: {provider!r}")
    return Settings(
        llm_enabled=os.getenv("LLM_ENABLED", "false").strip().lower() == "true",
        llm_provider=provider,
        api_key=os.getenv(API_KEY_ENV[provider], "").strip(),
        llm_model=os.getenv("LLM_MODEL", "").strip() or DEFAULT_MODELS[provider],
        # 생각(reasoning)을 얼마나 깊게 할지. 높을수록 출력 토큰(비용)이 늘어난다.
        # 두 공급자 모두 low | medium | high | xhigh | max 를 받는다
        llm_effort=os.getenv("LLM_EFFORT", "medium").strip(),
        llm_max_tokens=int(os.getenv("LLM_MAX_TOKENS", "16000")),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
    )

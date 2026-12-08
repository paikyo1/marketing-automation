"""환경변수 설정. LLM은 두 조건이 모두 맞을 때만 호출한다.

1) LLM_ENABLED=true  (사용자가 비용에 동의하고 직접 켠 경우)
2) ANTHROPIC_API_KEY가 비어 있지 않음

둘 중 하나라도 아니면 템플릿 요약만 쓴다 → Key 없이도 전체 흐름이 동작한다.
"""

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    llm_enabled: bool
    anthropic_api_key: str
    llm_model: str
    llm_effort: str
    llm_max_tokens: int
    llm_timeout_seconds: float

    @property
    def llm_ready(self) -> bool:
        return self.llm_enabled and bool(self.anthropic_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings(
        llm_enabled=os.getenv("LLM_ENABLED", "false").strip().lower() == "true",
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        llm_model=os.getenv("LLM_MODEL", "claude-opus-5-5").strip(),
        # low | medium | high | xhigh | max. 높을수록 생각을 더 하고 출력 토큰(비용)이 늘어난다
        llm_effort=os.getenv("LLM_EFFORT", "medium").strip(),
        llm_max_tokens=int(os.getenv("LLM_MAX_TOKENS", "16000")),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
    )

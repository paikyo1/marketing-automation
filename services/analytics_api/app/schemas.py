"""요청(LLM 입력)·응답(요약) 스키마.

입력은 '화이트리스트'다. 여기에 선언하지 않은 필드가 오면 422로 거부한다(extra="forbid").
→ n8n이나 SQL이 실수로 계정 ID·개인정보 같은 필드를 더 보내도 LLM까지 가지 않는다.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# 전달을 허용하는 지표 키. context(관련 지표 전체)의 dict 키도 이 목록으로 제한한다
MetricKey = Literal[
    "spend", "impressions", "clicks", "conversions", "conversion_value",
    "ctr", "cpc", "cvr", "cpa", "roas",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignificanceIn(_Strict):
    observed: float
    expected: float
    z: float | None


class AlertIn(_Strict):
    metric: MetricKey
    label: str = Field(max_length=40)                 # 'ROAS', '광고비' 등 표시 이름
    direction: Literal["up", "down"]                  # 규칙이 감시하는 방향
    current_value: float | None                       # 평가일 값
    baseline_value: float | None                      # 직전 7일 기준값
    change_rate: float                                # current / baseline - 1
    threshold: float                                  # 판정 임계값
    rule_summary: str = Field(max_length=500)         # SQL이 만든 규칙 기반 문장
    check_items: list[str] = Field(default_factory=list, max_length=10)
    # 전환 기반 지표(cvr·cpa·roas·ctr)만: 관측 건수가 기준 효율의 기대 건수와 통계적으로 다른지
    significance: SignificanceIn | None = None


class AnomalyInput(_Strict):
    """캠페인 1개 × 평가일 1일의 이상 알림 묶음 (Slack 메시지 1개 단위)."""

    stat_date: date
    source: Literal["google_ads", "meta_ads"]
    channel_type: str = Field(max_length=40)
    campaign_name: str = Field(max_length=200)
    baseline_period: list[date] = Field(min_length=2, max_length=2)
    alerts: list[AlertIn] = Field(min_length=1, max_length=10)
    current: dict[MetricKey, float | None]
    baseline: dict[MetricKey, float | None]
    changes: dict[MetricKey, float | None]


# ---------------------------------------------------------------------------
# 출력 스키마 (LLM 구조화 출력과 템플릿 요약이 같은 모양을 쓴다)
# 구조화 출력은 스키마의 길이·개수 제약을 강제하지 않으므로, 개수 제한은 받은 뒤 코드에서 자른다.
# ---------------------------------------------------------------------------


class Hypothesis(BaseModel):
    hypothesis: str = Field(description="원인 가설 한 문장. 단정하지 말고 가능성으로 쓴다")
    evidence: str = Field(description="가설을 뒷받침하는 입력 데이터 속 근거 (입력에 있는 숫자만 인용)")
    confidence: Literal["low", "medium", "high"]


class AnomalySummary(BaseModel):
    summary: str = Field(description="무슨 일이 일어났는지 2~3문장 요약 (사실만)")
    observations: list[str] = Field(description="관측된 주요 변화. 입력 데이터로 확인되는 사실만")
    hypotheses: list[Hypothesis] = Field(description="원인 가설 (최대 3개). 사실과 구분된 추정")
    metrics_to_check: list[str] = Field(description="추가로 확인할 지표나 데이터")
    recommended_checks: list[str] = Field(description="담당자가 확인할 행동 (최대 5개)")


class SummaryMeta(BaseModel):
    source: Literal["llm", "template"]
    fallback_reason: str | None = None   # template일 때 이유: disabled / no_api_key / rate_limited ...
    provider: str | None = None
    model: str | None = None             # 실제로 응답한 모델 (fallback이 일어나면 요청 모델과 다를 수 있다)
    prompt_version: str
    input_hash: str                      # 전송한 입력의 SHA-256 (같은 입력인지 비교·감사용)
    input_tokens: int = 0
    output_tokens: int = 0               # 사고(thinking) 토큰 포함
    cost_usd: float = 0.0
    latency_ms: int = 0
    request_id: str | None = None        # 공급자의 요청 ID (Anthropic request-id, OpenAI x-request-id, Codex thread_id)


class SummaryResponse(BaseModel):
    summary: AnomalySummary
    meta: SummaryMeta

"""analytics_api: 이상 감지 결과의 해석·문장화를 맡는 내부 서비스.

- 계산·판정은 SQL(mart.detect_anomalies)이 끝낸 상태다. 이 서비스는 요약만 만든다.
- LLM을 쓸 수 없거나 실패하면 같은 스키마의 템플릿 요약을 돌려준다 → 호출하는 쪽(n8n)은 항상 200을 받는다.
- 입력 검증 실패(화이트리스트 밖 필드 등)는 422로 거부한다. 이때 n8n은 SQL 템플릿 문장으로 알림을 보낸다.
"""

import logging

from fastapi import FastAPI

from .config import get_settings
from .llm import PROMPT_VERSION, LLMFailure, input_hash, summarize_with_llm
from .reports import upsert_csv
from .schemas import AnomalyInput, ReportUpsertRequest, ReportUpsertResult, SummaryMeta, SummaryResponse
from .template import build_template_summary

log = logging.getLogger("analytics_api")

app = FastAPI(
    title="Analytics API (학습용)",
    version="0.1.0",
    description="이상 감지 결과를 LLM(또는 규칙 기반 템플릿)으로 요약하고, 리포트 행을 CSV로 저장한다. 계산·판정은 하지 않는다.",
)


@app.get("/health", tags=["health"])
def health() -> dict:
    s = get_settings()
    # Key·로그인 정보는 절대 돌려주지 않는다. 준비됐는지만 알려 준다
    # (llm_key_configured: openai/anthropic은 Key 있음, codex는 CLI 설치 + 로그인 파일 있음)
    return {"status": "ok", "llm_enabled": s.llm_enabled, "llm_provider": s.llm_provider,
            "llm_key_configured": s.credentials_configured(), "llm_model": s.llm_model}


@app.post("/v1/anomaly-summaries", response_model=SummaryResponse, tags=["summaries"])
def summarize(data: AnomalyInput) -> SummaryResponse:
    settings = get_settings()
    if not settings.llm_enabled:
        return _template(data, "disabled")
    if not settings.credentials_configured():
        return _template(data, settings.missing_credentials_reason)
    try:
        summary, meta = summarize_with_llm(data, settings)
    except LLMFailure as e:
        # 실패 원인 코드만 남긴다 (입력 데이터·Key는 로그에 쓰지 않는다)
        log.warning("LLM 요약 실패 → 템플릿 사용: %s", e.reason)
        return _template(data, e.reason, e.usage, settings.llm_provider)
    return SummaryResponse(summary=summary, meta=meta)


def _template(data: AnomalyInput, reason: str, usage: dict | None = None,
              provider: str | None = None) -> SummaryResponse:
    """템플릿 요약. LLM을 호출했다가 실패했다면 그때 쓴 토큰·비용도 meta에 남긴다."""
    meta = SummaryMeta(source="template", fallback_reason=reason, prompt_version=PROMPT_VERSION,
                       input_hash=input_hash(data), provider=provider if usage else None, **(usage or {}))
    return SummaryResponse(summary=build_template_summary(data), meta=meta)


@app.post("/v1/reports/csv", response_model=ReportUpsertResult, tags=["reports"])
def save_report_csv(req: ReportUpsertRequest) -> ReportUpsertResult:
    """리포트 시트 1개의 행을 CSV 파일에 덮어쓰기(키 기준 upsert)한다. Google Sheets 대신 쓰는 경로."""
    return upsert_csv(req)

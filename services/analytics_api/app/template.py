"""규칙 기반 템플릿 요약 (LLM을 쓰지 않거나 실패했을 때의 대체 경로).

LLM 출력과 같은 스키마(AnomalySummary)를 만들어, 받는 쪽(n8n·Slack)은 출처와 무관하게 같은 형식을 쓴다.
템플릿은 원인을 '판단'하지 않는다. 지표별로 미리 정해 둔 점검 방향만 가설로 제시하고 확신도는 low로 둔다.
"""

from .schemas import AlertIn, AnomalyInput, AnomalySummary, Hypothesis

LABELS = {
    "spend": "광고비", "impressions": "노출", "clicks": "클릭", "conversions": "전환",
    "conversion_value": "광고 기여 매출", "ctr": "CTR", "cpc": "CPC", "cvr": "전환율",
    "cpa": "CPA", "roas": "ROAS",
}
MONEY = {"spend", "conversion_value", "cpc", "cpa"}
PERCENT = {"ctr", "cvr"}

# 지표별 '흔한 원인' 점검 방향. 데이터로 확인된 사실이 아니므로 확신도는 항상 low
HYPOTHESES = {
    "spend": "예산·입찰가 설정이 바뀌었거나 경쟁이 심해져 클릭당 비용이 올랐을 수 있습니다.",
    "cpa": "클릭당 비용 상승 또는 전환율 하락이 CPA를 끌어올렸을 수 있습니다.",
    "roas": "전환이나 객단가가 줄었거나, 광고비만 늘고 매출이 따라오지 않았을 수 있습니다.",
    "cvr": "랜딩 페이지·결제 단계 문제나 전환 추적(태그) 누락이 있을 수 있습니다.",
    "ctr": "소재 피로도가 쌓였거나 타깃·게재 위치가 바뀌었을 수 있습니다.",
    "conversion_value": "광고비 감소나 전환 추적 누락으로 기여 매출이 줄었을 수 있습니다.",
}


def fmt_value(metric: str, value: float | None) -> str:
    if value is None:
        return "-"
    if metric in MONEY:
        return f"{value:,.0f}원"
    if metric in PERCENT:
        return f"{value:.2%}"
    if metric == "roas":
        return f"{value:.0%}"
    return f"{value:,.0f}"


def fmt_change(rate: float | None) -> str:
    return "-" if rate is None else f"{rate:+.0%}"


def _observation(a: AlertIn) -> str:
    return (f"{a.label}: {fmt_value(a.metric, a.baseline_value)} → "
            f"{fmt_value(a.metric, a.current_value)} ({fmt_change(a.change_rate)})")


def _related_changes(data: AnomalyInput, exclude: set[str], limit: int = 3) -> list[tuple[str, float]]:
    """알림 지표를 뺀 나머지 지표 중 변화율 절댓값이 큰 순서."""
    items = [(k, v) for k, v in data.changes.items() if v is not None and k not in exclude]
    return sorted(items, key=lambda kv: abs(kv[1]), reverse=True)[:limit]


def build_template_summary(data: AnomalyInput) -> AnomalySummary:
    alert_metrics = {a.metric for a in data.alerts}
    related = _related_changes(data, alert_metrics)
    related_text = ", ".join(f"{LABELS[k]} {fmt_change(v)}" for k, v in related) or "관련 지표 변화 정보 없음"

    observations = [_observation(a) for a in data.alerts]
    for a in data.alerts:
        if a.significance is not None:
            s = a.significance
            observations.append(f"{a.label} 판정 근거: 관측 {s.observed:,.0f}건, 기준 효율이면 약 {s.expected:,.1f}건 (z={s.z})")

    hypotheses = [
        Hypothesis(hypothesis=HYPOTHESES[a.metric], evidence=f"함께 움직인 지표: {related_text}", confidence="low")
        for a in data.alerts if a.metric in HYPOTHESES
    ][:3]

    checks: list[str] = []
    for a in data.alerts:
        for c in a.check_items:
            if c not in checks:
                checks.append(c)

    return AnomalySummary(
        summary=" ".join(a.rule_summary for a in data.alerts),
        observations=observations,
        hypotheses=hypotheses,
        metrics_to_check=[f"{LABELS[k]} ({fmt_change(v)})" for k, v in related],
        recommended_checks=checks[:5],
    )

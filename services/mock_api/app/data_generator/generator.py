"""결정적(deterministic) 광고 성과 데이터 생성기.

핵심 아이디어: 난수 시드를 (seed, 매체, 캠페인, 날짜) 문자열로 만든다.
→ 같은 날짜를 몇 번 조회해도 같은 값이 나온다 (DB를 두지 않고도 재현 가능).
→ 날짜 범위를 어떻게 나눠 조회해도 결과가 같다 (페이지·범위 분할과 무관).

random.Random(str)은 문자열을 SHA-512로 해시해 시드로 쓰므로 PYTHONHASHSEED와 무관하게 재현된다.

전환 지연(어트리뷰션 지연, Phase 5): 광고를 본 날과 구매한 날이 달라도 매체는 '광고를 본 날'의 전환으로
나중에 집계한다. 그래서 최근 날짜의 전환 수는 조회 시점(as_of)이 늦을수록 늘어난다.
전환마다 지연 일수를 따로 뽑고, as_of 기준으로 이미 지난 전환만 보고한다 → as_of가 늦을수록 단조 증가.
"""

import math
import random
from dataclasses import dataclass
from datetime import date, timedelta

from .campaigns import DATA_START_DATE, GOOGLE_CAMPAIGNS, META_CAMPAIGNS, Campaign
from .scenarios import GOOGLE_SCENARIOS, META_SCENARIOS, Scenario

# 요일 효과 (월=0 ... 일=6)
DOW_SPEND = (1.00, 1.00, 1.00, 1.00, 0.95, 0.90, 1.05)  # 주말 토요일 집행 감소, 일요일 증가
DOW_CVR = (1.05, 1.00, 1.00, 0.98, 0.92, 0.88, 1.10)  # 금·토 전환율 낮고 일·월 높음

# 전환 1건이 집계되기까지 걸리는 일수의 분포: 당일 80%, 1일 뒤 10%, ... 4일 뒤 2%
# 날짜 d의 전환은 as_of가 d+1(다음 날)일 때 당일분만, d+5 이후면 전부 보인다
LAG_PROBS = (0.80, 0.10, 0.05, 0.03, 0.02)
FULLY_MATURE_DAYS = len(LAG_PROBS)


@dataclass(frozen=True)
class DailyMetrics:
    date: date
    campaign: Campaign
    impressions: int
    clicks: int
    cost_krw: int
    conversions: float
    conversions_value: float


@dataclass(frozen=True)
class Multipliers:
    spend: float = 1.0
    cpm: float = 1.0
    ctr: float = 1.0
    cvr: float = 1.0
    aov: float = 1.0


def _rng(seed: int, campaign_id: str, d: date, source: str = "google_ads") -> random.Random:
    return random.Random(f"{seed}|{source}|{campaign_id}|{d.isoformat()}")


def _noise(rng: random.Random, sigma: float) -> float:
    """평균 1 근처의 곱셈형 잡음 (로그정규). 음수가 나오지 않는다."""
    return math.exp(rng.gauss(0.0, sigma))


def _poisson(rng: random.Random, lam: float) -> int:
    """기대값 lam인 건수 샘플. 작은 값은 0이 자주 나오도록 실제 포아송, 큰 값은 정규 근사."""
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def scenario_multipliers(campaign_id: str, d: date,
                         scenarios: tuple[Scenario, ...] = GOOGLE_SCENARIOS) -> Multipliers:
    m = {"spend": 1.0, "cpm": 1.0, "ctr": 1.0, "cvr": 1.0, "aov": 1.0}
    for s in scenarios:
        if not s.applies_to(campaign_id):
            continue
        p = s.progress(d)
        if p == 0.0:
            continue
        for key in m:
            target = getattr(s, key)
            m[key] *= 1.0 + (target - 1.0) * p
    return Multipliers(**m)


def reported_share(seed: int, source: str, campaign_id: str, d: date, conversions: int,
                   as_of: date | None) -> int:
    """전환 conversions건 중 as_of 시점까지 집계된 건수. as_of가 없으면 전부."""
    age = None if as_of is None else (as_of - d).days
    if age is None or age >= FULLY_MATURE_DAYS or conversions == 0:
        return conversions
    rng = random.Random(f"{seed}|{source}|{campaign_id}|{d.isoformat()}|lag")
    reported = 0
    for _ in range(conversions):
        u, delay, acc = rng.random(), 0, LAG_PROBS[0]
        while u > acc and delay < FULLY_MATURE_DAYS - 1:
            delay += 1
            acc += LAG_PROBS[delay]
        reported += delay < age
    return reported


def generate_campaign_day(campaign: Campaign, d: date, seed: int, source: str = "google_ads",
                          scenarios: tuple[Scenario, ...] = GOOGLE_SCENARIOS,
                          as_of: date | None = None) -> DailyMetrics | None:
    """캠페인 하루치 성과. 캠페인이 집행 기간이 아니면 None(행 없음).

    as_of: 조회 시점(오늘). 주면 전환 지연을 반영해 그 시점까지 집계된 전환·기여 매출만 돌려준다.
    """
    if not campaign.is_active(d):
        return None

    rng = _rng(seed, campaign.id, d, source)
    mult = scenario_multipliers(campaign.id, d, scenarios)
    days_since_start = (d - DATA_START_DATE).days
    trend = (1.0 + campaign.monthly_spend_growth) ** (days_since_start / 30)

    # 난수 호출 순서를 고정해야 결과가 재현된다 (분기와 무관하게 항상 같은 순서로 뽑는다)
    # 전환 수는 아래에서 포아송으로 뽑으므로 우연한 변동은 이미 들어 있다. CVR 잡음(σ)은 그 위의
    # '하루 단위 추가 변동'만 작게 둔다 (Phase 4에서 0.15 → 0.05로 축소: 과도한 오탐의 원인이었음)
    n_spend, n_cpm, n_ctr, n_cvr, n_aov = (_noise(rng, s) for s in (0.08, 0.05, 0.08, 0.05, 0.10))

    cost = round(campaign.daily_budget * DOW_SPEND[d.weekday()] * trend * mult.spend * n_spend)
    if cost <= 0:
        return DailyMetrics(d, campaign, 0, 0, 0, 0.0, 0.0)

    cpm = campaign.cpm * mult.cpm * n_cpm
    impressions = round(cost / cpm * 1000)
    clicks = min(impressions, round(impressions * campaign.ctr * mult.ctr * n_ctr))
    expected_conv = clicks * campaign.cvr * DOW_CVR[d.weekday()] * mult.cvr * n_cvr
    total_conv = _poisson(rng, expected_conv)
    total_value = total_conv * campaign.aov * mult.aov * n_aov

    # 전환 지연: 아직 집계되지 않은 전환은 빼고, 기여 매출도 같은 비율로 줄인다
    reported = reported_share(seed, source, campaign.id, d, total_conv, as_of)
    value = round(total_value * reported / total_conv, 2) if total_conv else 0.0

    return DailyMetrics(d, campaign, impressions, clicks, cost, float(reported), value)


def _generate(campaigns: tuple[Campaign, ...], source: str, scenarios: tuple[Scenario, ...],
              date_from: date, date_to: date, seed: int, campaign_ids: set[str] | None,
              as_of: date | None) -> list[DailyMetrics]:
    rows: list[DailyMetrics] = []
    d = date_from
    while d <= date_to:
        for campaign in campaigns:
            if campaign_ids and campaign.id not in campaign_ids:
                continue
            row = generate_campaign_day(campaign, d, seed, source, scenarios, as_of)
            if row is not None:
                rows.append(row)
        d += timedelta(days=1)
    return rows


def generate_google_ads(date_from: date, date_to: date, seed: int,
                        campaign_ids: set[str] | None = None,
                        as_of: date | None = None) -> list[DailyMetrics]:
    """기간 내 모든 (날짜, 캠페인) 행. 날짜 → 캠페인 ID 순으로 정렬된다."""
    return _generate(GOOGLE_CAMPAIGNS, "google_ads", GOOGLE_SCENARIOS,
                     date_from, date_to, seed, campaign_ids, as_of)


def generate_meta_ads(date_from: date, date_to: date, seed: int,
                      campaign_ids: set[str] | None = None,
                      as_of: date | None = None) -> list[DailyMetrics]:
    """Meta형 캠페인 일별 성과. 생성 규칙은 Google과 같고 난수 시드의 매체 이름만 다르다."""
    return _generate(META_CAMPAIGNS, "meta_ads", META_SCENARIOS,
                     date_from, date_to, seed, campaign_ids, as_of)

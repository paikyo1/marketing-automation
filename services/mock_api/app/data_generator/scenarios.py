"""알려진 날짜에 심어 둔 성과 변화 시나리오.

이상 감지(Phase 4)와 데모를 재현하기 위한 '정답지' 역할을 한다.
각 시나리오는 특정 기간·캠페인의 지표에 배수(multiplier)를 곱한다.

- ramp=False: start~end 기간에만 배수를 적용한다.
- ramp=True : start~end 동안 1.0에서 목표 배수까지 선형으로 변하고, end 이후에도 목표 배수를 유지한다.
              (소재 피로도처럼 서서히 나빠지는 상황. 규칙 기반 '전일 vs 직전 7일' 비교로는 잡기 어렵다)
"""

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    description: str
    start: date
    end: date
    campaign_ids: tuple[str, ...] | None  # None이면 전체 캠페인
    spend: float = 1.0
    cpm: float = 1.0
    ctr: float = 1.0
    cvr: float = 1.0
    aov: float = 1.0
    ramp: bool = False
    # 규칙 기반 이상 감지에서 탐지되기를 기대하는 지표 (Phase 4 검증용)
    expected_anomalies: tuple[str, ...] = field(default=())

    def applies_to(self, campaign_id: str) -> bool:
        return self.campaign_ids is None or campaign_id in self.campaign_ids

    def progress(self, d: date) -> float:
        """0.0(미적용) ~ 1.0(목표 배수 전부 적용)."""
        if d < self.start:
            return 0.0
        if not self.ramp:
            return 1.0 if d <= self.end else 0.0
        if d >= self.end:
            return 1.0
        total = (self.end - self.start).days
        return (d - self.start).days / total if total > 0 else 1.0


GOOGLE_SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        id="S1_promo_black_friday",
        title="블랙프라이데이 프로모션",
        description=("할인 기간 동안 전환율이 오르고 객단가는 내려간다. 광고비도 늘린다. "
                     "종료 직후(12/1~)에는 직전 7일 기준값이 프로모션으로 부풀려져 있어 "
                     "규칙 기반 감지에서 '성과 하락' 오탐이 날 수 있다 (Phase 4 학습 포인트)."),
        start=date(2026, 11, 20), end=date(2026, 11, 30),
        campaign_ids=None, spend=1.2, cvr=1.35, aov=0.9,
    ),
    Scenario(
        id="S2_generic_bid_spike",
        title="일반키워드 입찰가 급등 (입찰 설정 실수 가정)",
        description="CPM과 광고비가 급등하지만 클릭·전환은 조금만 늘어 ROAS가 떨어진다.",
        start=date(2026, 11, 10), end=date(2026, 11, 10),
        campaign_ids=("21000000002",), spend=1.9, cpm=1.6,
        expected_anomalies=("spend", "roas", "cpa"),
    ),
    Scenario(
        id="S3_pmax_cvr_drop",
        title="PMax 전환율 급락 (랜딩 페이지 오류 가정)",
        description=("클릭은 정상인데 구매 전환율이 절반으로 떨어진다. 둘째 날은 첫날의 이상치가 "
                     "직전 7일 기준값에 섞여 변화율이 작게 보인다 (Phase 4 학습 포인트)."),
        start=date(2026, 10, 14), end=date(2026, 10, 15),
        campaign_ids=("21000000003",), cvr=0.5,
        expected_anomalies=("cvr", "roas", "cpa"),
    ),
    Scenario(
        id="S4_shopping_ctr_fatigue",
        title="쇼핑 CTR 점진 하락 (소재 피로도 가정)",
        description="한 달에 걸쳐 CTR이 40% 낮아진다. 하루 단위 비교로는 급변이 보이지 않는다.",
        start=date(2026, 10, 20), end=date(2026, 11, 19),
        campaign_ids=("21000000004",), ctr=0.6, ramp=True,
    ),
    Scenario(
        id="S5_youtube_paused_day",
        title="유튜브 하루 집행 중단 (예산 소진 가정)",
        description="광고비·노출·클릭이 모두 0인 행이 응답된다. 데이터 누락이 아니라 실제 성과 0이다.",
        start=date(2026, 11, 15), end=date(2026, 11, 15),
        campaign_ids=("21000000006",), spend=0.0,
    ),
)

S6_META_PIXEL_DROP = Scenario(
    id="S6_meta_pixel_drop",
    title="Meta 어드밴티지 쇼핑 전환 급감 (픽셀 이벤트 누락 가정)",
    description=("사이트 배포 후 구매 픽셀이 일부 페이지에서 빠져 매체가 집계하는 전환이 30%만 잡힌다. "
                 "자사몰 실제 주문은 그대로라는 점이 단서다 (매체 기여 매출과 실매출을 따로 보는 이유)."),
    start=date(2026, 11, 5), end=date(2026, 11, 5),
    campaign_ids=("120200000000003",), cvr=0.3,
    expected_anomalies=("cvr", "roas", "cpa"),
)

# 프로모션(S1)은 회사 전체 행사라 Meta 캠페인에도 똑같이 적용된다
META_SCENARIOS: tuple[Scenario, ...] = (GOOGLE_SCENARIOS[0], S6_META_PIXEL_DROP)


@dataclass(frozen=True)
class DataDefect:
    """성과 변화가 아니라 '응답 데이터가 틀린' 경우. 정합성 검증·격리(Phase 6)의 정답지.

    응답을 만들 때 해당 행의 필드를 덮어쓴다. 생성기 값 자체는 바꾸지 않는다.
    """
    id: str
    title: str
    description: str
    date: date
    campaign_id: str
    field: str        # 틀리게 만들 필드
    base_field: str   # field = base_field 값 × factor
    factor: float
    expected_rule: str  # 격리될 때 기대하는 규칙 이름 (ops.quarantine_records.rule)


S7_META_CLICKS_OVER_IMPRESSIONS = DataDefect(
    id="S7_meta_clicks_over_impressions",
    title="Meta 브랜드_도달 클릭 수 집계 오류",
    description=("매체 쪽 집계 버그로 하루치 행의 클릭 수가 노출 수보다 많게 응답된다. "
                 "그 행만 격리하고 나머지는 적재해야 한다. 그 결과 그날은 캠페인 공백(누락)으로 보인다."),
    date=date(2026, 11, 12), campaign_id="120200000000004",
    field="clicks", base_field="impressions", factor=1.2, expected_rule="clicks_gt_impressions",
)

META_DEFECTS: tuple[DataDefect, ...] = (S7_META_CLICKS_OVER_IMPRESSIONS,)

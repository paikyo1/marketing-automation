"""Google Ads형·Meta Ads형 가상 광고 계정과 캠페인 카탈로그.

모든 값은 학습용 가상 데이터다. 실제 광고 계정·캠페인과 무관하다.
금액 단위는 KRW.
"""

from dataclasses import dataclass
from datetime import date

# 가상 광고 계정 ID (Google Ads의 customer id처럼 10자리 숫자)
GOOGLE_CUSTOMER_ID = "1234567890"
# Meta형 광고 계정. API 응답에는 "act_" 접두사가 붙은 형태로 나간다 (표준화 단계에서 제거)
META_ACCOUNT_ID = "9876543210"

# 데이터가 존재하는 첫 날짜. 이 날부터 '어제(KST)'까지 조회할 수 있다.
DATA_START_DATE = date(2026, 9, 1)


@dataclass(frozen=True)
class Campaign:
    id: str
    name: str
    channel_type: str  # Google의 advertisingChannelType과 같은 개념
    daily_budget: int  # 기준 일 광고비 (KRW)
    cpm: float  # 1,000회 노출당 비용 (KRW)
    ctr: float  # 클릭률
    cvr: float  # 클릭 대비 구매 전환율
    aov: float  # 전환 1건당 평균 기여 매출 (KRW)
    monthly_spend_growth: float = 0.0  # 30일마다 광고비가 늘어나는 비율 (광고비 증가 추세)
    start_date: date = DATA_START_DATE
    end_date: date | None = None  # 종료된 캠페인은 이후 날짜에 행이 없다

    def is_active(self, d: date) -> bool:
        return self.start_date <= d and (self.end_date is None or d <= self.end_date)


GOOGLE_CAMPAIGNS: tuple[Campaign, ...] = (
    # 브랜드 검색: 광고비는 작고 CTR·ROAS가 높다
    Campaign("21000000001", "브랜드_검색", "SEARCH",
             daily_budget=150_000, cpm=15_000, ctr=0.08, cvr=0.04, aov=52_000),
    # 일반 키워드 검색: 경쟁이 심해 CPC가 높다
    Campaign("21000000002", "일반키워드_검색", "SEARCH",
             daily_budget=400_000, cpm=25_000, ctr=0.035, cvr=0.025, aov=58_000),
    # PMax: 예산이 가장 크고 시간이 갈수록 광고비가 늘어난다
    Campaign("21000000003", "PMax_전체상품", "PERFORMANCE_MAX",
             daily_budget=800_000, cpm=6_000, ctr=0.012, cvr=0.022, aov=60_000,
             monthly_spend_growth=0.15),
    Campaign("21000000004", "쇼핑_베스트셀러", "SHOPPING",
             daily_budget=300_000, cpm=8_000, ctr=0.015, cvr=0.03, aov=48_000),
    Campaign("21000000005", "디스플레이_리마케팅", "DISPLAY",
             daily_budget=200_000, cpm=2_500, ctr=0.004, cvr=0.035, aov=55_000),
    # 인지도 캠페인: 전환이 거의 없어 전환 0인 날이 자주 생긴다
    Campaign("21000000006", "유튜브_브랜드인지도", "VIDEO",
             daily_budget=250_000, cpm=4_000, ctr=0.002, cvr=0.004, aov=60_000),
    # 소액 테스트 캠페인: 데이터가 적어 이상 감지에서 최소 기준으로 걸러야 하는 대상
    Campaign("21000000007", "일반키워드_테스트", "SEARCH",
             daily_budget=15_000, cpm=25_000, ctr=0.03, cvr=0.02, aov=58_000,
             start_date=date(2026, 10, 15)),
    # 기간 한정 프로모션 캠페인: 종료 후에는 행이 없다 (누락이 아니라 미집행)
    Campaign("21000000008", "블프_프로모션", "PERFORMANCE_MAX",
             daily_budget=500_000, cpm=7_000, ctr=0.014, cvr=0.03, aov=45_000,
             start_date=date(2026, 11, 20), end_date=date(2026, 11, 30)),
)


# Meta형: channel_type 자리에 캠페인 목표(objective)를 둔다
META_CAMPAIGNS: tuple[Campaign, ...] = (
    Campaign("120200000000001", "전환_신규고객", "OUTCOME_SALES",
             daily_budget=300_000, cpm=9_000, ctr=0.012, cvr=0.025, aov=50_000),
    # 장바구니 이탈자 리타게팅: 규모는 작지만 전환율이 높다
    Campaign("120200000000002", "리타게팅_장바구니", "OUTCOME_SALES",
             daily_budget=150_000, cpm=12_000, ctr=0.02, cvr=0.05, aov=55_000),
    # 자동 타기팅 쇼핑: Meta 예산의 대부분. 시나리오 S6 대상
    Campaign("120200000000003", "어드밴티지_쇼핑", "OUTCOME_SALES",
             daily_budget=600_000, cpm=7_000, ctr=0.011, cvr=0.03, aov=48_000),
    # 인지도 캠페인: 전환은 거의 없다
    Campaign("120200000000004", "브랜드_도달", "OUTCOME_AWARENESS",
             daily_budget=100_000, cpm=3_000, ctr=0.004, cvr=0.003, aov=60_000),
)


def get_campaign(campaign_id: str) -> Campaign | None:
    return next((c for c in GOOGLE_CAMPAIGNS + META_CAMPAIGNS if c.id == campaign_id), None)

"""Meta Ads형 응답 스키마.

Meta Marketing API(Insights)의 특징 일부를 흉내 낸다. 공식 스펙의 복제가 아니다.
- 필드명이 snake_case, 숫자는 전부 문자열 ("17096", "737637")
- 비용(spend)은 계정 통화 단위 그대로 (KRW: 원)
- 전환은 컬럼이 아니라 actions / action_values 배열 안에 action_type별로 들어 있다.
  같은 구매가 'purchase'와 'offsite_conversion.fb_pixel_purchase'로 두 번 보일 수 있어
  둘을 더하면 이중 집계가 된다. 해당 action이 없으면 배열에서 빠지고, 배열 자체가 없을 수도 있다.
- 커서 기반 페이지네이션: paging.cursors.after, 다음 페이지가 있으면 paging.next(완성된 URL)
"""

from pydantic import BaseModel, Field


class MetaAction(BaseModel):
    action_type: str = Field(..., examples=["purchase"])
    value: str = Field(..., description="건수 또는 금액 (문자열)", examples=["11"])


class MetaInsightRow(BaseModel):
    account_id: str = Field(..., description='"act_" 접두사가 붙은 광고 계정 ID', examples=["act_9876543210"])
    campaign_id: str = Field(..., examples=["120200000000003"])
    campaign_name: str = Field(..., examples=["어드밴티지_쇼핑"])
    objective: str = Field(..., description="캠페인 목표", examples=["OUTCOME_SALES"])
    date_start: str = Field(..., examples=["2026-11-05"])
    date_stop: str = Field(..., description="일별 행이므로 date_start와 같다", examples=["2026-11-05"])
    impressions: str = Field(..., examples=["85714"])
    clicks: str = Field(..., examples=["943"])
    spend: str = Field(..., description="광고비 (KRW, 문자열)", examples=["600000"])
    actions: list[MetaAction] | None = Field(None, description="action_type별 건수. 하나도 없으면 필드 자체가 없다")
    action_values: list[MetaAction] | None = Field(None, description="action_type별 전환 가치(매출)")


class MetaCursors(BaseModel):
    before: str
    after: str


class MetaPaging(BaseModel):
    cursors: MetaCursors
    next: str | None = Field(None, description="다음 페이지 URL. 마지막 페이지에는 없다")


class MetaInsightsResponse(BaseModel):
    data: list[MetaInsightRow]
    paging: MetaPaging | None = Field(None, description="결과가 없으면 없다")

"""Google Ads형 응답 스키마.

실제 Google Ads API(REST)의 특징 일부를 흉내 낸다. 공식 스펙의 복제가 아니다.
- 필드명이 camelCase
- 행마다 customer / campaign / segments / metrics 객체로 중첩
- 64비트 정수(impressions, clicks, costMicros)는 JSON에서 '문자열'로 내려온다
  (JavaScript의 Number는 2^53을 넘는 정수를 정확히 표현하지 못하기 때문)
- 비용은 원 단위가 아니라 micros(× 1,000,000) 정수
- conversions는 실수(double): 기여 모델에 따라 1건이 여러 캠페인에 나뉘어 잡힐 수 있다
"""

from pydantic import BaseModel, Field


class Customer(BaseModel):
    id: str = Field(..., examples=["1234567890"])


class CampaignInfo(BaseModel):
    id: str = Field(..., examples=["21000000001"])
    name: str = Field(..., examples=["브랜드_검색"])
    advertisingChannelType: str = Field(..., examples=["SEARCH"])
    status: str = Field(..., description="조회 시점의 현재 상태 (과거 날짜의 상태가 아님)",
                        examples=["ENABLED"])


class Segments(BaseModel):
    date: str = Field(..., description="성과 발생 날짜 (YYYY-MM-DD, KST)", examples=["2026-12-01"])


class Metrics(BaseModel):
    impressions: str = Field(..., examples=["10234"])
    clicks: str = Field(..., examples=["812"])
    costMicros: str = Field(..., description="광고비 × 1,000,000 (KRW)", examples=["153420000000"])
    conversions: float = Field(..., examples=[32.0])
    conversionsValue: float = Field(..., description="광고 기여 매출 (KRW)", examples=[1663200.0])


class GoogleAdsRow(BaseModel):
    customer: Customer
    campaign: CampaignInfo
    segments: Segments
    metrics: Metrics


class GoogleAdsSearchResponse(BaseModel):
    results: list[GoogleAdsRow]
    totalResultsCount: str = Field(..., description="전체 행 수 (int64 → 문자열)")
    fieldMask: str = Field(..., description="응답에 포함된 필드 목록")

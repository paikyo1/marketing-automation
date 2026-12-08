"""자사몰 주문 API 응답 스키마 (가상 쇼핑몰 관리자 API를 가정).

- 주문 1건 = 1행, 금액은 정수(원)
- 시각은 KST 오프셋이 붙은 ISO 8601 (예: 2026-11-10T21:13:05+09:00)
- UTM은 빠질 수 있고(null), 같은 매체도 표기가 제각각이다 → 표준화 단계에서 정리
- 오프셋(페이지 번호) 기반 페이지네이션: pagination.total_pages까지 page를 늘려 가며 요청
"""

from pydantic import BaseModel, Field


class Utm(BaseModel):
    source: str | None = Field(..., examples=["facebook"])
    medium: str | None = Field(..., examples=["paid_social"])
    campaign: str | None = Field(..., examples=["retargeting"])


class StoreOrder(BaseModel):
    order_id: str = Field(..., examples=["ORD-20261110-0001"])
    ordered_at: str = Field(..., examples=["2026-11-10T09:12:44+09:00"])
    status: str = Field(..., description="PAID / CANCELLED / REFUNDED (조회 시점 기준)", examples=["PAID"])
    refunded_at: str | None = Field(..., description="환불 시각. 환불 전이면 null")
    product_id: str = Field(..., examples=["P003"])
    product_name: str = Field(..., examples=["기능성 반팔티"])
    quantity: int = Field(..., examples=[2])
    unit_price: int = Field(..., examples=[29000])
    discount_amount: int = Field(..., examples=[5800])
    order_amount: int = Field(..., description="unit_price × quantity - discount_amount", examples=[52200])
    utm: Utm


class Pagination(BaseModel):
    page: int
    page_size: int
    total_count: int = Field(..., description="조건에 맞는 전체 주문 수")
    total_pages: int


class OrdersResponse(BaseModel):
    orders: list[StoreOrder]
    pagination: Pagination
